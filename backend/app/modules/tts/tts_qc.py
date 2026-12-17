"""Fast in-process acoustic quality control, normalization, and FLAC cache helpers for TTS cues.

Operates on 24 kHz mono signed 16-bit little-endian PCM (the internal format shared by
`tts_engines.py` and `narration.py`):
- Per-language natural `atempo` speed caps (avoiding unnatural chipmunk speed-up).
- Internal dead-silence detector (catching multi-word hallucination gaps inside a cue).
- Spectral high-band shrillness detector + pure-NumPy high-shelf de-esser.
- Voiced F0 pitch/gender sanity check via `parselmouth` (when available).
- Speaker voice-drift detection via cached 3D-Speaker CAM++ (`sherpa_onnx`) embeddings.
- Bounded active-RMS cue loudness normalization with soft peak limiting.
- Lossless in-process FLAC compression/decompression via `soundfile` (~65% smaller cue cache).
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import logging
import math
from pathlib import Path
import threading
import wave

import numpy as np

from backend.app.core.config import settings
from backend.app.modules.tts import voice_catalog

logger = logging.getLogger(__name__)

SAMPLE_RATE = 24000
BYTES_PER_MS = SAMPLE_RATE * 2 // 1000  # 48 bytes/ms

# Per-language ceiling for natural FFmpeg atempo before preferring text condensation.
LANGUAGE_MAX_ATEMPO: dict[str, float] = {
    "ko": 1.20,
    "ja": 1.20,
    "ar": 1.25,
    "hi": 1.25,
    "tr": 1.25,
    "en": 1.35,
    "es": 1.35,
    "fr": 1.35,
    "vi": 1.35,
    "fil": 1.35,
    "th": 1.35,
    "id": 1.35,
    "ru": 1.35,
}
DEFAULT_MAX_NATURAL_ATEMPO = 1.35

# Acoustic QC thresholds (conservative to prevent false positives on expressive speech)
ACTIVE_FRAME_RMS_FLOOR = 184.0  # ~ -45 dBFS
SILENT_FRAME_RMS_CEIL = 104.0  # ~ -50 dBFS
MAX_INTERNAL_SILENCE_MS = 850
MILD_SHRILL_RATIO = 0.48
SEVERE_SHRILL_RATIO = 0.85
MALE_F0_MAX_HZ = 255.0
FEMALE_F0_MIN_HZ = 120.0
MIN_F0_CHECK_MS = 800
MIN_DRIFT_CHECK_MS = 1400
VOICE_DRIFT_MIN_COSINE = 0.40

_CAMPPLUS_MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
_extractor_lock = threading.Lock()
_extractor_loaded = False
_extractor_instance = None
_ref_embedding_cache: dict[tuple[str, int], np.ndarray] = {}


@dataclass(frozen=True, slots=True)
class QcReport:
    ok: bool
    reason: str | None = None
    needs_deess: bool = False
    rms_dbfs: float = -96.0
    high_band_ratio: float = 0.0
    max_internal_silence_ms: int = 0
    median_f0_hz: float | None = None
    speaker_similarity: float | None = None


QC_STATUS_OK = "ok"
QC_STATUS_RECOVERED = "recovered"
QC_STATUS_FLAGGED = "flagged"


def summarize_qc_outcome(
    first: QcReport,
    *,
    retry: QcReport | None = None,
    used_retry: bool = False,
    retried: bool = False,
) -> dict[str, object]:
    """Build a JSON-safe per-cue QC record (first check, optional seed-shift retry, final verdict)."""
    if first.ok:
        status = QC_STATUS_OK
        final = first
    elif retry is not None and used_retry and retry.ok:
        status = QC_STATUS_RECOVERED
        final = retry
    else:
        status = QC_STATUS_FLAGGED
        final = retry if (retry is not None and used_retry) else first

    def _round(value: float | None, ndigits: int) -> float | None:
        if value is None or not math.isfinite(value):
            return None
        return round(float(value), ndigits)

    return {
        "status": status,
        "reason": first.reason,
        "finalReason": None if final.ok else final.reason,
        "retried": bool(retried or retry is not None),
        "deess": bool(final.needs_deess),
        "maxInternalSilenceMs": int(final.max_internal_silence_ms),
        "highBandRatio": _round(final.high_band_ratio, 3),
        "medianF0Hz": _round(final.median_f0_hz, 1),
        "speakerSimilarity": _round(final.speaker_similarity, 3),
    }


CLIMAX_RELAXED_REASONS = ("shrill", "pitch_mismatch")


def relax_for_climax(record: dict[str, object]) -> dict[str, object]:
    """QC verdict for a climax (shouted) line.

    Shouting raises pitch and high-band energy, so `shrill` and `pitch_mismatch` are
    expected there: such a cue is reported as `recovered` instead of `flagged`. Silence,
    empty audio and voice drift stay real problems.
    """
    out = dict(record)
    out["climax"] = True
    if out.get("status") == QC_STATUS_FLAGGED and out.get("finalReason") in CLIMAX_RELAXED_REASONS:
        out["status"] = QC_STATUS_RECOVERED
        out["climaxRelaxed"] = out.get("finalReason")
        out["finalReason"] = None
    return out


def resolve_max_natural_atempo(
    market_code: str | None = None,
    target_language: str | None = None,
) -> float:
    """Return the language-appropriate natural speaking speedup ceiling."""
    lang = voice_catalog.resolve_catalog_language(market_code or "", target_language or "")
    if lang and lang in LANGUAGE_MAX_ATEMPO:
        return LANGUAGE_MAX_ATEMPO[lang]
    return DEFAULT_MAX_NATURAL_ATEMPO


def _pcm_to_float32(pcm_bytes: bytes) -> np.ndarray:
    usable = (len(pcm_bytes) // 2) * 2
    if usable <= 0:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0


def _float32_to_pcm(samples: np.ndarray) -> bytes:
    if samples.size == 0:
        return b""
    clipped = np.clip(samples * 32768.0, -32768.0, 32767.0).astype("<i2")
    return clipped.tobytes()


def check_internal_silence(
    pcm_bytes: bytes,
    *,
    frame_ms: int = 20,
) -> tuple[int, float]:
    """Return (longest_internal_silence_ms, active_rms_dbfs) for 24 kHz mono PCM."""
    usable = (len(pcm_bytes) // 2) * 2
    if usable < BYTES_PER_MS * frame_ms:
        return 0, -96.0
    samples = np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32)
    frame_samples = SAMPLE_RATE * frame_ms // 1000
    n_frames = samples.size // frame_samples
    if n_frames <= 0:
        return 0, -96.0
    frames = samples[: n_frames * frame_samples].reshape(n_frames, frame_samples)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    active = np.flatnonzero(rms >= ACTIVE_FRAME_RMS_FLOOR)
    if active.size == 0:
        return 0, -96.0

    active_rms = float(np.sqrt(np.mean(rms[active] ** 2)))
    rms_dbfs = 20.0 * math.log10(max(active_rms, 1.0) / 32768.0)

    first_idx = int(active[0])
    last_idx = int(active[-1])
    if last_idx - first_idx <= 1:
        return 0, round(rms_dbfs, 2)

    inner = rms[first_idx : last_idx + 1] < SILENT_FRAME_RMS_CEIL
    longest_run = 0
    current_run = 0
    for is_silent in inner:
        if is_silent:
            current_run += 1
            if current_run > longest_run:
                longest_run = current_run
        else:
            current_run = 0

    return longest_run * frame_ms, round(rms_dbfs, 2)


def measure_high_band_ratio(pcm_bytes: bytes) -> float:
    """Measure energy ratio of high band (4.5-10.5 kHz) vs speech core band (150-4000 Hz)."""
    samples = _pcm_to_float32(pcm_bytes)
    if samples.size < SAMPLE_RATE // 10:  # < 100ms
        return 0.0
    # Analyze up to 4s centered window to keep FFT fast and O(1) for long clips
    max_samples = SAMPLE_RATE * 4
    if samples.size > max_samples:
        offset = (samples.size - max_samples) // 2
        samples = samples[offset : offset + max_samples]
    window = np.hanning(samples.size).astype(np.float32)
    spec = np.abs(np.fft.rfft(samples * window)) ** 2
    freqs = np.fft.rfftfreq(samples.size, d=1.0 / SAMPLE_RATE)

    core_mask = (freqs >= 150.0) & (freqs <= 4000.0)
    high_mask = (freqs >= 4500.0) & (freqs <= 10500.0)
    core_energy = float(np.sum(spec[core_mask]))
    if core_energy <= 1e-12:
        return 0.0
    high_energy = float(np.sum(spec[high_mask]))
    return round(high_energy / core_energy, 4)


def measure_median_f0_hz(pcm_bytes: bytes) -> float | None:
    """Estimate voiced median fundamental frequency (Hz) via Praat Parselmouth."""
    if len(pcm_bytes) < BYTES_PER_MS * MIN_F0_CHECK_MS:
        return None
    try:
        import parselmouth
    except ImportError:
        return None

    samples = _pcm_to_float32(pcm_bytes).astype(np.float64)
    if samples.size == 0:
        return None
    try:
        sound = parselmouth.Sound(samples, sampling_frequency=float(SAMPLE_RATE))
        pitch = sound.to_pitch(pitch_floor=70.0, pitch_ceiling=450.0)
        values = pitch.selected_array["frequency"]
        voiced = values[values > 0.0]
        if voiced.size < 8:
            return None
        return round(float(np.median(voiced)), 1)
    except Exception:
        return None


def _get_campplus_extractor():
    """Lazy-load 3D-Speaker CAM++ extractor only if local weights already exist on disk."""
    global _extractor_loaded, _extractor_instance
    if _extractor_loaded:
        return _extractor_instance
    with _extractor_lock:
        if _extractor_loaded:
            return _extractor_instance
        _extractor_loaded = True
        model_path = Path(settings.MEDIA_DATA_DIR) / ".models" / "3dspeaker" / _CAMPPLUS_MODEL
        if not model_path.is_file():
            return None
        try:
            import sherpa_onnx

            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(model_path),
                num_threads=2,
            )
            _extractor_instance = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        except Exception as exc:
            logger.debug("CAM++ voice-drift extractor unavailable: %s", exc)
            _extractor_instance = None
        return _extractor_instance


def _resample_linear_16k(samples: np.ndarray, src_rate: int) -> np.ndarray:
    if src_rate == 16000 or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    target_len = max(1, int(round(samples.size * 16000.0 / float(src_rate))))
    x_old = np.linspace(0.0, 1.0, samples.size, endpoint=False, dtype=np.float64)
    x_new = np.linspace(0.0, 1.0, target_len, endpoint=False, dtype=np.float64)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _compute_embedding_16k(extractor, samples_16k: np.ndarray) -> np.ndarray | None:
    if samples_16k.size < 4800:  # < 0.3s
        return None
    stream = extractor.create_stream()
    stream.accept_waveform(16000, samples_16k)
    stream.input_finished()
    if not extractor.is_ready(stream):
        return None
    vec = np.asarray(extractor.compute(stream), dtype=np.float32)
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-8:
        return None
    return vec / norm


def _load_reference_embedding(extractor, ref_audio_path: Path) -> np.ndarray | None:
    try:
        st = ref_audio_path.stat()
    except OSError:
        return None
    cache_key = (str(ref_audio_path.resolve()), int(st.st_mtime_ns))
    cached = _ref_embedding_cache.get(cache_key)
    if cached is not None:
        return cached

    samples: np.ndarray | None = None
    src_rate = 24000
    try:
        import soundfile as sf

        data, sr = sf.read(str(ref_audio_path), dtype="float32", always_2d=False)
        if data.ndim == 2:
            data = np.mean(data, axis=1)
        samples = np.asarray(data, dtype=np.float32)
        src_rate = int(sr)
    except Exception:
        try:
            with wave.open(str(ref_audio_path), "rb") as wf:
                src_rate = wf.getframerate()
                n_ch = wf.getnchannels()
                raw = wf.readframes(wf.getnframes())
                arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
                if n_ch > 1:
                    arr = arr.reshape(-1, n_ch).mean(axis=1)
                samples = arr
        except Exception:
            return None

    if samples is None or samples.size == 0:
        return None
    vec = _compute_embedding_16k(extractor, _resample_linear_16k(samples, src_rate))
    if vec is not None:
        if len(_ref_embedding_cache) >= 32:
            _ref_embedding_cache.clear()
        _ref_embedding_cache[cache_key] = vec
    return vec


def measure_speaker_similarity(
    pcm_bytes: bytes,
    ref_audio_path: Path | None,
) -> float | None:
    """Compute CAM++ cosine similarity between synthesized PCM and reference voice WAV."""
    if ref_audio_path is None or len(pcm_bytes) < BYTES_PER_MS * MIN_DRIFT_CHECK_MS:
        return None
    extractor = _get_campplus_extractor()
    if extractor is None:
        return None
    ref_vec = _load_reference_embedding(extractor, ref_audio_path)
    if ref_vec is None:
        return None
    clip_16k = _resample_linear_16k(_pcm_to_float32(pcm_bytes), SAMPLE_RATE)
    clip_vec = _compute_embedding_16k(extractor, clip_16k)
    if clip_vec is None:
        return None
    return round(float(np.dot(clip_vec, ref_vec)), 4)


def inspect_cue_pcm(
    pcm_bytes: bytes,
    *,
    expected_role: str | None = None,
    ref_audio_path: Path | None = None,
    check_pitch: bool = True,
    check_drift: bool = True,
) -> QcReport:
    """Run fast acoustic QC checks on a synthesized 24 kHz mono PCM clip."""
    if not pcm_bytes or len(pcm_bytes) < BYTES_PER_MS * 60:
        return QcReport(ok=False, reason="empty")

    max_silence_ms, rms_dbfs = check_internal_silence(pcm_bytes)
    if rms_dbfs <= -90.0:
        return QcReport(ok=False, reason="empty", rms_dbfs=rms_dbfs)

    high_ratio = measure_high_band_ratio(pcm_bytes)
    needs_deess = high_ratio >= MILD_SHRILL_RATIO

    if max_silence_ms > MAX_INTERNAL_SILENCE_MS:
        return QcReport(
            ok=False,
            reason="internal_silence",
            needs_deess=needs_deess,
            rms_dbfs=rms_dbfs,
            high_band_ratio=high_ratio,
            max_internal_silence_ms=max_silence_ms,
        )

    if high_ratio >= SEVERE_SHRILL_RATIO:
        return QcReport(
            ok=False,
            reason="shrill",
            needs_deess=True,
            rms_dbfs=rms_dbfs,
            high_band_ratio=high_ratio,
            max_internal_silence_ms=max_silence_ms,
        )

    median_f0: float | None = None
    if check_pitch and expected_role in ("male", "female"):
        median_f0 = measure_median_f0_hz(pcm_bytes)
        if median_f0 is not None:
            if expected_role == "male" and median_f0 > MALE_F0_MAX_HZ:
                return QcReport(
                    ok=False,
                    reason="pitch_mismatch",
                    needs_deess=needs_deess,
                    rms_dbfs=rms_dbfs,
                    high_band_ratio=high_ratio,
                    max_internal_silence_ms=max_silence_ms,
                    median_f0_hz=median_f0,
                )
            if expected_role == "female" and median_f0 < FEMALE_F0_MIN_HZ:
                return QcReport(
                    ok=False,
                    reason="pitch_mismatch",
                    needs_deess=needs_deess,
                    rms_dbfs=rms_dbfs,
                    high_band_ratio=high_ratio,
                    max_internal_silence_ms=max_silence_ms,
                    median_f0_hz=median_f0,
                )

    similarity: float | None = None
    if check_drift and ref_audio_path is not None:
        similarity = measure_speaker_similarity(pcm_bytes, ref_audio_path)
        if similarity is not None and similarity < VOICE_DRIFT_MIN_COSINE:
            return QcReport(
                ok=False,
                reason="voice_drift",
                needs_deess=needs_deess,
                rms_dbfs=rms_dbfs,
                high_band_ratio=high_ratio,
                max_internal_silence_ms=max_silence_ms,
                median_f0_hz=median_f0,
                speaker_similarity=similarity,
            )

    return QcReport(
        ok=True,
        reason=None,
        needs_deess=needs_deess,
        rms_dbfs=rms_dbfs,
        high_band_ratio=high_ratio,
        max_internal_silence_ms=max_silence_ms,
        median_f0_hz=median_f0,
        speaker_similarity=similarity,
    )


def apply_deess_pcm(
    pcm_bytes: bytes,
    *,
    cutoff_hz: float = 5200.0,
    attenuation_db: float = -3.5,
) -> bytes:
    """Apply a smooth zero-phase high-shelf attenuation above `cutoff_hz` in pure NumPy."""
    samples = _pcm_to_float32(pcm_bytes)
    if samples.size < 64:
        return pcm_bytes
    spec = np.fft.rfft(samples)
    freqs = np.fft.rfftfreq(samples.size, d=1.0 / SAMPLE_RATE)
    linear_gain = 10.0 ** (attenuation_db / 20.0)
    # Smooth cosine transition between 4000 Hz and cutoff_hz + 1500 Hz
    low_edge = max(2500.0, cutoff_hz - 1200.0)
    high_edge = cutoff_hz + 1500.0
    gain = np.ones_like(freqs, dtype=np.float32)
    trans = (freqs > low_edge) & (freqs < high_edge)
    if np.any(trans):
        t = (freqs[trans] - low_edge) / (high_edge - low_edge)
        blend = 0.5 * (1.0 - np.cos(np.pi * t))
        gain[trans] = 1.0 - blend * (1.0 - linear_gain)
    gain[freqs >= high_edge] = linear_gain
    filtered = np.fft.irfft(spec * gain, n=samples.size).astype(np.float32)
    return _float32_to_pcm(filtered)


def normalize_cue_pcm(
    pcm_bytes: bytes,
    *,
    target_dbfs: float = -18.0,
    max_boost_db: float = 6.0,
    max_cut_db: float = 6.0,
    peak_ceiling: float = 0.94,
) -> bytes:
    """Gently level active speech RMS toward `target_dbfs` with soft tanh peak safety."""
    if not pcm_bytes or len(pcm_bytes) < BYTES_PER_MS * 40:
        return pcm_bytes
    _silence_ms, rms_dbfs = check_internal_silence(pcm_bytes)
    if rms_dbfs <= -90.0:
        return pcm_bytes
    gain_db = max(-abs(max_cut_db), min(abs(max_boost_db), target_dbfs - rms_dbfs))
    if abs(gain_db) < 0.75:
        return pcm_bytes
    samples = _pcm_to_float32(pcm_bytes)
    scaled = samples * float(10.0 ** (gain_db / 20.0))
    peak = float(np.max(np.abs(scaled))) if scaled.size else 0.0
    if peak > peak_ceiling:
        # Soft-knee limiter above 0.85 so peaks stay clean without hard clipping
        knee = 0.85
        headroom = max(0.02, peak_ceiling - knee)
        over = np.abs(scaled) > knee
        if np.any(over):
            sign = np.sign(scaled[over])
            excess = (np.abs(scaled[over]) - knee) / headroom
            scaled[over] = sign * (knee + headroom * np.tanh(excess))
    return _float32_to_pcm(scaled)


def encode_pcm_to_flac_bytes(pcm_bytes: bytes) -> bytes | None:
    """Losslessly compress 24 kHz mono s16le PCM to FLAC in memory (~65% smaller)."""
    if not pcm_bytes:
        return None
    try:
        import soundfile as sf
    except ImportError:
        return None
    usable = (len(pcm_bytes) // 2) * 2
    if usable <= 0:
        return None
    samples = np.frombuffer(pcm_bytes[:usable], dtype="<i2")
    buf = io.BytesIO()
    try:
        sf.write(buf, samples, SAMPLE_RATE, format="FLAC", subtype="PCM_16")
        return buf.getvalue()
    except Exception:
        return None


def decode_flac_bytes_to_pcm(flac_bytes: bytes) -> bytes | None:
    """Decode lossless 24 kHz mono FLAC bytes back to s16le PCM in memory."""
    if not flac_bytes:
        return None
    try:
        import soundfile as sf
    except ImportError:
        return None
    try:
        samples, sr = sf.read(io.BytesIO(flac_bytes), dtype="int16", always_2d=False)
        if int(sr) != SAMPLE_RATE:
            return None
        arr = np.asarray(samples, dtype="<i2")
        if arr.ndim == 2:
            arr = arr[:, 0]
        return arr.tobytes()
    except Exception:
        return None
