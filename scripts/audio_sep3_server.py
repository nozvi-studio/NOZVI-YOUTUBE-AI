"""Standalone GPU sidecar for cinematic 3-stem audio separation (dialogue / music / SFX).

Runs in an isolated Python environment (`.venv-gpu-audio`) on `127.0.0.1:8882` so the main
NOZVI media worker stays free of these packages.

Pipeline, per overlapping chunk of `AUDIO_SEP3_CHUNK_SECONDS` (default 300 s):
1. BS-RoFormer (`audio-separator`) removes the original dialogue: instrumental + vocals.
2. A harmonic/percussive filter splits the instrumental into music (harmonic) and SFX (transients).
   No available model separates music from effects, so this split stays a filter by design.
3. Optional deep clean: PANNs ducks speech bleed in music/SFX, DeepFilterNet denoises dialogue
   (DeepFilterNet has no Windows wheel and needs Rust, so it is normally absent there).
Chunks are crossfaded back together and streamed to disk, so memory does not grow with length.

Without the AI vocal remover the sidecar refuses to separate (`ai_unavailable`): the filter alone
would keep the original dialogue in the music bed, which is worse than the backend's 2-stem path.

Usage:
    uvicorn scripts.audio_sep3_server:app --host 127.0.0.1 --port 8882
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from contextlib import asynccontextmanager
import hmac
import importlib.util
import logging
import os
from pathlib import Path
import shutil
import subprocess
import queue
import tempfile
import threading
import time
from typing import Protocol
import uuid
import urllib.request

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from scripts.sep3_chunking import OverlapJoiner, plan_chunks

logger = logging.getLogger("audio_sep3_server")
logging.basicConfig(level=logging.INFO)

API_KEY = os.getenv("AUDIO_SEP3_API_KEY", "").strip()
ROFORMER_MODEL = os.getenv(
    "AUDIO_SEP3_VOCAL_MODEL",
    "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
).strip()
MODEL_DIR = os.getenv("AUDIO_SEP3_MODEL_DIR", "./models/audio-sep3").strip()
FFMPEG_BIN = os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg"
CHUNK_SEC = float(os.getenv("AUDIO_SEP3_CHUNK_SECONDS", "300"))
OVERLAP_SEC = float(os.getenv("AUDIO_SEP3_OVERLAP_SECONDS", "2"))
SPEECH_GATE_THRESHOLD = float(os.getenv("AUDIO_SEP3_SPEECH_GATE_THRESHOLD", "0.35"))
SPEECH_GATE_DEPTH_DB = float(os.getenv("AUDIO_SEP3_SPEECH_GATE_DEPTH_DB", "18"))
PANNS_SPEECH_CLASS_INDEX = 0  # AudioSet ontology: index 0 = "Speech"
PANNS_SAMPLE_RATE = 32000
PANNS_FRAMES_PER_SECOND = 100.0
# panns_inference reads its label file from this fixed directory at import time.
PANNS_DIR = Path.home() / "panns_data"
PANNS_LABELS_URL = "http://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv"
PANNS_SED_URL = "https://zenodo.org/record/3987831/files/Cnn14_DecisionLevelMax_mAP%3D0.385.pth?download=1"
PANNS_SED_MIN_BYTES = 3e8
SAMPLE_RATE = 44100
TEMP_PREFIX = "nozvi_sep3_"
# Held open for the whole life of a temp dir: on Windows an open file cannot be deleted, which is
# how a new sidecar process tells a live job's dir from one orphaned by a killed process.
LOCK_NAME = ".nozvi_sep3.lock"


def cleanup_orphan_temp_dirs(base: Path | None = None) -> int:
    """Delete temp dirs left by killed sidecar processes; return how many were removed."""
    root = Path(base) if base is not None else Path(tempfile.gettempdir())
    removed = 0
    try:
        candidates = [d for d in root.iterdir() if d.is_dir() and d.name.startswith(TEMP_PREFIX)]
    except OSError:
        return 0
    for folder in candidates:
        lock = folder / LOCK_NAME
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            continue  # lock held open: a live job owns this dir
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            removed += 1
    return removed


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    removed = cleanup_orphan_temp_dirs()
    if removed:
        logger.info("Removed %d orphaned 3-stem temp dirs", removed)
    yield


app = FastAPI(title="NOZVI 3-Stem Audio Separation Sidecar", version="2.0.0", lifespan=_lifespan)


class LocalSeparateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    video_path: str = Field(alias="videoPath")
    music_output_path: str = Field(alias="musicOutputPath")
    sfx_output_path: str = Field(alias="sfxOutputPath")
    dialogue_output_path: str | None = Field(default=None, alias="dialogueOutputPath")
    deep_clean: bool = Field(default=False, alias="deepClean")


class AiUnavailable(RuntimeError):
    """The AI vocal remover cannot run on this host."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class JobCancelled(RuntimeError):
    """Separation was cancelled between two chunks."""


