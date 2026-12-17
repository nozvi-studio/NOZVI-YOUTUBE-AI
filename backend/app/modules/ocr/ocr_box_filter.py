"""OCR text normalisation, similarity, and RapidOCR detection-box filtering into lines."""

from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Any

from backend.app.modules.ocr import ocr_quality
from backend.app.modules.ocr.ocr_defaults import DEFAULT_MIN_CONFIDENCE


_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_STRIP_NOISE_RE = re.compile(r"^[\s|_~^`•·▪■□◆◇★☆]+|[\s|_~^`•·▪■□◆◇★☆]+$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_COMPARE_CLEAN_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


def normalize_ocr_text(text: str) -> str:
    """Clean raw OCR line text while preserving CJK/Latin words and normal punctuation."""
    cleaned = (text or "").replace("\r", " ").replace("\n", " ").strip()
    cleaned = _STRIP_NOISE_RE.sub("", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return ""
    # Drop pure punctuation/symbol noise with zero letters or digits
    if not _COMPARE_CLEAN_RE.sub("", cleaned):
        return ""
    return cleaned


def text_similarity(a: str, b: str) -> float:
    """Return normalized similarity ratio in [0.0, 1.0] ignoring spaces/punctuation."""
    na = _COMPARE_CLEAN_RE.sub("", (a or "").lower())
    nb = _COMPARE_CLEAN_RE.sub("", (b or "").lower())
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _join_line_segments(segments: list[str]) -> str:
    if not segments:
        return ""
    out = segments[0]
    for seg in segments[1:]:
        if not seg:
            continue
        if _CJK_CHAR_RE.search(out[-1]) and _CJK_CHAR_RE.search(seg[0]):
            out += seg
        else:
            out += " " + seg
    return out


def filter_ocr_boxes(
    raw_results: list[Any] | None,
    roi_width: int,
    roi_height: int,
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> str:
    """Filter RapidOCR detections (confidence, box size, corner sign/watermark) and join lines."""
    return filter_ocr_boxes_detailed(
        raw_results, roi_width, roi_height, min_confidence=min_confidence
    )[0]


def filter_ocr_boxes_detailed(
    raw_results: list[Any] | None,
    roi_width: int,
    roi_height: int,
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    boxguard: bool = False,
    edgetrim: bool = False,
) -> tuple[str, float | None]:
    """Like `filter_ocr_boxes`, also returning the char-weighted mean box confidence.

    `boxguard` and `edgetrim` enable the box geometry guard and edge trimming.
    """
    if not raw_results or roi_width <= 0 or roi_height <= 0:
        return "", None

    accepted: list[ocr_quality.OcrBox] = []
    min_box_h = max(8.0, float(roi_height) * 0.06)
    max_box_h = float(roi_height) * 0.62

    for item in raw_results:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        box, raw_text, raw_score = item[0], item[1], item[2]
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            score = 0.0
        if score < min_confidence:
            continue

        text = normalize_ocr_text(str(raw_text or ""))
        if not text:
            continue

        try:
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = min(ys), max(ys)
        except Exception:
            continue

        box_w = max(0.0, x_max - x_min)
        box_h = max(0.0, y_max - y_min)
        if box_h < min_box_h or box_h > max_box_h:
            continue

        center_x = (x_min + x_max) * 0.5
        rel_cx = center_x / float(roi_width)
        rel_w = box_w / float(roi_width)
        # Corner watermark/sign guard: small text pinned to far-left or far-right edges
        if rel_w < 0.24 and (rel_cx < 0.16 or rel_cx > 0.84):
            continue

        accepted.append(ocr_quality.OcrBox(x_min, y_min, x_max, y_max, text, score))

    if boxguard:
        accepted = ocr_quality.apply_boxguard(accepted, roi_width, roi_height)
    if not accepted:
        return "", None

    # Group horizontally aligned boxes into lines by vertical proximity
    accepted.sort(key=lambda b: (b.cy, b.x0))
    lines: list[list[ocr_quality.OcrBox]] = []
    for entry in accepted:
        if not lines:
            lines.append([entry])
            continue
        prev_line = lines[-1]
        prev_cy = sum(e.cy for e in prev_line) / len(prev_line)
        prev_h = max(e.h for e in prev_line)
        if abs(entry.cy - prev_cy) <= max(entry.h, prev_h) * 0.65:
            prev_line.append(entry)
        else:
            lines.append([entry])

    rendered_lines: list[str] = []
    kept: list[ocr_quality.OcrBox] = []
    for line_boxes in lines:
        line_boxes.sort(key=lambda b: b.x0)
        if edgetrim:
            line_boxes = ocr_quality.edgetrim_line(line_boxes)
        joined = _join_line_segments([b.text for b in line_boxes])
        if edgetrim:
            joined = ocr_quality.edgetrim_text(joined)
        if joined:
            rendered_lines.append(joined)
            kept.extend(line_boxes)

    text_out = "\n".join(rendered_lines).strip()
    if not text_out or not kept:
        return "", None
    weight = sum(max(1, len(b.text)) for b in kept)
    conf = sum(b.score * max(1, len(b.text)) for b in kept) / max(1, weight)
    return text_out, round(conf, 4)
