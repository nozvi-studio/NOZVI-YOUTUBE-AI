"""Locate the burned-in subtitle band by sampling frames across the whole video.

The fixed bottom band misses subtitles placed higher up (common in vertical dramas). A
band that is wrong does not return nothing: it returns a few fragments of scenery text.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from backend.app.modules.ocr import ocr_quality
from backend.app.modules.ocr.ocr_box_filter import normalize_ocr_text, text_similarity
from backend.app.modules.ocr.ocr_engine import HardsubOcrCancelled
from backend.app.modules.ocr.ocr_frames import grab_frame_bgr, ocr_frame_bands

logger = logging.getLogger(__name__)

# Shorter clips give too few independent samples; they keep the default band.
MIN_DETECT_DURATION_SEC = 60.0
SAMPLE_COUNT = 24
SAMPLE_MAX_WIDTH = 720
SEARCH_BAND = ocr_quality.Band(0.0, 40.0, 100.0, 60.0)
CLUSTER_HEIGHT_PCT = 10.0
BAND_PAD_PCT = ocr_quality.DETECT_BAND_PAD_PCT
MIN_HITS = 3
# The same text in more samples than this is a logo/notice, not dialogue.
MAX_STATIC_REPEATS = 2


@dataclass(frozen=True)
class TextHit:
    """One centred text box seen in sample frame `frame` (positions in percent)."""

    frame: int
    top: float
    bottom: float
    text: str

    @property
    def center(self) -> float:
        return (self.top + self.bottom) / 2.0


def hits_from_boxes(
    frame: int, boxes: list[dict[str, Any]], *, min_confidence: float
) -> list[TextHit]:
    """Keep confident, subtitle-sized boxes that sit around the horizontal centre."""
    hits: list[TextHit] = []
    for box in boxes:
        text = normalize_ocr_text(str(box.get("text") or ""))
        center_x = box["x"] + box["w"] / 2.0
        if (
            text
            and box["confidence"] >= min_confidence
            and 1.0 <= box["h"] <= 9.0
            and 35.0 <= center_x <= 65.0
        ):
            hits.append(TextHit(frame, box["y"], box["y"] + box["h"], text))
    return hits


def band_from_hits(hits: list[TextHit]) -> ocr_quality.Band | None:
    """Return the full-width band around the densest row of changing text, if any."""
    changing = [
        h
        for h in hits
        if len({o.frame for o in hits if text_similarity(o.text, h.text) >= 0.8})
        <= MAX_STATIC_REPEATS
    ]
    best: list[TextHit] = []
    best_frames = 0
    for anchor in changing:
        group = [
            h for h in changing if 0.0 <= h.center - anchor.center <= CLUSTER_HEIGHT_PCT
        ]
        frames = len({h.frame for h in group})
        if frames > best_frames:
            best, best_frames = group, frames
    if best_frames < MIN_HITS:
        return None
    top = max(0.0, min(h.top for h in best) - BAND_PAD_PCT)
    bottom = min(100.0, max(h.bottom for h in best) + BAND_PAD_PCT)
    return ocr_quality.Band(0.0, round(top, 1), 100.0, round(bottom - top, 1))


def detect_subtitle_band_sync(
    video_path: Path,
    *,
    duration_sec: float,
    engine: Any,
    min_confidence: float,
    cancel_event: asyncio.Event | None = None,
) -> ocr_quality.Band | None:
    """Sample frames evenly and return the subtitle band, or None when it is unclear."""
    if duration_sec < MIN_DETECT_DURATION_SEC:
        return None
    hits: list[TextHit] = []
    for i in range(SAMPLE_COUNT):
        if cancel_event is not None and cancel_event.is_set():
            raise HardsubOcrCancelled("Hardsub OCR cancelled")
        frame = grab_frame_bgr(
            video_path, duration_sec * (i + 0.5) / SAMPLE_COUNT, max_width=SAMPLE_MAX_WIDTH
        )
        if frame is None:
            continue
        result = ocr_frame_bands(
            frame,
            (SEARCH_BAND,),
            engine=engine,
            min_confidence=min_confidence,
            boxguard=False,
            edgetrim=False,
        )
        hits.extend(hits_from_boxes(i, result[0]["boxes"], min_confidence=min_confidence))
    band = band_from_hits(hits)
    logger.info(
        "event=ocr_band_detected video=%s band=%s hits=%d samples=%d",
        video_path.name,
        band.to_dict() if band is not None else None,
        len(hits),
        SAMPLE_COUNT,
    )
    return band
