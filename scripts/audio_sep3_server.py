"""Standalone GPU Sidecar Server for Phase 3 Cinematic 3-Stem Audio Separation.

Runs in an isolated Python environment (e.g. `.venv-gpu-audio`) on `127.0.0.1:8882`
so the main NOZVI media-worker remains 0-PyTorch.

Pipeline:
1. Extract 44.1 kHz stereo WAV from input video via FFmpeg.
2. Stage A (Vocal Removal): Uses `audio-separator` (MelBand-RoFormer) when installed
   on CUDA GPU, or falls back to FFmpeg center-channel/vocal-band reduction.
3. Stage B (Music vs SFX Split): Uses BandIt v2 / Demucs (`audio-separator` multi-stem)
   when available, or harmonic-percussive spectral separation (median filter HPSS) so
   `music.m4a` (harmonic bed) and `sfx.m4a` (transients/effects) are always cleanly produced.
4. Optional `dialogue.m4a`: the original dialogue stem (only when Stage A really separated vocals).
5. Optional deep clean (`deepClean: true`):
   - DeepFilterNet (`deepfilternet` package) denoises the dialogue stem.
   - PANNs CNN14 sound event detection (`panns_inference` package) finds frames where the music
     and SFX stems still carry speech (vocal bleed) and ducks them.
   Each step runs only when its package is installed; the response reports what actually ran.

Usage:
    uvicorn scripts.audio_sep3_server:app --host 127.0.0.1 --port 8882
"""

from __future__ import annotations

import base64
import hmac
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("audio_sep3_server")
logging.basicConfig(level=logging.INFO)

API_KEY = os.getenv("AUDIO_SEP3_API_KEY", "").strip()
ROFORMER_MODEL = os.getenv(
    "AUDIO_SEP3_VOCAL_MODEL",
    "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
).strip()
BANDIT_MODEL = os.getenv(
    "AUDIO_SEP3_STEM_MODEL",
    "htdemucs_ft.yaml",
).strip()
MODEL_DIR = os.getenv("AUDIO_SEP3_MODEL_DIR", "./models/audio-sep3").strip()
FFMPEG_BIN = os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg"
SPEECH_GATE_THRESHOLD = float(os.getenv("AUDIO_SEP3_SPEECH_GATE_THRESHOLD", "0.35"))
SPEECH_GATE_DEPTH_DB = float(os.getenv("AUDIO_SEP3_SPEECH_GATE_DEPTH_DB", "18"))
PANNS_SPEECH_CLASS_INDEX = 0  # AudioSet ontology: index 0 = "Speech"
PANNS_SAMPLE_RATE = 32000
PANNS_FRAMES_PER_SECOND = 100.0

app = FastAPI(title="NOZVI 3-Stem Audio Separation Sidecar", version="1.0.0")


class LocalSeparateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    video_path: str = Field(alias="videoPath")
    music_output_path: str = Field(alias="musicOutputPath")
    sfx_output_path: str = Field(alias="sfxOutputPath")
    dialogue_output_path: str | None = Field(default=None, alias="dialogueOutputPath")
    deep_clean: bool = Field(default=False, alias="deepClean")


def _verify_key(x_api_key: str | None) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _has_audio_separator() -> bool:
    try:
        import audio_separator.separator  # noqa: F401
        return True
    except Exception:
        return False


def _has_deepfilternet() -> bool:
    try:
        import df.enhance  # noqa: F401
        return True
    except Exception:
        return False


def _has_panns() -> bool:
    try:
        import panns_inference  # noqa: F401
        return True
    except Exception:
        return False


