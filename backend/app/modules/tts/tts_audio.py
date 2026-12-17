"""PCM audio helpers: decoding, silence trimming, tempo and cue-window fitting."""

from __future__ import annotations

import asyncio
import io
import subprocess
import wave
from pathlib import Path

import numpy as np

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.shared import hardware_policy
from backend.app.modules.tts.tts_common import (
    BYTES_PER_MS,
    MAX_NATURAL_ATEMPO,
    SAMPLE_RATE,
    DurationExceededError,
    TtsEngineError,
)


def decode_audio_to_pcm24k(audio_path: Path, *, tempo: float | None = None) -> bytes:
    """Decode any audio file to 24 kHz mono 16-bit signed PCM, optionally applying atempo."""
    cmd = [resolve_ffmpeg_bin(), "-v", "error", "-i", str(audio_path)]
    if tempo is not None and abs(tempo - 1.0) > 1e-3:
        clamped = max(0.5, min(2.0, float(tempo)))
        cmd.extend(["-af", f"atempo={clamped:.4f}"])
    cmd.extend([*hardware_policy.ffmpeg_thread_args(), "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"])
    try:
        proc = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            timeout=120,
            **hardware_policy.subprocess_priority_kwargs(),
        )
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or b"").decode("utf-8", errors="ignore").strip()
        raise TtsEngineError(f"Không thể giải mã âm thanh giọng đọc: {stderr or 'lỗi FFmpeg'}") from exc
    return proc.stdout


def trim_pcm_silence(pcm_bytes: bytes) -> bytes:
    """Trim leading and trailing near-silence from raw 24 kHz mono 16-bit PCM in pure NumPy."""
    if len(pcm_bytes) < BYTES_PER_MS * 100:
        return pcm_bytes
    samples = np.frombuffer(pcm_bytes, dtype="<i2")
    frame_len = SAMPLE_RATE // 100  # 10ms = 240 samples
    n_frames = len(samples) // frame_len
    if n_frames <= 4:
        return pcm_bytes
    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len).astype(np.float32)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    # -45 dBFS on int16 (32768 * 10^(-45/20) ~= 184)
    active = np.flatnonzero(rms >= 184.0)
    if active.size == 0:
        return pcm_bytes
    start_frame = max(0, int(active[0]) - 2)  # keep 20ms lead-in
    end_frame = min(n_frames, int(active[-1]) + 3)  # keep 20ms tail
    trimmed = samples[start_frame * frame_len : end_frame * frame_len]
    if trimmed.size < (SAMPLE_RATE * 60) // 1000:
        return pcm_bytes
    return trimmed.tobytes()


def decode_wav_bytes_to_pcm24k(raw_bytes: bytes, temp_dir: Path, cue_index: int) -> bytes:
    """Fast-path decode for 24 kHz mono 16-bit WAV in memory; FFmpeg fallback otherwise."""
    try:
        with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
            if (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == SAMPLE_RATE
            ):
                return wf.readframes(wf.getnframes())
    except Exception:
        pass
    clip = temp_dir / f"omni_{cue_index}.wav"
    clip.write_bytes(raw_bytes)
    return decode_audio_to_pcm24k(clip)


def decode_mp3_bytes_to_pcm24k(mp3_bytes: bytes) -> bytes:
    """Decode MP3 bytes directly in memory to 24 kHz mono s16le PCM via PyAV (FFmpeg pipe fallback)."""
    if not mp3_bytes:
        return b""
    try:
        import av

        chunks: list[bytes] = []
        with av.open(io.BytesIO(mp3_bytes), mode="r", format="mp3") as container:
            audio_stream = next(
                (s for s in container.streams if s.type == "audio"), None
            )
            if audio_stream is None:
                return b""
            resampler = av.AudioResampler(
                format="s16",
                layout="mono",
                rate=SAMPLE_RATE,
            )
            for frame in container.decode(audio_stream):
                resampled = resampler.resample(frame)
                if resampled is None:
                    continue
                frames = resampled if isinstance(resampled, (list, tuple)) else [resampled]
                for r_frame in frames:
                    chunks.append(bytes(r_frame.planes[0]))
            flushed = resampler.resample(None)
            if flushed:
                frames = flushed if isinstance(flushed, (list, tuple)) else [flushed]
                for r_frame in frames:
                    chunks.append(bytes(r_frame.planes[0]))
        return b"".join(chunks)
    except Exception:
        cmd = [
            resolve_ffmpeg_bin(),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-threads",
            "1",
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "pipe:1",
        ]
        proc = subprocess.run(
            cmd,
            input=mp3_bytes,
            check=True,
            capture_output=True,
            timeout=60,
            **hardware_policy.subprocess_priority_kwargs(),
        )
        return proc.stdout


