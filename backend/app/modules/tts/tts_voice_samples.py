"""Voice reference sample storage, validation and normalization."""

from __future__ import annotations

import hashlib
import logging
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.tts.tts_common import SAMPLE_RATE, TtsEngineError, VoiceGender

logger = logging.getLogger(__name__)


VOICE_SAMPLE_MIN_SECONDS = 2.0
VOICE_SAMPLE_MAX_SECONDS = 30.0
VOICE_SAMPLE_MAX_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class VoiceSampleMetadata:
    relative_path: str
    duration_seconds: float
    sha256: str


def voices_root() -> Path:
    root = Path(settings.MEDIA_DATA_DIR).resolve() / ".voices"
    root.mkdir(parents=True, exist_ok=True)
    return root


VOICE_SAMPLE_SLOTS = ("male", "female", "male_climax", "female_climax")


def voice_sample_path(market_id: Any, gender: VoiceGender) -> Path:
    """Sample file for a role slot; `<role>_climax` slots hold the climax reference voice."""
    if gender not in VOICE_SAMPLE_SLOTS:
        raise TtsEngineError("Giới tính giọng mẫu không hợp lệ.")
    market_segment = str(market_id).strip()
    if not market_segment or "/" in market_segment or "\\" in market_segment or ".." in market_segment:
        raise TtsEngineError("Mã thị trường không hợp lệ.")
    root = voices_root()
    target = (root / market_segment / f"{gender}.wav").resolve()
    if root not in target.parents:
        raise TtsEngineError("Đường dẫn file giọng mẫu không hợp lệ.")
    return target


def resolve_voice_sample_file(relative_path: str) -> Path | None:
    clean = (relative_path or "").strip()
    if not clean:
        return None
    from backend.app.modules.tts import voice_catalog

    catalog_hit = voice_catalog.resolve_catalog_sample_file(clean)
    if catalog_hit is not None:
        return catalog_hit
    root = Path(settings.MEDIA_DATA_DIR).resolve()
    candidate = (root / clean).resolve()
    voices_dir = voices_root()
    if voices_dir not in candidate.parents:
        return None
    if not candidate.is_file():
        return None
    return candidate


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_voice_sample(
    raw_bytes: bytes,
    *,
    market_id: Any,
    gender: VoiceGender,
    original_filename: str = "sample.wav",
) -> VoiceSampleMetadata:
    """Validate and normalize an uploaded reference voice file to 24 kHz mono 16-bit WAV."""
    if not raw_bytes:
        raise TtsEngineError("File giọng mẫu trống.")
    if len(raw_bytes) > VOICE_SAMPLE_MAX_BYTES:
        raise TtsEngineError("File giọng mẫu vượt quá giới hạn 20 MB.")

    suffix = Path(original_filename or "sample.wav").suffix.lower()
    if suffix not in {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".webm", ".mp4"}:
        suffix = ".audio"

    dest = voice_sample_path(market_id, gender)
    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="nozvi-voice-") as tmp_dir:
        src_path = Path(tmp_dir) / f"input{suffix}"
        wav_path = Path(tmp_dir) / "normalized.wav"
        src_path.write_bytes(raw_bytes)
        try:
            subprocess.run(
                [
                    resolve_ffmpeg_bin(),
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(src_path),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    str(SAMPLE_RATE),
                    "-c:a",
                    "pcm_s16le",
                    str(wav_path),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or b"").decode("utf-8", errors="ignore").strip()
            logger.warning("Failed to decode voice sample %s: %s", original_filename, stderr)
            raise TtsEngineError(
                "Không thể đọc file âm thanh giọng mẫu. Vui lòng chọn file WAV, MP3 hoặc M4A hợp lệ."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TtsEngineError("Quá thời gian xử lý file giọng mẫu.") from exc

        if not wav_path.is_file() or wav_path.stat().st_size <= 44:
            raise TtsEngineError("File giọng mẫu không có dữ liệu âm thanh hợp lệ.")

        _polish_reference_wav(wav_path)

        with wave.open(str(wav_path), "rb") as wav_file:
            frame_count = wav_file.getnframes()
            sample_rate = wav_file.getframerate() or SAMPLE_RATE
            duration_seconds = frame_count / float(sample_rate)

        if duration_seconds < VOICE_SAMPLE_MIN_SECONDS:
            raise TtsEngineError(
                f"File giọng mẫu quá ngắn ({duration_seconds:.1f} giây). Vui lòng tải file dài từ 3 đến 25 giây."
            )
        if duration_seconds > VOICE_SAMPLE_MAX_SECONDS:
            raise TtsEngineError(
                f"File giọng mẫu quá dài ({duration_seconds:.1f} giây). Vui lòng cắt ngắn trong khoảng 3 đến 25 giây."
            )

        sha = file_sha256(wav_path)
        tmp_dest = dest.with_suffix(".wav.tmp")
        tmp_dest.write_bytes(wav_path.read_bytes())
        tmp_dest.replace(dest)

    rel_path = dest.relative_to(Path(settings.MEDIA_DATA_DIR).resolve()).as_posix()
    return VoiceSampleMetadata(
        relative_path=rel_path,
        duration_seconds=round(duration_seconds, 2),
        sha256=sha,
    )


def _polish_reference_wav(wav_path: Path) -> None:
    """Trim excessive leading silence (>200ms) and gently boost quiet reference samples (mean < -28 dBFS)."""
    import array
    import math

    with wave.open(str(wav_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            return
        sr = wf.getframerate() or SAMPLE_RATE
        raw = wf.readframes(wf.getnframes())
    if len(raw) < 4:
        return

    samples = array.array("h")
    samples.frombytes(raw)
    if not samples:
        return

    modified = False
    # 1. Trim leading silence if > 200ms (preserve 50ms lead-in)
    frame_len = max(1, sr // 100)  # 10ms frames
    rms_thresh = 184.0  # ~ -45 dBFS
    first_active_frame = 0
    total_frames = len(samples) // frame_len
    for idx in range(total_frames):
        seg = samples[idx * frame_len : (idx + 1) * frame_len]
        rms = math.sqrt(sum(s * s for s in seg) / len(seg))
        if rms >= rms_thresh:
            first_active_frame = idx
            break
    if first_active_frame > 20:
        keep_from = max(0, (first_active_frame - 5) * frame_len)
        samples = samples[keep_from:]
        modified = True

    # 2. Gentle linear gain boost for quiet samples (mean < -28 dBFS) without dynamic compression
    if samples:
        rms_all = math.sqrt(sum(s * s for s in samples) / len(samples))
        peak = max(abs(s) for s in samples)
        if rms_all > 1.0 and peak > 0:
            mean_dbfs = 20.0 * math.log10(rms_all / 32768.0)
            if mean_dbfs < -28.0:
                target_gain = 10.0 ** ((-20.0 - mean_dbfs) / 20.0)
                max_safe_gain = (32767.0 * (10.0 ** (-1.5 / 20.0))) / float(peak)
                gain = min(target_gain, max_safe_gain)
                if gain > 1.05:
                    samples = array.array(
                        "h",
                        (max(-32768, min(32767, int(round(s * gain)))) for s in samples),
                    )
                    modified = True

    if modified:
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(samples.tobytes())


def delete_voice_sample_file(market_id: Any, gender: VoiceGender) -> None:
    target = voice_sample_path(market_id, gender)
    if target.is_file():
        target.unlink()