def _verify_key(x_api_key: str | None) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _ai_unavailable_http(exc: AiUnavailable) -> HTTPException:
    return HTTPException(status_code=503, detail={"code": "ai_unavailable", "reason": exc.reason})


def _has_cuda() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def ai_status() -> tuple[bool, str]:
    """Whether BS-RoFormer can run here, and why not when it cannot."""
    try:
        import audio_separator.separator  # noqa: F401
    except Exception as exc:
        return False, f"audio_separator import failed: {exc.__class__.__name__}: {exc}"[:240]
    if not _has_cuda():
        return False, "torch has no CUDA"
    return True, ""


def _has_deepfilternet() -> bool:
    return importlib.util.find_spec("df") is not None


def _has_panns() -> bool:
    # Importing panns_inference without its label file shells out to `wget`; only look it up.
    return importlib.util.find_spec("panns_inference") is not None


def _download(url: str, target: Path) -> None:
    tmp = target.with_name(f"{target.name}.{os.getpid()}.part")
    with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh, length=1024 * 1024)
    os.replace(tmp, target)


def ensure_panns_files() -> Path | None:
    """Fetch the PANNs label file and SED checkpoint once; return the checkpoint or None on failure."""
    labels = PANNS_DIR / "class_labels_indices.csv"
    ckpt = PANNS_DIR / "Cnn14_DecisionLevelMax.pth"
    try:
        PANNS_DIR.mkdir(parents=True, exist_ok=True)
        if not labels.is_file() or labels.stat().st_size == 0:
            _download(PANNS_LABELS_URL, labels)
        if not ckpt.is_file() or ckpt.stat().st_size < PANNS_SED_MIN_BYTES:
            _download(PANNS_SED_URL, ckpt)
        return ckpt
    except Exception as exc:
        logger.warning("PANNs files unavailable, speech gate disabled: %s", exc)
        return None


class VocalRemover(Protocol):
    def split(self, chunk_wav: Path, work_dir: Path) -> tuple[Path, Path | None]:
        """Return (instrumental, vocals) WAV paths for one chunk."""


class RoformerRemover:
    """BS-RoFormer vocal remover; the model is loaded once and reused for every chunk."""

    def __init__(self, model_dir: Path, model_name: str, output_dir: Path) -> None:
        from audio_separator.separator import Separator

        model_dir.mkdir(parents=True, exist_ok=True)
        self.engine = f"roformer:{model_name}"
        self._output_dir = output_dir
        self._sep = Separator(output_dir=str(output_dir), model_file_dir=str(model_dir), output_format="WAV")
        self._sep.load_model(model_filename=model_name)

    def split(self, chunk_wav: Path, work_dir: Path) -> tuple[Path, Path | None]:
        outputs = [Path(p) if Path(p).is_absolute() else self._output_dir / p for p in self._sep.separate(str(chunk_wav))]
        inst = [p for p in outputs if "instrumental" in p.name.lower() or "no_vocals" in p.name.lower()]
        vocals = [p for p in outputs if "vocals" in p.name.lower() and "no_vocals" not in p.name.lower()]
        if not inst:
            raise RuntimeError(f"vocal remover produced no instrumental stem: {[p.name for p in outputs]}")
        return inst[0], (vocals[0] if vocals else None)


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