def apply_pcm_atempo(pcm_bytes: bytes, tempo: float) -> bytes:
    """Apply FFmpeg atempo filter to raw 24 kHz mono 16-bit PCM bytes (supports >2.0 via chaining)."""
    factor = max(0.5, float(tempo))
    filters: list[str] = []
    while factor > 2.0:
        filters.append("atempo=2.0")
        factor /= 2.0
    filters.append(f"atempo={max(0.5, min(2.0, factor)):.4f}")
    cmd = [
        resolve_ffmpeg_bin(),
        "-v",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-af",
        ",".join(filters),
        "-threads",
        "1",
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "pipe:1",
    ]
    proc = subprocess.run(
        cmd,
        input=pcm_bytes,
        check=True,
        capture_output=True,
        timeout=120,
        **hardware_policy.subprocess_priority_kwargs(),
    )
    return proc.stdout


def has_active_speech(pcm_bytes: bytes) -> bool:
    """Return True if raw 24 kHz mono 16-bit PCM contains signal above -45 dBFS."""
    if len(pcm_bytes) < BYTES_PER_MS * 20:
        return False
    samples = np.frombuffer(pcm_bytes, dtype="<i2")
    frame_len = SAMPLE_RATE // 100
    n_frames = len(samples) // frame_len
    if n_frames <= 0:
        return False
    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len).astype(np.float32)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    return bool(np.any(rms >= 184.0))


def _apply_pcm_fade_out(pcm_bytes: bytes, fade_ms: int = 35) -> bytes:
    """Apply a smooth linear fade-out to the tail of 24 kHz mono s16le PCM."""
    if len(pcm_bytes) < BYTES_PER_MS * 10:
        return pcm_bytes
    samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32).copy()
    fade_samples = min(
        max(1, int(fade_ms) * (SAMPLE_RATE // 1000)),
        max(1, samples.size // 4),
    )
    ramp = np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
    samples[-fade_samples:] *= ramp
    return np.clip(samples, -32768.0, 32767.0).astype("<i2").tobytes()


async def fit_pcm_to_window(
    initial_pcm: bytes,
    max_duration_ms: int,
    *,
    base_tempo: float = 1.0,
    max_natural_atempo: float = MAX_NATURAL_ATEMPO,
    allow_short_compress: bool = False,
    allow_graceful_truncate: bool = False,
) -> bytes:
    """Trim silence and apply single-pass chained atempo when PCM audio needs rate or window adjustment."""
    max_bytes = max(BYTES_PER_MS, int(max_duration_ms) * BYTES_PER_MS)
    clamped_base = max(0.5, min(2.0, float(base_tempo)))
    natural_cap = max(1.05, min(MAX_NATURAL_ATEMPO, float(max_natural_atempo)))
    has_base_tempo = abs(clamped_base - 1.0) >= 0.05

    if not has_base_tempo and len(initial_pcm) <= max_bytes:
        return initial_pcm

    pcm = await asyncio.to_thread(trim_pcm_silence, initial_pcm)
    projected_bytes = len(pcm) / clamped_base
    if projected_bytes <= max_bytes:
        if has_base_tempo:
            adjusted = await asyncio.to_thread(apply_pcm_atempo, pcm, clamped_base)
            return adjusted[:max_bytes] if len(adjusted) > max_bytes else adjusted
        return pcm

    cue_seconds = max(0.2, float(max_duration_ms) / 1000.0)
    ratio = projected_bytes / float(max_bytes)
    if ratio <= natural_cap:
        total_tempo = clamped_base * min(natural_cap, ratio * 1.03)
        adjusted = await asyncio.to_thread(apply_pcm_atempo, pcm, total_tempo)
        if len(adjusted) <= max_bytes:
            return adjusted
        if len(adjusted) <= max_bytes + BYTES_PER_MS * 40:
            return adjusted[:max_bytes]

    # For real speech exceeding 2.0x, apply single-pass chained FFmpeg atempo (e.g. 2.0 * 1.5)
    # so long movie dubbing jobs do not abort mid-way on dense or short cues.
    if allow_short_compress and has_active_speech(pcm):
        max_adaptive_ratio = 4.5 if cue_seconds <= 1.2 else 3.5
        if ratio <= max_adaptive_ratio:
            adjusted = await asyncio.to_thread(
                apply_pcm_atempo, pcm, clamped_base * ratio * 1.04
            )
            return adjusted[:max_bytes]

    # Final zero-crash graceful fit: works even for very quiet/short cues (e.g. 0.32s "Oo.")
    # whose RMS is below -45 dBFS, ensuring no single cue aborts a multi-thousand-cue job.
    if allow_graceful_truncate:
        adjusted = await asyncio.to_thread(
            apply_pcm_atempo,
            pcm,
            min(clamped_base * ratio * 1.04, 4.5 * clamped_base),
        )
        return await asyncio.to_thread(
            _apply_pcm_fade_out,
            adjusted[:max_bytes],
            35,
        )

    raise DurationExceededError("Lời đọc vượt thời lượng của câu")
