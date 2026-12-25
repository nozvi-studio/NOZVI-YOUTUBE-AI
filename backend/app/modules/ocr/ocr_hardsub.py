"""Hardsub OCR subtitle extractor powered by RapidOCR + ONNX Runtime (0 PyTorch).

Streams cropped subtitle-band frames directly from FFmpeg (`rawvideo bgr24` pipe)
without writing temporary PNGs to disk:
- Cheap grayscale frame-diff gate skips ~70-80% of static frames.
- Box-size & corner-watermark sign filter removes channel logos/banners.
- Temporal deduplication merges consecutive frames with consensus text selection.
- Hybrid merge combines OCR hardsub cues with ASR cues for unsubtitled segments.

Orchestration (tuning resolution, low-score recheck, end-to-end extraction) lives here;
the stages live in sibling `ocr_*` modules and the names other modules use are re-exported.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
import time
from pathlib import Path
from typing import Any
import unicodedata

from backend.app.core.config import settings
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.ocr.ocr_box_filter import (
    filter_ocr_boxes,
    filter_ocr_boxes_detailed,
    text_similarity,
)
from backend.app.modules.ocr.ocr_cue_merge import (
    merge_ocr_and_asr_cues,
    merge_ocr_observations_detailed,
    merge_ocr_observations_to_cues,
    score_ocr_cues,
)
from backend.app.modules.ocr.ocr_defaults import (
    DEFAULT_DIFF_THRESHOLD,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_OCR_FPS,
    DEFAULT_ROI_BOTTOM_PCT,
    DEFAULT_ROI_MARGIN_BOTTOM_PCT,
    DEFAULT_ROI_MAX_WIDTH,
)
from backend.app.modules.ocr.ocr_engine import (
    HardsubOcrCancelled,
    HardsubOcrError,
    _get_rapidocr_engine,
    is_ocr_available,
    uses_gpu_compute,
)
from backend.app.modules.ocr.ocr_frames import (
    _extract_observations_sync,
    _probe_video_meta,
    compute_band_layout,
    grab_frame_bgr,
    grab_frame_jpeg,
    grab_frame_png,
    ocr_frame_bands,
)
from backend.app.modules.ocr.ocr_roi_detect import detect_subtitle_band_sync
from backend.app.shared.srt_utils import (
    SrtCue,
    render_srt_cues,
)

# Public names used by other modules (re-exported from the sibling modules above).
__all__ = [
    "HardsubOcrCancelled",
    "HardsubOcrError",
    "_extract_observations_sync",
    "_get_rapidocr_engine",
    "_probe_video_meta",
    "compute_band_layout",
    "extract_hardsub_srt_cues",
    "extract_hardsub_srt_detailed",
    "extract_hardsub_srt_text",
    "filter_ocr_boxes",
    "filter_ocr_boxes_detailed",
    "grab_frame_bgr",
    "grab_frame_jpeg",
    "grab_frame_png",
    "is_ocr_available",
    "merge_ocr_and_asr_cues",
    "merge_ocr_observations_detailed",
    "merge_ocr_observations_to_cues",
    "ocr_frame_bands",
    "score_ocr_cues",
    "uses_gpu_compute",
]

logger = logging.getLogger(__name__)

# One-character lines ("爸", "行") often stay on screen for a single sampled frame. Each one
# costs up to two extra frame reads, so a noisy video stops asking after this many.
SINGLE_CHAR_REREAD_LIMIT = 200


def _single_char_confirmer(
    video_path: Path,
    *,
    bands: tuple[ocr_quality.Band, ...],
    engine: Any,
    min_confidence: float,
    boxguard: bool,
    edgetrim: bool,
    step_ms: int,
    cancel_event: asyncio.Event | None,
    checkpoint: Callable[[], None] | None = None,
) -> Callable[[int, str], bool]:
    """Tell a real one-character line from noise by reading the frames right around it.

    A real line is still there half a sampling step earlier or later; a pattern misread as
    a glyph changes with the slightest movement.
    """
    asked = 0

    def _confirm(start_ms: int, text: str) -> bool:
        nonlocal asked
        if asked >= SINGLE_CHAR_REREAD_LIMIT:
            return False
        asked += 1
        for at_ms in (start_ms + step_ms // 2, start_ms - step_ms // 2):
            if at_ms < 0:
                continue
            if cancel_event is not None and cancel_event.is_set():
                raise HardsubOcrCancelled("Hardsub OCR cancelled")
            frame = grab_frame_bgr(video_path, at_ms / 1000.0)
            if frame is None:
                continue
            if checkpoint is not None:
                checkpoint()
            results = ocr_frame_bands(
                frame, bands, engine=engine, min_confidence=min_confidence,
                boxguard=boxguard, edgetrim=edgetrim,
            )
            if any(r["text"] == text for r in results):
                return True
        return False

    return _confirm


def _is_lone_latin_letter(text: str) -> bool:
    letters = [ch for ch in text if ch.isalnum()]
    return len(letters) == 1 and unicodedata.name(letters[0], "").startswith(("LATIN", "FULLWIDTH LATIN"))


def _drop_lone_latin_letters(
    detailed: list[tuple[SrtCue, ocr_quality.CueStats]],
) -> list[tuple[SrtCue, ocr_quality.CueStats]]:
    """Drop one-letter cues ("O", "H") when most cues are Chinese, Japanese or Korean.

    Buttons and printed cloth are read as such letters, often steadily enough to pass every
    other check. The language comes from the cues: `zh_bigram` is on for any video.
    """
    cjk = sum(1 for cue, _ in detailed if ocr_quality.is_cjk_dominant(cue.text))
    if cjk * 2 <= len(detailed):
        return detailed
    kept = [item for item in detailed if not _is_lone_latin_letter(item[0].text)]
    return [
        (SrtCue(index, cue.start, cue.end, cue.text), stats)
        for index, (cue, stats) in enumerate(kept, start=1)
    ]


def _recheck_low_cues_sync(
    video_path: Path,
    detailed: list[tuple[SrtCue, ocr_quality.CueStats]],
    records: list[dict[str, Any]],
    *,
    bands: tuple[ocr_quality.Band, ...],
    engine: Any,
    min_confidence: float,
    boxguard: bool,
    edgetrim: bool,
    zh_check: bool,
    limit: int,
    cancel_event: asyncio.Event | None,
    checkpoint: Callable[[], None] | None = None,
) -> int:
    """Re-read the weakest cues from one full-resolution (upscaled) frame.

    The new reading replaces the consensus text only when it is clearly more plausible
    Chinese without losing confidence (or, for non-CJK text, clearly more confident).
    """
    order = sorted(
        (i for i, r in enumerate(records) if r["score"] < ocr_quality.LOW_SCORE_THRESHOLD),
        key=lambda i: records[i]["score"],
    )[: max(0, limit)]
    replaced = 0
    for i in order:
        if cancel_event is not None and cancel_event.is_set():
            raise HardsubOcrCancelled("Hardsub OCR cancelled")
        cue, stats = detailed[i]
        mid = (records[i]["start"] + records[i]["end"]) / 2000.0
        frame = grab_frame_bgr(video_path, mid)
        if frame is None:
            continue
        if checkpoint is not None:
            checkpoint()
        results = ocr_frame_bands(
            frame, bands, engine=engine, min_confidence=min_confidence,
            boxguard=boxguard, edgetrim=edgetrim,
        )
        texts = [r["text"] for r in results if r["text"]]
        confs = [r["confidence"] for r in results if r["confidence"] is not None]
        stats.rechecked = True
        if not texts:
            continue
        new_text = "\n".join(texts)
        new_conf = min(confs) if confs else 0.0
        old_conf = (sum(stats.confidences) / len(stats.confidences)) if stats.confidences else 0.0
        if new_text == cue.text:
            stats.confidences.append(new_conf)
            continue
        if zh_check and ocr_quality.is_cjk_dominant(new_text):
            old_lang = ocr_quality.zh_language_score(cue.text) or 0.0
            new_lang = ocr_quality.zh_language_score(new_text) or 0.0
            better = new_lang > old_lang + 0.05 and new_conf >= old_conf - 0.05
        else:
            better = new_conf > old_conf + 0.08
        if better and text_similarity(new_text, cue.text) >= 0.3:
            detailed[i] = (SrtCue(cue.index, cue.start, cue.end, new_text), stats)
            stats.confidences.append(new_conf)
            stats.variants.append(new_text)
            replaced += 1
    return replaced


def _resolve_tuning_values(
    tuning: ocr_quality.OcrTuning | None,
    *,
    fps: float | None,
    roi_bottom_pct: float | None,
    roi_margin_bottom_pct: float | None,
    max_width: int | None,
    diff_threshold: float | None,
    min_confidence: float | None,
) -> dict[str, Any]:
    t = tuning or ocr_quality.OcrTuning(
        boxguard=False, edgetrim=False, zh_bigram=False, recheck=False
    )

    def _pick(explicit: Any, tuned: Any, setting: str, default: Any) -> Any:
        if explicit is not None:
            return explicit
        if tuned is not None:
            return tuned
        return getattr(settings, setting, default)

    return {
        "fps": float(_pick(fps, t.fps, "HARDSUB_OCR_FPS", DEFAULT_OCR_FPS)),
        "roi_bottom_pct": float(_pick(roi_bottom_pct, None, "HARDSUB_OCR_ROI_BOTTOM_PCT", DEFAULT_ROI_BOTTOM_PCT)),
        "roi_margin_bottom_pct": float(_pick(
            roi_margin_bottom_pct, None, "HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT", DEFAULT_ROI_MARGIN_BOTTOM_PCT
        )),
        "max_width": int(_pick(max_width, None, "HARDSUB_OCR_MAX_WIDTH", DEFAULT_ROI_MAX_WIDTH)),
        "diff_threshold": float(_pick(diff_threshold, t.diff_threshold, "HARDSUB_OCR_DIFF_THRESHOLD", DEFAULT_DIFF_THRESHOLD)),
        "min_confidence": float(_pick(min_confidence, t.min_confidence, "HARDSUB_OCR_MIN_CONFIDENCE", DEFAULT_MIN_CONFIDENCE)),
        "tuning": t,
    }


async def extract_hardsub_srt_cues(
    video_path: Path,
    *,
    fps: float | None = None,
    roi_bottom_pct: float | None = None,
    roi_margin_bottom_pct: float | None = None,
    max_width: int | None = None,
    diff_threshold: float | None = None,
    min_confidence: float | None = None,
    cancel_event: asyncio.Event | None = None,
    on_progress: Callable[[float, float], Awaitable[None]] | None = None,
    engine_override: Any = None,
) -> list[SrtCue]:
    """Extract hardsub subtitles from `video_path` into `SrtCue`s (legacy tuning)."""
    cues, _records = await extract_hardsub_srt_detailed(
        video_path,
        tuning=None,
        fps=fps,
        roi_bottom_pct=roi_bottom_pct,
        roi_margin_bottom_pct=roi_margin_bottom_pct,
        max_width=max_width,
        diff_threshold=diff_threshold,
        min_confidence=min_confidence,
        cancel_event=cancel_event,
        on_progress=on_progress,
        engine_override=engine_override,
    )
    return cues


async def extract_hardsub_srt_detailed(
    video_path: Path,
    *,
    tuning: ocr_quality.OcrTuning | None,
    fps: float | None = None,
    roi_bottom_pct: float | None = None,
    roi_margin_bottom_pct: float | None = None,
    max_width: int | None = None,
    diff_threshold: float | None = None,
    min_confidence: float | None = None,
    cancel_event: asyncio.Event | None = None,
    on_progress: Callable[[float, float], Awaitable[None]] | None = None,
    engine_override: Any = None,
    checkpoint: Callable[[], None] | None = None,
    on_band_detected: Callable[[ocr_quality.Band], None] | None = None,
) -> tuple[list[SrtCue], list[dict[str, Any]]]:
    """Extract hardsub cues plus their `srt_score` records.

    `tuning=None` reproduces the legacy single-band behaviour (no boxguard / edgetrim /
    zh_bigram / recheck / second look at one-character lines / lone letter filter); scores are computed either way. With a tuning that has no bands,
    the subtitle band is detected from sample frames (default bottom band when unclear).
    `checkpoint` is called from the OCR thread between inferences and may block.
    `on_band_detected` receives the auto-detected band, when detection finds one.
    """
    if not video_path.is_file():
        raise HardsubOcrError("Không tìm thấy file video để đọc phụ đề trên hình.")

    width, height, duration_sec = await _probe_video_meta(video_path)
    eff = _resolve_tuning_values(
        tuning,
        fps=fps,
        roi_bottom_pct=roi_bottom_pct,
        roi_margin_bottom_pct=roi_margin_bottom_pct,
        max_width=max_width,
        diff_threshold=diff_threshold,
        min_confidence=min_confidence,
    )
    t: ocr_quality.OcrTuning = eff["tuning"]
    engine = engine_override if engine_override is not None else await asyncio.to_thread(_get_rapidocr_engine)
    bands = t.bands
    # Auto-detect only when nobody chose a region: no saved bands, no explicit argument,
    # no HARDSUB_OCR_ROI_* override.
    if not bands and tuning is not None and (
        eff["roi_bottom_pct"] == DEFAULT_ROI_BOTTOM_PCT
        and eff["roi_margin_bottom_pct"] == DEFAULT_ROI_MARGIN_BOTTOM_PCT
    ):
        detected = await asyncio.to_thread(
            detect_subtitle_band_sync,
            video_path,
            duration_sec=duration_sec,
            engine=engine,
            min_confidence=eff["min_confidence"],
            cancel_event=cancel_event,
        )
        bands = (detected,) if detected is not None else ()
        if detected is not None and on_band_detected is not None:
            on_band_detected(detected)
    bands = bands or ocr_quality.default_bands(eff["roi_bottom_pct"], eff["roi_margin_bottom_pct"])
    loop = asyncio.get_running_loop()

    def _progress_bridge(done_s: float, total_s: float) -> None:
        if on_progress is not None:
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(on_progress(done_s, total_s))
            )

    started = time.monotonic()
    observations, total_frames, ocr_runs = await asyncio.to_thread(
        _extract_observations_sync,
        video_path,
        width=width,
        height=height,
        duration_sec=duration_sec,
        fps=eff["fps"],
        roi_bottom_pct=eff["roi_bottom_pct"],
        roi_margin_bottom_pct=eff["roi_margin_bottom_pct"],
        max_width=eff["max_width"],
        diff_threshold=eff["diff_threshold"],
        min_confidence=eff["min_confidence"],
        engine=engine,
        cancel_event=cancel_event,
        on_progress_sync=_progress_bridge if on_progress is not None else None,
        bands=bands,
        boxguard=t.boxguard,
        edgetrim=t.edgetrim,
        checkpoint=checkpoint,
    )

    step_ms = max(50, int(round(1000.0 / max(0.5, eff["fps"]))))
    confirm_single_char = None
    if tuning is not None:
        confirm_single_char = _single_char_confirmer(
            video_path,
            bands=bands,
            engine=engine,
            min_confidence=eff["min_confidence"],
            boxguard=t.boxguard,
            edgetrim=t.edgetrim,
            step_ms=step_ms,
            cancel_event=cancel_event,
            checkpoint=checkpoint,
        )
    detailed = await asyncio.to_thread(
        merge_ocr_observations_detailed,
        observations,
        frame_step_ms=step_ms,
        zh_check=t.zh_bigram,
        confirm_single_char=confirm_single_char,
    )
    records = score_ocr_cues(detailed)
    rechecked = 0
    if t.recheck and t.recheck_limit > 0 and detailed:
        rechecked = await asyncio.to_thread(
            _recheck_low_cues_sync,
            video_path,
            detailed,
            records,
            bands=bands,
            engine=engine,
            min_confidence=eff["min_confidence"],
            boxguard=t.boxguard,
            edgetrim=t.edgetrim,
            zh_check=t.zh_bigram,
            limit=t.recheck_limit,
            cancel_event=cancel_event,
            checkpoint=checkpoint,
        )
        records = score_ocr_cues(detailed)
    if tuning is not None:
        # After the recheck, which can itself turn a cue into a lone letter.
        cleaned = _drop_lone_latin_letters(detailed)
        if len(cleaned) != len(detailed):
            detailed = cleaned
            records = score_ocr_cues(detailed)
    cues = [cue for cue, _ in detailed]
    elapsed = time.monotonic() - started
    total_checks = total_frames * max(1, len(bands))
    skip_pct = round((1.0 - (ocr_runs / float(total_checks))) * 100.0, 1) if total_checks > 0 else 0.0
    logger.info(
        "event=hardsub_ocr_completed video=%s bands=%d frames=%d ocr_runs=%d skipped_pct=%.1f%% cues=%d rechecked=%d elapsed_s=%.2f",
        video_path.name,
        len(bands),
        total_frames,
        ocr_runs,
        skip_pct,
        len(cues),
        rechecked,
        elapsed,
    )
    return cues, records


async def extract_hardsub_srt_text(
    video_path: Path,
    **kwargs: Any,
) -> tuple[str, list[SrtCue]]:
    """Extract hardsub cues and render canonical UTF-8 SRT text."""
    cues = await extract_hardsub_srt_cues(video_path, **kwargs)
    return render_srt_cues(cues), cues
