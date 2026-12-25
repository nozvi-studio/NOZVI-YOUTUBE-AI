"""Merge sampled OCR observations into SRT cues, score them, and hybrid-merge with ASR cues."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from backend.app.modules.ocr import ocr_quality
from backend.app.modules.ocr.ocr_box_filter import normalize_ocr_text, text_similarity
from backend.app.modules.ocr.ocr_defaults import (
    DEFAULT_MAX_STATIC_MS,
    DEFAULT_MIN_CUE_MS,
    DEFAULT_SIMILARITY_THRESHOLD,
)
from backend.app.shared.srt_utils import SrtCue, _ts_to_ms


def format_srt_timestamp(ms: int) -> str:
    """Format milliseconds into canonical SRT timestamp `HH:MM:SS,mmm`."""
    clamped = max(0, int(ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def merge_ocr_observations_to_cues(
    observations: list[tuple[int, str]] | list[tuple[int, str, float | None]],
    *,
    frame_step_ms: int = 400,
    min_cue_ms: int = DEFAULT_MIN_CUE_MS,
    max_static_ms: int = DEFAULT_MAX_STATIC_MS,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> list[SrtCue]:
    """Convert sampled `(timestamp_ms, text)` observations into deduplicated `SrtCue`s."""
    return [
        cue
        for cue, _stats in merge_ocr_observations_detailed(
            observations,
            frame_step_ms=frame_step_ms,
            min_cue_ms=min_cue_ms,
            max_static_ms=max_static_ms,
            similarity_threshold=similarity_threshold,
        )
    ]


def _normalize_observation_text(raw_text: str) -> str:
    if "\n" not in (raw_text or ""):
        return normalize_ocr_text(raw_text)
    return "\n".join(filter(None, (normalize_ocr_text(part) for part in raw_text.split("\n"))))


def merge_ocr_observations_detailed(
    observations: list[tuple[int, str]] | list[tuple[int, str, float | None]],
    *,
    frame_step_ms: int = 400,
    min_cue_ms: int = DEFAULT_MIN_CUE_MS,
    max_static_ms: int = DEFAULT_MAX_STATIC_MS,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    zh_check: bool = False,
    confirm_single_char: Callable[[int, str], bool] | None = None,
) -> list[tuple[SrtCue, ocr_quality.CueStats]]:
    """Merge observations into cues and keep per-cue evidence for `srt_score`.

    Observations are `(ts_ms, text)` or `(ts_ms, text, confidence)`. With `zh_check`
    the consensus text prefers the more plausible Chinese reading among frequent variants.
    One character seen in a single frame is dropped as noise unless `confirm_single_char`
    (start_ms, text) says it is really on screen.
    """
    if not observations:
        return []

    ordered = sorted(observations, key=lambda item: item[0])
    step = max(50, int(frame_step_ms))
    bridge_gap = int(round(step * 2.1))

    # Active span fields: [start_ms, last_seen_ms, variants, closed_empty_ms, confidences]
    raw_spans: list[list[Any]] = []
    current: list[Any] | None = None

    def _flush_current() -> None:
        nonlocal current
        if current is not None:
            raw_spans.append(current)
            current = None

    for item in ordered:
        ts_ms, raw_text = item[0], item[1]
        conf = item[2] if len(item) > 2 else None
        text = _normalize_observation_text(raw_text)
        if not text:
            if current is not None:
                if current[3] is None:
                    current[3] = ts_ms
                if (ts_ms - current[1]) >= bridge_gap:
                    _flush_current()
            continue

        if current is None:
            current = [ts_ms, ts_ms, [text], None, [conf]]
            continue

        gap = ts_ms - current[1]
        rep_text = current[2][-1]
        if gap <= bridge_gap and text_similarity(rep_text, text) >= similarity_threshold:
            current[1] = ts_ms
            current[2].append(text)
            current[3] = None
            current[4].append(conf)
        else:
            _flush_current()
            current = [ts_ms, ts_ms, [text], None, [conf]]

    _flush_current()

    bigrams = (
        ocr_quality.bigram_counter({v for span in raw_spans for v in span[2]})
        if zh_check
        else None
    )

    out: list[tuple[SrtCue, ocr_quality.CueStats]] = []
    for idx, (start_ms, last_seen_ms, variants, closed_empty_ms, confs) in enumerate(raw_spans):
        natural_end = last_seen_ms + step
        end_ms = (
            min(natural_end, int(closed_empty_ms))
            if closed_empty_ms is not None and int(closed_empty_ms) > start_ms
            else natural_end
        )
        if idx + 1 < len(raw_spans):
            next_start_ms = int(raw_spans[idx + 1][0])
            if end_ms > next_start_ms:
                end_ms = max(start_ms + min(step, 100), next_start_ms)

        duration_ms = end_ms - start_ms
        if duration_ms < min_cue_ms:
            continue

        # Consensus text: most frequent variant (ties -> longer); zh_check adds plausibility.
        best_text = ocr_quality.pick_variant(
            variants, zh_check=zh_check, bigram_support=bigrams
        )

        # Drop single-frame 1-character OCR noise, unless a second look finds it again
        if len(variants) == 1 and len(best_text) <= 1:
            if confirm_single_char is None or not confirm_single_char(start_ms, best_text):
                continue

        # Static logo/title banner guard: short unchanged text staying on screen > max_static_ms
        if duration_ms > max_static_ms and len(best_text) <= 20:
            continue

        stats = ocr_quality.CueStats(
            confidences=[float(c) for c in confs if c is not None],
            variants=list(variants),
        )

        # Merge adjacent spans that ended up resolving to the exact same consensus text
        if (
            out
            and (start_ms - _ts_to_ms(out[-1][0].end)) <= bridge_gap
            and text_similarity(out[-1][0].text, best_text) >= similarity_threshold
        ):
            prev, prev_stats = out[-1]
            prev_stats.confidences.extend(stats.confidences)
            prev_stats.variants.extend(stats.variants)
            out[-1] = (
                SrtCue(
                    index=prev.index,
                    start=prev.start,
                    end=format_srt_timestamp(end_ms),
                    text=best_text if len(best_text) > len(prev.text) else prev.text,
                ),
                prev_stats,
            )
            continue

        out.append(
            (
                SrtCue(
                    index=len(out) + 1,
                    start=format_srt_timestamp(start_ms),
                    end=format_srt_timestamp(end_ms),
                    text=best_text,
                ),
                stats,
            )
        )

    return out


def score_ocr_cues(
    detailed: list[tuple[SrtCue, ocr_quality.CueStats]],
    *,
    zh_check: bool = True,
) -> list[dict[str, Any]]:
    """Per-cue `srt_score` records for OCR cues (persisted next to the SRT)."""
    bigrams = ocr_quality.bigram_counter(c.text for c, _ in detailed) if zh_check else None
    records: list[dict[str, Any]] = []
    for cue, stats in detailed:
        start, end = _ts_to_ms(cue.start), _ts_to_ms(cue.end)
        conf = (sum(stats.confidences) / len(stats.confidences)) if stats.confidences else None
        consensus = None
        if stats.variants:
            consensus = sum(
                1 for v in stats.variants if text_similarity(v, cue.text) >= 0.95
            ) / len(stats.variants)
        lang = (
            ocr_quality.zh_language_score(cue.text, bigram_support=bigrams)
            if zh_check
            else None
        )
        score, flags = ocr_quality.score_cue(
            cue.text,
            duration_ms=end - start,
            ocr_confidence=conf,
            consensus=consensus,
            language_score=lang,
        )
        if stats.rechecked:
            flags.append("rechecked")
        records.append({
            "start": start,
            "end": end,
            "score": score,
            "flags": flags,
            "source": "ocr",
            "digest": ocr_quality.text_digest(cue.text),
        })
    return records


def merge_ocr_and_asr_cues(
    ocr_cues: list[SrtCue],
    asr_cues: list[SrtCue],
    *,
    max_overlap_ratio: float = 0.25,
) -> list[SrtCue]:
    """Hybrid merge: keep OCR hardsub cues as primary, fill unsubtitled gaps from ASR."""
    if not ocr_cues:
        return [
            SrtCue(index=i, start=c.start, end=c.end, text=c.text)
            for i, c in enumerate(asr_cues, start=1)
        ]
    if not asr_cues:
        return [
            SrtCue(index=i, start=c.start, end=c.end, text=c.text)
            for i, c in enumerate(ocr_cues, start=1)
        ]

    ocr_intervals = [(_ts_to_ms(c.start), _ts_to_ms(c.end)) for c in ocr_cues]
    combined: list[tuple[int, int, SrtCue]] = [
        (_ts_to_ms(c.start), _ts_to_ms(c.end), c) for c in ocr_cues
    ]

    for cue in asr_cues:
        a_start = _ts_to_ms(cue.start)
        a_end = _ts_to_ms(cue.end)
        a_dur = max(1, a_end - a_start)
        overlap = 0
        for o_start, o_end in ocr_intervals:
            if o_end <= a_start:
                continue
            if o_start >= a_end:
                break
            overlap += max(0, min(a_end, o_end) - max(a_start, o_start))
        if (float(overlap) / float(a_dur)) < max_overlap_ratio:
            combined.append((a_start, a_end, cue))

    combined.sort(key=lambda entry: (entry[0], entry[1]))
    return [
        SrtCue(index=i, start=item[2].start, end=item[2].end, text=item[2].text)
        for i, item in enumerate(combined, start=1)
    ]
