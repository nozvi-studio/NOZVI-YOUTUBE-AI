"""Climax (`climax_voice`) detection and TTS variant settings.

A climax line is a shouted / highly emotional line in the source audio. Detection runs
during speaker analysis (per subtitle cue, relative to the same video):
- loudness: cue RMS z-score against the video's median / MAD,
- pitch: cue median F0 vs. the median of the same voice role (semitones),
- text: exclamation marks (`!`, `！`), `?!`.

Each row gets `climaxScore` in [0, 1]. Whether a line is synthesized with the climax
variant is decided at TTS time from the market's `ttsClimaxConfig` (`enabled`,
`threshold`) unless the user set the line manually (`climaxManual`).

Per provider the climax variant is:
- OmniVoice: the market's climax reference sample for that role (falls back to the
  normal sample) + a small loudness lift,
- Gemini TTS: a natural-language style instruction.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any
import wave

import numpy as np

CLIMAX_SUFFIX = "_climax"

DEFAULT_CLIMAX_CONFIG: dict[str, Any] = {
    "enabled": False,
    "threshold": 0.6,
    "gainDb": 2.0,
    "geminiStyle": "Say it with intense, heightened emotion, as a dramatic climax:",
    "refAudio": {"male": "", "female": ""},
    "refText": {"male": "", "female": ""},
}

_EXCLAIM = ("!", "！")


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num) or isinstance(value, bool):
        return default
    return max(lo, min(hi, num))


def normalize_climax_config(raw: Any) -> dict[str, Any]:
    """Canonical market `tts_climax_config` (all keys present)."""
    src = raw if isinstance(raw, dict) else {}
    base = DEFAULT_CLIMAX_CONFIG
    out: dict[str, Any] = {
        "enabled": bool(src.get("enabled")) if isinstance(src.get("enabled"), bool) else base["enabled"],
        "threshold": round(_clamp(src.get("threshold"), 0.3, 0.95, base["threshold"]), 2),
        "gainDb": round(_clamp(src.get("gainDb"), 0.0, 6.0, base["gainDb"]), 1),
        "geminiStyle": (str(src.get("geminiStyle") or "").strip()[:300] or base["geminiStyle"]),
        "refAudio": {"male": "", "female": ""},
        "refText": {"male": "", "female": ""},
    }
    for key in ("refAudio", "refText"):
        value = src.get(key) if isinstance(src.get(key), dict) else {}
        for role in ("male", "female"):
            out[key][role] = str(value.get(role) or "").strip()[:2000]
    return out


def base_role(role: str) -> str:
    return role[: -len(CLIMAX_SUFFIX)] if role.endswith(CLIMAX_SUFFIX) else role


def is_climax_line(line: dict, config: dict[str, Any] | None) -> bool:
    """Effective climax flag for one narration line under a (draft) climax config."""
    if line.get("climaxManual"):
        return bool(line.get("climax"))
    cfg = config or {}
    if not cfg.get("enabled"):
        return False
    try:
        score = float(line.get("climaxScore") or 0.0)
    except (TypeError, ValueError):
        return False
    return score >= float(cfg.get("threshold", DEFAULT_CLIMAX_CONFIG["threshold"]))


def role_for_line(role: str, line: dict, config: dict[str, Any] | None) -> str:
    return f"{role}{CLIMAX_SUFFIX}" if is_climax_line(line, config) else role


def apply_gain_pcm(pcm_bytes: bytes, gain_db: float, *, ceiling: float = 0.94) -> bytes:
    """Lift a 16-bit mono PCM clip by `gain_db` with a soft limiter (no hard clipping)."""
    if not pcm_bytes or abs(gain_db) < 0.05:
        return pcm_bytes
    usable = (len(pcm_bytes) // 2) * 2
    samples = np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0
    scaled = samples * float(10.0 ** (gain_db / 20.0))
    knee = 0.85
    over = np.abs(scaled) > knee
    if np.any(over):
        headroom = max(0.02, ceiling - knee)
        sign = np.sign(scaled[over])
        excess = (np.abs(scaled[over]) - knee) / headroom
        scaled[over] = sign * (knee + headroom * np.tanh(excess))
    out = np.clip(scaled * 32767.0, -32768, 32767).astype("<i2").tobytes()
    return out + pcm_bytes[usable:]


# --------------------------------------------------------------------------- detection


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def text_climax_signal(text: str) -> float:
    clean = (text or "").strip()
    if not clean:
        return 0.0
    bangs = sum(clean.count(ch) for ch in _EXCLAIM)
    if "?!" in clean or "！？" in clean or "？！" in clean or bangs >= 2:
        return 1.0
    if bangs == 1:
        return 0.7
    return 0.0


def _rms_db(samples: np.ndarray) -> float:
    if samples.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float64)))))
    return 20.0 * math.log10(max(rms, 1e-6))


def _median_f0(samples: np.ndarray, rate: int) -> float | None:
    if samples.size < rate * 0.25:
        return None
    try:
        import parselmouth
    except ImportError:  # pragma: no cover - parselmouth is a core dependency
        return None
    pitch = parselmouth.Sound(samples.astype(np.float64), sampling_frequency=rate).to_pitch_ac(
        time_step=0.02, pitch_floor=65, pitch_ceiling=600
    )
    freqs = pitch.selected_array["frequency"]
    voiced = freqs[freqs > 0]
    if voiced.size < 8:
        return None
    return float(np.median(voiced))


def measure_rows(wav_path: Path, rows: list[dict]) -> list[tuple[float, float | None]]:
    """Per row: (rms dBFS, median F0 Hz | None) from a 16 kHz mono 16-bit WAV."""
    out: list[tuple[float, float | None]] = []
    with wave.open(str(wav_path), "rb") as audio:
        rate = audio.getframerate()
        total = audio.getnframes()
        for row in rows:
            start = max(0, int(row["start"]) * rate // 1000)
            end = min(total, int(row["end"]) * rate // 1000)
            if end - start < rate // 10:
                out.append((-96.0, None))
                continue
            audio.setpos(start)
            raw = audio.readframes(min(end - start, rate * 8))
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            out.append((_rms_db(samples), _median_f0(samples, rate)))
    return out


def score_rows(
    rows: list[dict],
    features: list[tuple[float, float | None]] | None,
) -> list[float]:
    """Climax score in [0, 1] per row (relative to the same video)."""
    text_sig = [text_climax_signal(r.get("original") or r.get("text") or "") for r in rows]
    if not features or len(features) != len(rows):
        # Text only: exclamations alone never cross the default threshold on their own.
        return [round(0.45 * t, 3) for t in text_sig]
    levels = np.array([f[0] for f in features], dtype=np.float64)
    valid = levels > -80.0
    if valid.sum() >= 3:
        med = float(np.median(levels[valid]))
        mad = float(np.median(np.abs(levels[valid] - med))) * 1.4826 + 0.5
    else:
        med, mad = -20.0, 6.0
    # Pitch baseline per voice role (male/female/unknown share separate medians).
    by_role: dict[int, list[float]] = {}
    for row, (_lvl, f0) in zip(rows, features):
        if f0:
            by_role.setdefault(int(row.get("speaker") or 0), []).append(f0)
    role_median = {k: float(np.median(v)) for k, v in by_role.items() if len(v) >= 3}
    scores: list[float] = []
    for row, (lvl, f0), t in zip(rows, features, text_sig):
        if lvl <= -80.0:
            scores.append(round(0.45 * t, 3))
            continue
        loud = _sigmoid(((lvl - med) / mad - 1.0) * 1.6)
        pitch = 0.0
        baseline = role_median.get(int(row.get("speaker") or 0))
        if f0 and baseline:
            semitones = 12.0 * math.log2(f0 / baseline)
            pitch = _sigmoid((semitones - 2.5) / 1.2)
        duration = int(row["end"]) - int(row["start"])
        score = 0.45 * loud + 0.35 * pitch + 0.2 * t
        if duration < 400:
            score *= 0.6
        scores.append(round(min(1.0, score), 3))
    return scores


def annotate_rows(rows: list[dict], wav_path: Path | None) -> list[dict]:
    """Add `climaxScore` to every row (audio-based when the WAV is available)."""
    features = None
    if wav_path is not None and Path(wav_path).is_file() and rows:
        try:
            features = measure_rows(Path(wav_path), rows)
        except (OSError, wave.Error, ValueError):
            features = None
    scores = score_rows(rows, features)
    return [{**row, "climaxScore": score} for row, score in zip(rows, scores)]