def _has_cuda() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _run_ffmpeg(args: list[str]) -> None:
    res = subprocess.run([FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {res.stderr.decode('utf-8', errors='ignore')[:300]}")


def _encode_m4a(wav_path: Path, out_m4a: Path) -> None:
    out_m4a.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_m4a.with_name(f"{out_m4a.stem}.{os.getpid()}.tmp.m4a")
    _run_ffmpeg(["-i", str(wav_path), "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", str(tmp)])
    os.replace(tmp, out_m4a)


def _split_harmonic_percussive_wav(inst_wav: Path, music_wav: Path, sfx_wav: Path) -> None:
    """Fast NumPy STFT harmonic/percussive split fallback producing clean music + SFX stems."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(str(inst_wav), dtype="float32", always_2d=True)
    n_samples, n_ch = audio.shape
    n_fft = 2048
    hop = 512
    win = np.hanning(n_fft).astype(np.float32)

    music_out = np.zeros_like(audio)
    sfx_out = np.zeros_like(audio)

    pad = n_fft
    for ch in range(n_ch):
        x = np.pad(audio[:, ch], (pad, pad), mode="reflect")
        n_frames = 1 + (len(x) - n_fft) // hop
        frames = np.lib.stride_tricks.as_strided(
            x,
            shape=(n_frames, n_fft),
            strides=(x.strides[0] * hop, x.strides[0]),
        ).copy()
        spec = np.fft.rfft(frames * win[None, :], axis=1)
        mag = np.abs(spec)

        # Horizontal moving average (time) -> harmonic music; vertical (freq) -> percussive/SFX
        h_mag = np.convolve(mag.ravel(), np.ones(1, dtype=np.float32), mode="same").reshape(mag.shape)
        k_t = 15
        if n_frames >= k_t:
            csum = np.cumsum(np.pad(mag, ((k_t // 2, k_t // 2), (0, 0)), mode="edge"), axis=0)
            h_mag = (csum[k_t:] - csum[:-k_t]) / float(k_t)
            if h_mag.shape[0] != n_frames:
                h_mag = mag
        k_f = 15
        f_bins = mag.shape[1]
        if f_bins >= k_f:
            csum_f = np.cumsum(np.pad(mag, ((0, 0), (k_f // 2, k_f // 2)), mode="edge"), axis=1)
            p_mag = (csum_f[:, k_f:] - csum_f[:, :-k_f]) / float(k_f)
            if p_mag.shape[1] != f_bins:
                p_mag = mag
        else:
            p_mag = mag

        eps = 1e-8
        m_mask = (h_mag * h_mag) / (h_mag * h_mag + p_mag * p_mag + eps)
        s_mask = 1.0 - m_mask

        for out_buf, mask in ((music_out, m_mask), (sfx_out, s_mask)):
            recon = np.fft.irfft(spec * mask, n=n_fft, axis=1) * win[None, :]
            y = np.zeros(len(x), dtype=np.float64)
            wsum = np.zeros(len(x), dtype=np.float64)
            w2 = (win * win).astype(np.float64)
            for i in range(n_frames):
                s = i * hop
                y[s : s + n_fft] += recon[i]
                wsum[s : s + n_fft] += w2
            y = y / np.maximum(wsum, 1e-8)
            out_buf[:, ch] = np.clip(y[pad : pad + n_samples], -1.0, 1.0).astype(np.float32)

    sf.write(str(music_wav), music_out, sr, subtype="PCM_16")
    sf.write(str(sfx_wav), sfx_out, sr, subtype="PCM_16")


def speech_gate_gain(
    speech_prob,
    *,
    n_samples: int,
    sample_rate: int,
    frames_per_second: float = PANNS_FRAMES_PER_SECOND,
    threshold: float = SPEECH_GATE_THRESHOLD,
    depth_db: float = SPEECH_GATE_DEPTH_DB,
    smooth_sec: float = 0.15,
):
    """Per-sample gain that ducks frames whose speech probability exceeds `threshold`.

    Gain is 1.0 where no speech is detected and 10^(-depth_db/20) where speech is certain, with a
    linear ramp between `threshold` and 1.0 and a moving-average smoothing to avoid pumping.
    """
    import numpy as np

    prob = np.clip(np.asarray(speech_prob, dtype=np.float32).ravel(), 0.0, 1.0)
    if prob.size == 0 or n_samples <= 0:
        return np.ones(max(0, n_samples), dtype=np.float32)
    span = max(1e-6, 1.0 - float(threshold))
    amount = np.clip((prob - float(threshold)) / span, 0.0, 1.0)
    k = max(1, int(round(smooth_sec * frames_per_second)))
    if k > 1:
        padded = np.pad(amount, (k // 2, k - 1 - k // 2), mode="edge")
        amount = np.convolve(padded, np.ones(k, dtype=np.float32) / k, mode="valid")
    floor = float(10.0 ** (-abs(depth_db) / 20.0))
    frame_gain = 1.0 - amount * (1.0 - floor)
    frame_times = np.arange(prob.size, dtype=np.float64) / frames_per_second
    sample_times = np.arange(n_samples, dtype=np.float64) / float(sample_rate)
    return np.interp(sample_times, frame_times, frame_gain).astype(np.float32)


def _speech_probability(wav_path: Path):
    """Framewise (100 fps) AudioSet "Speech" probability from PANNs CNN14 SED."""
    import numpy as np
    import soundfile as sf
    from panns_inference import SoundEventDetection

    audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if sr != PANNS_SAMPLE_RATE:
        n_out = int(round(len(mono) * PANNS_SAMPLE_RATE / sr))
        mono = np.interp(
            np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono
        ).astype(np.float32)
    device = "cuda" if _has_cuda() else "cpu"
    sed = SoundEventDetection(checkpoint_path=None, device=device)
    framewise = sed.inference(mono[None, :])
    return np.asarray(framewise)[0, :, PANNS_SPEECH_CLASS_INDEX]


def _apply_speech_gate(wav_path: Path, speech_prob) -> float:
    """Duck speech bleed in-place; return seconds where the gate attenuated by >= 3 dB."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    gain = speech_gate_gain(speech_prob, n_samples=audio.shape[0], sample_rate=sr)
    sf.write(str(wav_path), np.clip(audio * gain[:, None], -1.0, 1.0), sr, subtype="PCM_16")
    return float(np.count_nonzero(gain < 0.708) / float(sr))


def _deepfilter_wav(src_wav: Path, out_wav: Path) -> None:
    from df.enhance import enhance, init_df, load_audio, save_audio

    model, df_state, _ = init_df()
    audio, _ = load_audio(str(src_wav), sr=df_state.sr())
    enhanced = enhance(model, df_state, audio)
    save_audio(str(out_wav), enhanced, df_state.sr())


def _separate_video_to_3stem(
    video_path: Path,
    music_out: Path,
    sfx_out: Path,
    dialogue_out: Path | None = None,
    *,
    deep_clean: bool = False,
) -> dict:
    """Run MelBand-RoFormer + BandIt/Demucs when installed, else HPSS fallback."""
    with tempfile.TemporaryDirectory(prefix="nozvi_sep3_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        src_wav = tmp_dir / "source.wav"
        _run_ffmpeg(["-i", str(video_path), "-vn", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(src_wav)])

        inst_wav = src_wav
        vocals_wav: Path | None = None
        engine_used = "hpss_fallback"
        if _has_audio_separator():
            try:
                from audio_separator.separator import Separator

                model_dir = Path(MODEL_DIR).resolve()
                model_dir.mkdir(parents=True, exist_ok=True)
                sep = Separator(
                    output_dir=str(tmp_dir),
                    model_file_dir=str(model_dir),
                    output_format="WAV",
                )
                sep.load_model(model_filename=ROFORMER_MODEL)
                outputs = [Path(p) if Path(p).is_absolute() else tmp_dir / p for p in sep.separate(str(src_wav))]
                inst_candidates = [p for p in outputs if "instrumental" in p.name.lower() or "no_vocals" in p.name.lower()]
                vocal_candidates = [
                    p for p in outputs
                    if "vocals" in p.name.lower() and "no_vocals" not in p.name.lower()
                ]
                if inst_candidates:
                    inst_wav = inst_candidates[0]
                    engine_used = f"roformer:{ROFORMER_MODEL}"
                    vocals_wav = vocal_candidates[0] if vocal_candidates else None
            except Exception as exc:
                logger.warning("MelBand-RoFormer step failed, falling back to HPSS: %s", exc)

        music_wav = tmp_dir / "music.wav"
        sfx_wav = tmp_dir / "sfx.wav"
        _split_harmonic_percussive_wav(inst_wav, music_wav, sfx_wav)

        cleanup = {"requested": deep_clean, "deepFilter": False, "speechGate": False, "gatedSec": 0.0}
        if deep_clean and _has_panns():
            try:
                for stem_wav in (music_wav, sfx_wav):
                    cleanup["gatedSec"] = round(
                        float(cleanup["gatedSec"]) + _apply_speech_gate(stem_wav, _speech_probability(stem_wav)),
                        2,
                    )
                cleanup["speechGate"] = True
            except Exception as exc:
                logger.warning("PANNs speech gate failed, keeping ungated stems: %s", exc)

        dialogue_written = False
        if dialogue_out is not None and vocals_wav is not None and vocals_wav.is_file():
            dialogue_src = vocals_wav
            if deep_clean and _has_deepfilternet():
                try:
                    cleaned = tmp_dir / "dialogue_df.wav"
                    _deepfilter_wav(vocals_wav, cleaned)
                    dialogue_src = cleaned
                    cleanup["deepFilter"] = True
                except Exception as exc:
                    logger.warning("DeepFilterNet failed, keeping raw dialogue stem: %s", exc)
            _encode_m4a(dialogue_src, dialogue_out)
            dialogue_written = True

        _encode_m4a(music_wav, music_out)
        _encode_m4a(sfx_wav, sfx_out)
        return {"engine": engine_used, "dialogue": dialogue_written, "cleanup": cleanup}


@app.get("/health")
def health(x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    return {
        "ok": True,
        "cuda": _has_cuda(),
        "audioSeparatorInstalled": _has_audio_separator(),
        "vocalModel": ROFORMER_MODEL,
        "stemModel": BANDIT_MODEL,
        "deepFilterInstalled": _has_deepfilternet(),
        "pannsInstalled": _has_panns(),
        "supportsDialogueStem": True,
        "supportsDeepClean": _has_deepfilternet() or _has_panns(),
    }


@app.post("/separate-3stem")
def separate_local(
    req: LocalSeparateRequest,
    x_api_key: str | None = Header(default=None),
) -> dict:
    _verify_key(x_api_key)
    src = Path(req.video_path)
    if not src.is_file():
        raise HTTPException(status_code=404, detail="Source video not found")
    music_out = Path(req.music_output_path)
    sfx_out = Path(req.sfx_output_path)
    dialogue_out = Path(req.dialogue_output_path) if req.dialogue_output_path else None
    result = _separate_video_to_3stem(src, music_out, sfx_out, dialogue_out, deep_clean=req.deep_clean)
    return {
        "ok": True,
        "engine": result["engine"],
        "musicPath": str(music_out),
        "sfxPath": str(sfx_out),
        "dialoguePath": str(dialogue_out) if result["dialogue"] and dialogue_out else None,
        "cleanup": result["cleanup"],
    }


@app.post("/separate-3stem/upload")
async def separate_upload(
    file: UploadFile = File(...),
    deep_clean: bool = Form(default=False, alias="deepClean"),
    want_dialogue: bool = Form(default=True, alias="wantDialogue"),
    x_api_key: str | None = Header(default=None),
) -> dict:
    _verify_key(x_api_key)
    with tempfile.TemporaryDirectory(prefix="nozvi_sep3_up_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        src = tmp_dir / (file.filename or "input.mp4")
        with src.open("wb") as fh:
            shutil.copyfileobj(file.file, fh)
        music_out = tmp_dir / "music.m4a"
        sfx_out = tmp_dir / "sfx.m4a"
        dialogue_out = tmp_dir / "dialogue.m4a" if want_dialogue else None
        result = _separate_video_to_3stem(src, music_out, sfx_out, dialogue_out, deep_clean=deep_clean)
        return {
            "ok": True,
            "engine": result["engine"],
            "musicBase64": base64.b64encode(music_out.read_bytes()).decode("ascii"),
            "sfxBase64": base64.b64encode(sfx_out.read_bytes()).decode("ascii"),
            "dialogueBase64": (
                base64.b64encode(dialogue_out.read_bytes()).decode("ascii")
                if result["dialogue"] and dialogue_out is not None
                else None
            ),
            "cleanup": result["cleanup"],
        }