class _SpeechGate:
    """PANNs SED model, loaded lazily once per separation."""

    def __init__(self, checkpoint: Path) -> None:
        from panns_inference import SoundEventDetection

        self._sed = SoundEventDetection(checkpoint_path=str(checkpoint), device="cuda" if _has_cuda() else "cpu")

    def speech_probability(self, wav_path: Path):
        import numpy as np
        import soundfile as sf

        audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
        mono = audio.mean(axis=1)
        if sr != PANNS_SAMPLE_RATE:
            n_out = int(round(len(mono) * PANNS_SAMPLE_RATE / sr))
            mono = np.interp(np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono).astype(np.float32)
        framewise = self._sed.inference(mono[None, :])
        return np.asarray(framewise)[0, :, PANNS_SPEECH_CLASS_INDEX]


def _read_block(path: Path, frames: int, channels: int):
    """Read a stem WAV as float32 with exactly `frames` rows and `channels` columns."""
    import numpy as np
    import soundfile as sf

    data, _ = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] != channels:
        data = np.repeat(data.mean(axis=1, keepdims=True), channels, axis=1)
    if len(data) < frames:
        data = np.pad(data, ((0, frames - len(data)), (0, 0)))
    return data[:frames]


def _separate_video_to_3stem(
    video_path: Path,
    music_out: Path,
    sfx_out: Path,
    dialogue_out: Path | None = None,
    *,
    deep_clean: bool = False,
    remover: VocalRemover | None = None,
    on_chunk: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    on_phase: Callable[[str], None] | None = None,
    chunk_sec: float = CHUNK_SEC,
    overlap_sec: float = OVERLAP_SEC,
) -> dict:
    """Separate in overlapping chunks; raise AiUnavailable without a vocal remover."""
    import numpy as np
    import soundfile as sf

    def phase(name: str) -> None:
        if on_phase is not None:
            on_phase(name)

    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX, ignore_cleanup_errors=True) as tmp_dir_str, \
            (Path(tmp_dir_str) / LOCK_NAME).open("w"):
        tmp_dir = Path(tmp_dir_str)
        if remover is None:
            ready, reason = ai_status()
            if not ready:
                raise AiUnavailable(reason)
            sep_out = tmp_dir / "separator"
            sep_out.mkdir()
            phase("loading_model")
            remover = RoformerRemover(Path(MODEL_DIR).resolve(), ROFORMER_MODEL, sep_out)
        engine = str(getattr(remover, "engine", "custom"))

        src_wav = tmp_dir / "source.wav"
        phase("extracting")
        _run_ffmpeg(["-i", str(video_path), "-vn", "-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(src_wav)])
        info = sf.info(str(src_wav))
        sr, channels = int(info.samplerate), int(info.channels)
        chunks = plan_chunks(int(info.frames), sr, chunk_sec, overlap_sec)
        overlap = int(round(overlap_sec * sr))
        if on_chunk is not None:
            on_chunk(0, len(chunks))

        gate: _SpeechGate | None = None
        cleanup = {"requested": deep_clean, "deepFilter": False, "speechGate": False, "gatedSec": 0.0}
        if deep_clean and _has_panns():
            phase("preparing_cleanup")
            checkpoint = ensure_panns_files()
            if checkpoint is not None:
                try:
                    gate = _SpeechGate(checkpoint)
                except Exception as exc:
                    logger.warning("PANNs speech gate failed to load, keeping ungated stems: %s", exc)
        use_deepfilter = deep_clean and _has_deepfilternet()

        music_wav, sfx_wav, dialogue_wav = tmp_dir / "music.wav", tmp_dir / "sfx.wav", tmp_dir / "dialogue.wav"
        music_join = OverlapJoiner(music_wav, sr, channels, overlap)
        sfx_join = OverlapJoiner(sfx_wav, sr, channels, overlap)
        dialogue_join = OverlapJoiner(dialogue_wav, sr, channels, overlap) if dialogue_out is not None else None
        got_vocals = False
        try:
            for index, (start, stop) in enumerate(chunks):
                if should_cancel is not None and should_cancel():
                    raise JobCancelled(f"cancelled before chunk {index + 1}/{len(chunks)}")
                phase("chunk")
                frames = stop - start
                work = tmp_dir / f"chunk_{index:04d}"
                work.mkdir()
                chunk_wav = work / f"chunk_{index:04d}.wav"
                block, _ = sf.read(str(src_wav), start=start, stop=stop, dtype="float32", always_2d=True)
                sf.write(str(chunk_wav), block, sr, subtype="PCM_16")
                del block

                inst_wav, vocals_wav = remover.split(chunk_wav, work)
                chunk_music, chunk_sfx = work / "music.wav", work / "sfx.wav"
                _split_harmonic_percussive_wav(inst_wav, chunk_music, chunk_sfx)

                if gate is not None:
                    try:
                        for stem_wav in (chunk_music, chunk_sfx):
                            gated = _apply_speech_gate(stem_wav, gate.speech_probability(stem_wav))
                            cleanup["gatedSec"] = round(float(cleanup["gatedSec"]) + gated, 2)
                        cleanup["speechGate"] = True
                    except Exception as exc:
                        logger.warning("PANNs speech gate failed on chunk %d: %s", index + 1, exc)

                music_join.push(_read_block(chunk_music, frames, channels))
                sfx_join.push(_read_block(chunk_sfx, frames, channels))
                if dialogue_join is not None:
                    dialogue_src = vocals_wav if vocals_wav is not None and vocals_wav.is_file() else None
                    if dialogue_src is not None:
                        got_vocals = True
                        if use_deepfilter:
                            try:
                                cleaned = work / "dialogue_df.wav"
                                _deepfilter_wav(dialogue_src, cleaned)
                                dialogue_src = cleaned
                                cleanup["deepFilter"] = True
                            except Exception as exc:
                                logger.warning("DeepFilterNet failed on chunk %d: %s", index + 1, exc)
                        dialogue_join.push(_read_block(dialogue_src, frames, channels))
                    else:
                        dialogue_join.push(np.zeros((frames, channels), dtype=np.float32))

                for produced in (inst_wav, vocals_wav):
                    if produced is not None and produced != chunk_wav and produced.parent != work:
                        produced.unlink(missing_ok=True)
                shutil.rmtree(work, ignore_errors=True)
                if on_chunk is not None:
                    on_chunk(index + 1, len(chunks))
        finally:
            music_join.close()
            sfx_join.close()
            if dialogue_join is not None:
                dialogue_join.close()

        src_wav.unlink(missing_ok=True)
        phase("encoding")
        dialogue_written = False
        if dialogue_out is not None and got_vocals:
            _encode_m4a(dialogue_wav, dialogue_out)
            dialogue_written = True
        _encode_m4a(music_wav, music_out)
        _encode_m4a(sfx_wav, sfx_out)
        return {"engine": engine, "dialogue": dialogue_written, "cleanup": cleanup, "chunks": len(chunks)}


@app.get("/health")
def health(x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    ai_ready, ai_reason = ai_status()
    return {
        "ok": True,
        "cuda": _has_cuda(),
        "aiReady": ai_ready,
        "aiReason": ai_reason,
        "audioSeparatorInstalled": importlib.util.find_spec("audio_separator") is not None,
        "vocalModel": ROFORMER_MODEL,
        "deepFilterInstalled": _has_deepfilternet(),
        "pannsInstalled": _has_panns(),
        "supportsDialogueStem": True,
        "supportsDeepClean": _has_deepfilternet() or _has_panns(),
    }


def _local_result(req: LocalSeparateRequest, result: dict) -> dict:
    dialogue_out = Path(req.dialogue_output_path) if req.dialogue_output_path else None
    return {
        "ok": True,
        "engine": result["engine"],
        "musicPath": str(Path(req.music_output_path)),
        "sfxPath": str(Path(req.sfx_output_path)),
        "dialoguePath": str(dialogue_out) if result["dialogue"] and dialogue_out else None,
        "cleanup": result["cleanup"],
        "chunks": result["chunks"],
    }


def _run_local(req: LocalSeparateRequest, **kwargs) -> dict:
    src = Path(req.video_path)
    if not src.is_file():
        raise HTTPException(status_code=404, detail="Source video not found")
    dialogue_out = Path(req.dialogue_output_path) if req.dialogue_output_path else None
    result = _separate_video_to_3stem(
        src, Path(req.music_output_path), Path(req.sfx_output_path), dialogue_out, deep_clean=req.deep_clean, **kwargs
    )
    return _local_result(req, result)


@app.post("/separate-3stem")
def separate_local(
    req: LocalSeparateRequest,
    x_api_key: str | None = Header(default=None),
) -> dict:
    _verify_key(x_api_key)
    try:
        return _run_local(req)
    except AiUnavailable as exc:
        raise _ai_unavailable_http(exc) from exc


@app.post("/separate-3stem/upload")
async def separate_upload(
    file: UploadFile = File(...),
    deep_clean: bool = Form(default=False, alias="deepClean"),
    want_dialogue: bool = Form(default=True, alias="wantDialogue"),
    x_api_key: str | None = Header(default=None),
) -> dict:
    _verify_key(x_api_key)
    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX + "up_", ignore_cleanup_errors=True) as tmp_dir_str, \
            (Path(tmp_dir_str) / LOCK_NAME).open("w"):
        tmp_dir = Path(tmp_dir_str)
        src = tmp_dir / Path(file.filename or "input.mp4").name
        with src.open("wb") as fh:
            shutil.copyfileobj(file.file, fh)
        music_out = tmp_dir / "music.m4a"
        sfx_out = tmp_dir / "sfx.m4a"
        dialogue_out = tmp_dir / "dialogue.m4a" if want_dialogue else None
        try:
            result = _separate_video_to_3stem(src, music_out, sfx_out, dialogue_out, deep_clean=deep_clean)
        except AiUnavailable as exc:
            raise _ai_unavailable_http(exc) from exc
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
            "chunks": result["chunks"],
        }


# ---------------------------------------------------------------------------
# Background jobs: one worker thread, jobs run one at a time (the GPU is shared).
# ---------------------------------------------------------------------------

JOB_RETENTION_SEC = 3600.0


class _Job:
    def __init__(self, req: LocalSeparateRequest) -> None:
        self.id = uuid.uuid4().hex
        self.req = req
        self.state = "queued"
        self.phase = ""
        self.chunks_done = 0
        self.chunks_total = 0
        self.result: dict | None = None
        self.error: str | None = None
        self.cancel = threading.Event()
        self.finished_at: float | None = None

    def snapshot(self) -> dict:
        if self.state == "done":
            progress = 100
        elif self.chunks_total:
            progress = int(self.chunks_done * 100 / self.chunks_total)
        else:
            progress = 0
        return {
            "jobId": self.id,
            "state": self.state,
            "phase": self.phase,
            "chunksDone": self.chunks_done,
            "chunksTotal": self.chunks_total,
            "progress": progress,
            "result": self.result,
            "error": self.error,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue[_Job] = queue.Queue()
        self._worker: threading.Thread | None = None

    def submit(self, req: LocalSeparateRequest) -> str:
        job = _Job(req)
        with self._lock:
            self._prune()
            self._jobs[job.id] = job
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run_forever, name="sep3-jobs", daemon=True)
                self._worker.start()
        self._queue.put(job)
        return job.id

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.snapshot() if job is not None else None

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            job.cancel.set()
            if job.state == "queued":
                self._finish(job, "cancelled")
            return True

    def _prune(self) -> None:
        cutoff = time.monotonic() - JOB_RETENTION_SEC
        for job_id in [k for k, j in self._jobs.items() if j.finished_at is not None and j.finished_at < cutoff]:
            del self._jobs[job_id]

    def _finish(self, job: _Job, state: str, *, result: dict | None = None, error: str | None = None) -> None:
        job.state = state
        job.result = result
        job.error = error
        job.finished_at = time.monotonic()

    def _run_forever(self) -> None:
        while True:
            job = self._queue.get()
            with self._lock:
                if job.state != "queued":
                    continue
                job.state = "running"
            self._run(job)

    def _run(self, job: _Job) -> None:
        def on_chunk(done: int, total: int) -> None:
            with self._lock:
                job.chunks_done, job.chunks_total = done, total

        def on_phase(name: str) -> None:
            with self._lock:
                job.phase = name

        try:
            result = _run_local(job.req, on_chunk=on_chunk, should_cancel=job.cancel.is_set, on_phase=on_phase)
        except JobCancelled:
            outcome = ("cancelled", None, None)
        except AiUnavailable as exc:
            outcome = ("failed", None, f"ai_unavailable: {exc.reason}")
        except HTTPException as exc:
            outcome = ("failed", None, str(exc.detail))
        except Exception as exc:
            logger.exception("3-stem job %s failed", job.id)
            outcome = ("failed", None, f"{exc.__class__.__name__}: {exc}"[:500])
        else:
            outcome = ("done", result, None)
        with self._lock:
            self._finish(job, outcome[0], result=outcome[1], error=outcome[2])


JOBS = JobManager()


@app.post("/jobs", status_code=202)
def create_job(req: LocalSeparateRequest, x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    ready, reason = ai_status()
    if not ready:
        raise _ai_unavailable_http(AiUnavailable(reason))
    return {"jobId": JOBS.submit(req)}


@app.get("/jobs/{job_id}")
def get_job(job_id: str, x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.delete("/jobs/{job_id}", status_code=202)
def cancel_job(job_id: str, x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    if not JOBS.cancel(job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    return {"jobId": job_id, "cancelRequested": True}


def prefetch_models(
    *,
    remover_factory: Callable[[Path, str, Path], object] = RoformerRemover,
    panns: Callable[[], Path | None] = ensure_panns_files,
    has_panns: Callable[[], bool] = _has_panns,
) -> list[str]:
    """Download (and load once) the models a 3-stem job needs; return error messages, empty when ready.

    Uses the same MODEL_DIR / ROFORMER_MODEL as the running sidecar, so setup fills the cache it reads.
    """
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX, ignore_cleanup_errors=True) as tmp:
        try:
            remover_factory(Path(MODEL_DIR).resolve(), ROFORMER_MODEL, Path(tmp))
        except Exception as exc:
            errors.append(f"Khong tai duoc model RoFormer {ROFORMER_MODEL}: {exc.__class__.__name__}: {exc}"[:400])
    if has_panns() and panns() is None:
        errors.append("Khong tai duoc model PANNs (loc sach sau), xem log o tren.")
    return errors


if __name__ == "__main__":
    import sys

    if "--prefetch" not in sys.argv[1:]:
        print("Chay sidecar bang: python -m uvicorn scripts.audio_sep3_server:app --port 8882")
        print("Tai san model: python -m scripts.audio_sep3_server --prefetch")
        raise SystemExit(2)
    problems = prefetch_models()
    for problem in problems:
        print(f"[LOI] {problem}")
    if not problems:
        print(f"[OK] Model tach 3 lop da san sang: {Path(MODEL_DIR).resolve()}")
    raise SystemExit(1 if problems else 0)
