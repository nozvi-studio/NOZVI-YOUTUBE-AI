"""Hardsub OCR tuning and SRT confidence scoring (`srt_score`).

Pure helpers shared by the OCR extractor, the SRT stage and the API:
- Per-task OCR config (`ocrRoi` multi-band ROI in percent + tuning switches).
- `boxguard`: box-level geometry guard (cut-off text at band edges, off-size glyphs).
- `edgetrim`: drop isolated edge fragments inside a line and junk edge glyphs in text.
- `zh_bigram`: Chinese plausibility check (jieba word coverage when installed,
  otherwise character commonness from the GB2312/Big5 tables + in-episode bigram support).
- `srt_score`: 0-100 confidence per cue and per episode, persisted next to the SRT.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
from typing import Any, Iterable

SCORE_FILE_SUFFIX = ".score.json"
SCORE_FILE_VERSION = 1
LOW_SCORE_THRESHOLD = 60
MIN_OCR_EPISODE_SCORE = 50
MIN_OCR_CUES_PER_MIN = 5.0
MAX_BANDS = 3
MIN_BAND_PCT = 2.0

_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_ANY_WORD_RE = re.compile(r"\w", flags=re.UNICODE)
# Glyphs that OCR typically hallucinates from frame borders / UI separators.
_EDGE_JUNK = set("|丨｜_~^`·•=+*#")
_SENTENCE_PUNCT = set("，。！？、,.!?…；;：:~“”\"'（）()《》")


# --------------------------------------------------------------------------- config


@dataclass(frozen=True)
class Band:
    """OCR region in percent of the source frame (0-100)."""

    x: float
    y: float
    w: float
    h: float

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


@dataclass(frozen=True)
class OcrTuning:
    bands: tuple[Band, ...] = ()
    boxguard: bool = True
    edgetrim: bool = True
    zh_bigram: bool = True
    recheck: bool = True
    recheck_limit: int = 40
    fps: float | None = None
    min_confidence: float | None = None
    diff_threshold: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


DEFAULT_OCR_CONFIG: dict[str, Any] = {
    "bands": [],
    "boxguard": True,
    "edgetrim": True,
    "zhBigram": True,
    "recheck": True,
    "fps": None,
    "minConfidence": None,
    "diffThreshold": None,
}


def _round1(value: float) -> float:
    return round(float(value) + 0.0, 1)


def normalize_band(raw: Any) -> Band | None:
    if not isinstance(raw, dict):
        return None
    try:
        x = float(raw.get("x"))
        y = float(raw.get("y"))
        w = float(raw.get("w"))
        h = float(raw.get("h"))
    except (TypeError, ValueError):
        return None
    if any(math.isnan(v) or math.isinf(v) for v in (x, y, w, h)):
        return None
    x = min(100.0 - MIN_BAND_PCT, max(0.0, x))
    y = min(100.0 - MIN_BAND_PCT, max(0.0, y))
    w = min(100.0 - x, max(MIN_BAND_PCT, w))
    h = min(100.0 - y, max(MIN_BAND_PCT, h))
    return Band(_round1(x), _round1(y), _round1(w), _round1(h))


def _opt_float(raw: Any, lo: float, hi: float) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return round(min(hi, max(lo, value)), 3)


def normalize_ocr_config(raw: Any) -> dict[str, Any]:
    """Return the canonical stored form of a per-task OCR config (always all keys)."""
    src = raw if isinstance(raw, dict) else {}
    bands_raw = src.get("bands")
    if bands_raw is None and isinstance(src.get("ocrRoi"), (dict, list)):
        bands_raw = src["ocrRoi"]
    if isinstance(bands_raw, dict):
        bands_raw = [bands_raw]
    bands: list[dict[str, float]] = []
    for item in bands_raw or []:
        band = normalize_band(item)
        if band is not None and len(bands) < MAX_BANDS:
            bands.append(band.to_dict())
    bands.sort(key=lambda b: (b["y"], b["x"]))
    out = dict(DEFAULT_OCR_CONFIG)
    out["bands"] = bands
    for key in ("boxguard", "edgetrim", "zhBigram", "recheck"):
        if isinstance(src.get(key), bool):
            out[key] = src[key]
    out["fps"] = _opt_float(src.get("fps"), 0.5, 6.0)
    out["minConfidence"] = _opt_float(src.get("minConfidence"), 0.3, 0.95)
    out["diffThreshold"] = _opt_float(src.get("diffThreshold"), 0.5, 30.0)
    return out


DETECTED_BAND_KEY = "detectedBand"
# Padding auto-detection adds above and below the text so OCR never cuts glyphs.
DETECT_BAND_PAD_PCT = 5.0
# Part of that padding the mask gives back: it only needs to hide the text.
MASK_TRIM_PCT = 4.5


def with_detected_band(raw: Any, band: Band) -> dict[str, Any]:
    """Stored OCR config plus the auto-detected band (not a user choice, so tuning ignores it)."""
    return {**normalize_ocr_config(raw), DETECTED_BAND_KEY: band.to_dict()}


def mask_band(raw: Any) -> Band | None:
    """Band the render mask should cover: lowest user band, else the detected band.

    A detected band loses most of its detection padding, except on a side already cut
    by the frame edge (the padding there may be smaller than DETECT_BAND_PAD_PCT).
    """
    bands = normalize_ocr_config(raw)["bands"]
    if bands:
        return Band(**max(bands, key=lambda b: b["y"] + b["h"]))
    detected = normalize_band(raw.get(DETECTED_BAND_KEY)) if isinstance(raw, dict) else None
    if detected is None:
        return None
    top = detected.y + (MASK_TRIM_PCT if detected.y > 0.0 else 0.0)
    bottom = detected.y + detected.h - (MASK_TRIM_PCT if detected.y + detected.h < 100.0 else 0.0)
    if bottom - top < MIN_BAND_PCT:
        return detected
    return Band(detected.x, _round1(top), detected.w, _round1(bottom - top))


def is_default_ocr_config(cfg: dict[str, Any] | None) -> bool:
    return normalize_ocr_config(cfg) == DEFAULT_OCR_CONFIG


def tuning_from_config(cfg: Any) -> OcrTuning:
    norm = normalize_ocr_config(cfg)
    limit = int(os.getenv("HARDSUB_OCR_RECHECK_LIMIT", "40") or "40")
    return OcrTuning(
        bands=tuple(Band(**b) for b in norm["bands"]),
        boxguard=bool(norm["boxguard"]),
        edgetrim=bool(norm["edgetrim"]),
        zh_bigram=bool(norm["zhBigram"]),
        recheck=bool(norm["recheck"]),
        recheck_limit=max(0, min(500, limit)),
        fps=norm["fps"],
        min_confidence=norm["minConfidence"],
        diff_threshold=norm["diffThreshold"],
    )


def default_bands(roi_bottom_pct: float, roi_margin_bottom_pct: float) -> tuple[Band, ...]:
    """Legacy single bottom band (fractions -> percent)."""
    h = max(8.0, min(50.0, float(roi_bottom_pct) * 100.0))
    margin = max(0.0, min(15.0, float(roi_margin_bottom_pct) * 100.0))
    y = max(0.0, 100.0 - h - margin)
    return (Band(0.0, _round1(y), 100.0, _round1(h)),)


def band_pixels(band: Band, width: int, height: int) -> tuple[int, int, int, int]:
    """Even-aligned pixel rect (x, y, w, h) inside a width x height frame."""
    x = int(round(width * band.x / 100.0))
    y = int(round(height * band.y / 100.0))
    w = int(round(width * band.w / 100.0))
    h = int(round(height * band.h / 100.0))
    x -= x % 2
    y -= y % 2
    w = max(16, w - (w % 2))
    h = max(16, h - (h % 2))
    w = min(w, width - x - ((width - x) % 2))
    h = min(h, height - y - ((height - y) % 2))
    return x, y, max(2, w), max(2, h)


# --------------------------------------------------------------------------- boxes


@dataclass
class OcrBox:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    score: float

    @property
    def h(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def w(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) * 0.5


def apply_boxguard(boxes: list[OcrBox], roi_w: int, roi_h: int) -> list[OcrBox]:
    """Drop boxes that are cut by the band edge or whose glyph size is off the dominant line size.

    - A box touching the top/bottom band edge is usually scene text sliced by the crop
      (subtitle lines are fully inside a correctly placed band); it is kept only when
      it is high-confidence and wide, i.e. the band is simply tight.
    - Height outliers (< 0.55x or > 1.8x the confidence-weighted median line height)
      are signage, watermarks or speaker-name tags, not the subtitle line.
    """
    if not boxes or roi_w <= 0 or roi_h <= 0:
        return list(boxes)
    edge_px = max(1.0, roi_h * 0.015)
    kept: list[OcrBox] = []
    for box in boxes:
        touches = box.y0 <= edge_px or box.y1 >= (roi_h - edge_px)
        if touches and not (box.score >= 0.9 and box.w >= roi_w * 0.25):
            continue
        kept.append(box)
    if len(kept) < 2:
        return kept
    weighted = sorted(kept, key=lambda b: b.h)
    total = sum(b.score * max(1, len(b.text)) for b in weighted)
    acc = 0.0
    median_h = weighted[-1].h
    for box in weighted:
        acc += box.score * max(1, len(box.text))
        if acc >= total / 2.0:
            median_h = box.h
            break
    if median_h <= 0:
        return kept
    return [b for b in kept if 0.55 * median_h <= b.h <= 1.8 * median_h]


def edgetrim_line(line: list[OcrBox]) -> list[OcrBox]:
    """Remove junk-only and short isolated fragments at the left/right end of a line."""
    if len(line) < 2:
        return line
    out = sorted(line, key=lambda b: b.x0)
    # Boxes at the ends made only of separator glyphs (`丨`, `|`) are frame borders.
    while len(out) >= 2 and all(ch in _EDGE_JUNK for ch in out[0].text.strip()):
        out = out[1:]
    while len(out) >= 2 and all(ch in _EDGE_JUNK for ch in out[-1].text.strip()):
        out = out[:-1]
    line_h = max(b.h for b in out) or 1.0
    changed = True
    while changed and len(out) >= 2:
        changed = False
        first, second = out[0], out[1]
        if len(first.text) <= 2 and (second.x0 - first.x1) > 2.0 * line_h:
            out = out[1:]
            changed = True
            continue
        last, prev = out[-1], out[-2]
        if len(last.text) <= 2 and (last.x0 - prev.x1) > 2.0 * line_h:
            out = out[:-1]
            changed = True
    return out


def edgetrim_text(text: str) -> str:
    """Trim junk glyphs glued to the edges of CJK-dominant text (e.g. `丨你好|`).

    Only separator-like glyphs are removed, plus a Latin `l`/`I` glued directly to a
    hanzi (the classic misread of a frame border as `丨`). Digits, quotes and sentence
    punctuation are kept.
    """
    if not text or not is_cjk_dominant(text):
        return text
    chars = list(text.strip())
    while len(chars) > 1 and (chars[0] in _EDGE_JUNK or chars[0].isspace()
                              or (chars[0] in "lI" and _CJK_RE.match(chars[1]) is not None)):
        chars.pop(0)
    while len(chars) > 1 and (chars[-1] in _EDGE_JUNK or chars[-1].isspace()
                              or (chars[-1] in "lI" and _CJK_RE.match(chars[-2]) is not None)):
        chars.pop()
    return "".join(chars).strip()


# --------------------------------------------------------------------------- language


def is_cjk_dominant(text: str) -> bool:
    letters = _ANY_WORD_RE.findall(text or "")
    if not letters:
        return False
    cjk = _CJK_RE.findall(text or "")
    return len(cjk) >= max(1, int(len(letters) * 0.5))


def _char_commonness(ch: str) -> float:
    """1.0 = everyday character, 0.0 = almost certainly an OCR misread."""
    try:
        raw = ch.encode("gb2312")
        lead = raw[0]
        if 0xB0 <= lead <= 0xD7:
            return 1.0  # GB2312 level 1 (3755 most common hanzi)
        if 0xD8 <= lead <= 0xF7:
            return 0.55  # level 2
        return 0.8
    except UnicodeEncodeError:
        pass
    try:
        raw = ch.encode("big5")
        if 0xA4 <= raw[0] <= 0xC6:
            return 0.95  # Big5 frequently used characters (traditional subtitles)
        return 0.5
    except UnicodeEncodeError:
        return 0.15


_JIEBA_STATE: dict[str, Any] = {}


def jieba_available() -> bool:
    return importlib.util.find_spec("jieba") is not None


def _jieba():
    if "mod" not in _JIEBA_STATE:
        mod = None
        if jieba_available():
            try:
                import jieba  # type: ignore

                jieba.setLogLevel(60)
                jieba.initialize()
                mod = jieba
            except Exception:  # pragma: no cover - optional dependency
                mod = None
        _JIEBA_STATE["mod"] = mod
    return _JIEBA_STATE["mod"]


def zh_language_score(text: str, *, bigram_support: Counter | None = None) -> float | None:
    """Plausibility of a Chinese subtitle line in [0, 1]; None for non-CJK text.

    Combines character commonness, jieba dictionary word coverage (when installed) and
    how many of the line's bigrams also appear elsewhere in the same episode.
    """
    if not is_cjk_dominant(text):
        return None
    hanzi = _CJK_RE.findall(text)
    if not hanzi:
        return None
    common = sum(_char_commonness(ch) for ch in hanzi) / len(hanzi)
    parts = [(common, 0.55)]
    jb = _jieba()
    if jb is not None and len(hanzi) >= 2:
        joined = "".join(hanzi)
        words = jb.lcut(joined, HMM=False)
        freq = jb.dt.FREQ
        covered = sum(len(w) for w in words if len(w) >= 2 and freq.get(w, 0) > 0)
        single_known = sum(1 for w in words if len(w) == 1 and freq.get(w, 0) > 0)
        coverage = (covered + 0.6 * single_known) / len(joined)
        parts.append((min(1.0, coverage), 0.3))
    if bigram_support is not None and len(hanzi) >= 3:
        grams = ["".join(hanzi[i : i + 2]) for i in range(len(hanzi) - 1)]
        supported = sum(1 for g in grams if bigram_support.get(g, 0) >= 2)
        parts.append((supported / len(grams), 0.15))
    total_w = sum(w for _, w in parts)
    return round(sum(v * w for v, w in parts) / total_w, 4)


def bigram_counter(texts: Iterable[str]) -> Counter:
    counter: Counter = Counter()
    for text in texts:
        hanzi = _CJK_RE.findall(text or "")
        counter.update({"".join(hanzi[i : i + 2]) for i in range(len(hanzi) - 1)})
    return counter


def pick_variant(variants: list[str], *, zh_check: bool, bigram_support: Counter | None = None) -> str:
    """Consensus text: frequency first, language plausibility breaks near-ties."""
    counts = Counter(v for v in variants if v)
    if not counts:
        return ""
    if not zh_check or len(counts) == 1:
        return max(counts.items(), key=lambda kv: (kv[1], len(kv[0])))[0]
    best_count = max(counts.values())

    def _key(kv: tuple[str, int]) -> tuple[float, int]:
        text, n = kv
        lang = zh_language_score(text, bigram_support=bigram_support)
        # Frequency dominates; a variant seen at least half as often can win on plausibility.
        weight = n / best_count
        return (weight + (0.6 * lang if (lang is not None and weight >= 0.5) else 0.0), len(text))

    return max(counts.items(), key=_key)[0]


# --------------------------------------------------------------------------- scoring


@dataclass
class CueStats:
    """Evidence collected for one OCR cue while merging observations."""

    confidences: list[float] = field(default_factory=list)
    variants: list[str] = field(default_factory=list)
    rechecked: bool = False


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def score_cue(
    text: str,
    *,
    duration_ms: int,
    ocr_confidence: float | None = None,
    consensus: float | None = None,
    asr_probability: float | None = None,
    no_speech_prob: float | None = None,
    language_score: float | None = None,
) -> tuple[int, list[str]]:
    """Return (score 0-100, flags) for one subtitle cue."""
    flags: list[str] = []
    parts: list[tuple[float, float]] = []
    if ocr_confidence is not None:
        parts.append((_clamp01((ocr_confidence - 0.5) / 0.45), 0.4))
        if ocr_confidence < 0.75:
            flags.append("low_ocr_confidence")
    if consensus is not None:
        parts.append((_clamp01(consensus), 0.2))
        if consensus < 0.5:
            flags.append("unstable_text")
    if asr_probability is not None:
        parts.append((_clamp01((asr_probability - 0.3) / 0.6), 0.5))
        if asr_probability < 0.5:
            flags.append("low_asr_confidence")
    if no_speech_prob is not None and no_speech_prob > 0.6:
        parts.append((1.0 - _clamp01(no_speech_prob), 0.2))
        flags.append("maybe_no_speech")
    if language_score is not None:
        parts.append((_clamp01((language_score - 0.35) / 0.55), 0.3))
        if language_score < 0.6:
            flags.append("unusual_characters")
    chars = len(_ANY_WORD_RE.findall(text or ""))
    seconds = max(0.05, duration_ms / 1000.0)
    cps = chars / seconds
    rate_limit = 9.0 if is_cjk_dominant(text) else 25.0
    if chars == 0:
        flags.append("empty")
        parts.append((0.0, 0.3))
    elif cps > rate_limit * 1.6 or (chars <= 1 and duration_ms < 600):
        flags.append("timing_suspect")
        parts.append((0.3, 0.15))
    else:
        parts.append((1.0, 0.1))
    if not parts:
        return 50, flags
    total = sum(w for _, w in parts)
    value = sum(v * w for v, w in parts) / total
    return int(round(100 * value)), flags


def summarize(scores: list[dict[str, Any]]) -> dict[str, Any]:
    """Episode-level `srt_score`: duration-weighted mean of cue scores."""
    valid = [s for s in scores if isinstance(s.get("score"), (int, float))]
    if not valid:
        return {"score": None, "cueCount": len(scores), "lowCount": 0, "threshold": LOW_SCORE_THRESHOLD}
    weights = [max(200, int(s.get("end", 0)) - int(s.get("start", 0))) for s in valid]
    mean = sum(s["score"] * w for s, w in zip(valid, weights)) / max(1, sum(weights))
    low = sum(1 for s in valid if s["score"] < LOW_SCORE_THRESHOLD)
    return {
        "score": int(round(mean)),
        "cueCount": len(scores),
        "lowCount": low,
        "threshold": LOW_SCORE_THRESHOLD,
    }


def ocr_rejection_reason(
    records: list[dict[str, Any]], *, duration_sec: float, user_selected_region: bool = False
) -> str | None:
    """Return why an OCR result must not become the SRT, or None when it is usable.

    Density is the main signal: reading the wrong region yields a few scenery fragments
    per minute that still score ~80, while dialogue gives 20-40 cues per minute. A region
    the user picked may be sparse on purpose, so only the score applies there.
    """
    if not records:
        return "no_cues"
    score = summarize(records)["score"]
    if score is not None and score < MIN_OCR_EPISODE_SCORE:
        return f"low_score:{score}"
    if not user_selected_region and duration_sec >= 60.0:
        per_min = len(records) * 60.0 / duration_sec
        if per_min < MIN_OCR_CUES_PER_MIN:
            return f"too_sparse:{per_min:.1f}_per_min"
    return None


def asr_cue_evidence(
    cue_start_ms: int,
    cue_end_ms: int,
    segments: list[tuple[int, int, float | None, float | None]],
) -> tuple[float | None, float | None]:
    """Overlap-weighted (probability, no_speech_prob) of Whisper segments under a cue."""
    total = 0
    prob_acc = 0.0
    ns_acc = 0.0
    ns_w = 0
    for start, end, avg_logprob, no_speech in segments:
        overlap = min(cue_end_ms, end) - max(cue_start_ms, start)
        if overlap <= 0:
            continue
        if avg_logprob is not None:
            prob_acc += math.exp(max(-5.0, min(0.0, float(avg_logprob)))) * overlap
            total += overlap
        if no_speech is not None:
            ns_acc += float(no_speech) * overlap
            ns_w += overlap
    prob = (prob_acc / total) if total else None
    ns = (ns_acc / ns_w) if ns_w else None
    return prob, ns


# --------------------------------------------------------------------------- persistence


def score_path(srt_path: Path) -> Path:
    name = srt_path.name
    stem = name[: -len(".srt")] if name.lower().endswith(".srt") else srt_path.stem
    return srt_path.with_name(stem + SCORE_FILE_SUFFIX)


def text_digest(text: str) -> str:
    return hashlib.sha1((text or "").strip().encode("utf-8")).hexdigest()[:12]


def write_scores(srt_path: Path, *, engine: str, cue_scores: list[dict[str, Any]]) -> dict[str, Any]:
    summary = summarize(cue_scores)
    payload = {
        "version": SCORE_FILE_VERSION,
        "engine": engine,
        "summary": summary,
        "cues": cue_scores,
    }
    path = score_path(srt_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return {**summary, "engine": engine}


def read_scores(srt_path: Path) -> dict[str, Any] | None:
    path = score_path(srt_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("cues"), list) else None


def attach_scores_to_cues(
    stored: dict[str, Any] | None,
    cues: list[tuple[int, int, int, str]],
) -> list[dict[str, Any]]:
    """Match stored cue scores to the current SRT cues `(index, start_ms, end_ms, text)`.

    Timestamps are the key; a cue whose text changed since scoring keeps its score with
    `edited: true` (the original reading was what scored low). Unknown cues get `None`.
    """
    by_time: dict[tuple[int, int], dict[str, Any]] = {}
    for item in (stored or {}).get("cues", []):
        try:
            by_time[(int(item["start"]), int(item["end"]))] = item
        except (KeyError, TypeError, ValueError):
            continue
    out: list[dict[str, Any]] = []
    for index, start, end, text in cues:
        hit = by_time.get((start, end))
        if hit is None:
            out.append({"index": index, "start": start, "end": end, "text": text,
                        "score": None, "flags": [], "edited": False})
            continue
        edited = hit.get("digest") not in (None, text_digest(text))
        out.append({
            "index": index,
            "start": start,
            "end": end,
            "text": text,
            "score": hit.get("score"),
            "flags": list(hit.get("flags") or []),
            "edited": bool(edited),
        })
    return out


# --------------------------------------------------------------------------- SRT stage


def asr_segments_from_chunks(chunks: Iterable[Any]) -> list[tuple[int, int, float | None, float | None]]:
    """Flatten Whisper chunk transcripts into absolute `(start, end, avg_logprob, no_speech)`."""
    out: list[tuple[int, int, float | None, float | None]] = []
    for chunk in chunks or ():
        base = int(getattr(chunk, "start_ms", 0) or 0)
        payload = getattr(chunk, "transcript_json", None) or {}
        for seg in payload.get("segments", []) if isinstance(payload, dict) else []:
            try:
                start = base + int(round(float(seg["start"]) * 1000))
                end = base + int(round(float(seg["end"]) * 1000))
            except (KeyError, TypeError, ValueError):
                continue
            lp = seg.get("avg_logprob")
            ns = seg.get("no_speech_prob")
            out.append((
                start,
                end,
                float(lp) if isinstance(lp, (int, float)) else None,
                float(ns) if isinstance(ns, (int, float)) else None,
            ))
    out.sort()
    return out


def score_srt_text(
    srt_text: str,
    *,
    ocr_records: list[dict[str, Any]] | None,
    asr_segments: list[tuple[int, int, float | None, float | None]] | None,
) -> list[dict[str, Any]]:
    """Score every cue of the final SRT.

    OCR cues reuse their extraction evidence (matched by timestamps; text modified after
    OCR extraction is flagged `edited`); other cues are scored from overlapping Whisper
    segments plus the Chinese plausibility check.
    """
    from backend.app.shared.srt_utils import _ts_to_ms, parse_srt_cues

    cues = parse_srt_cues(srt_text or "")
    by_time = {(int(r["start"]), int(r["end"])): r for r in (ocr_records or [])}
    bigrams = bigram_counter(c.text for c in cues)
    out: list[dict[str, Any]] = []
    for cue in cues:
        start, end = _ts_to_ms(cue.start), _ts_to_ms(cue.end)
        digest = text_digest(cue.text)
        hit = by_time.get((start, end))
        if hit is not None:
            flags = list(hit.get("flags") or [])
            if hit.get("digest") and hit["digest"] != digest:
                flags.append("edited")
            out.append({**hit, "index": cue.index, "flags": flags, "digest": digest})
            continue
        prob, no_speech = asr_cue_evidence(start, end, asr_segments or [])
        lang = zh_language_score(cue.text, bigram_support=bigrams)
        score, flags = score_cue(
            cue.text,
            duration_ms=end - start,
            asr_probability=prob,
            no_speech_prob=no_speech,
            language_score=lang,
        )
        out.append({
            "index": cue.index,
            "start": start,
            "end": end,
            "score": score,
            "flags": flags,
            "source": "asr" if prob is not None else "text",
            "digest": digest,
        })
    return out
