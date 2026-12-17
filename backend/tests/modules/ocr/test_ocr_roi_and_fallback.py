"""Subtitle band auto-detection, OCR rejection rules, fallback to ASR and thread cap."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.ocr import ocr_engine, ocr_hardsub, ocr_quality
from backend.app.modules.ocr.ocr_roi_detect import TextHit, band_from_hits, hits_from_boxes
from backend.app.shared import srt_utils
from backend.app.worker.stages import ocr_stage


def _records(count: int, score: int = 85) -> list[dict]:
    return [{"start": i * 1000, "end": i * 1000 + 900, "score": score} for i in range(count)]


def test_band_follows_changing_text_and_ignores_static_notice():
    dialogue = ["我错了我错了", "沈怀川", "求你原谅我", "你该道歉的不是我"]
    hits = [TextHit(i, 68.0, 71.0, text) for i, text in enumerate(dialogue)]
    hits += [TextHit(i, 92.0, 94.0, "影视效果请勿模仿") for i in range(10)]
    band = band_from_hits(hits)
    assert band is not None
    assert band.y < 68.0 and 71.0 < band.y + band.h < 92.0


def test_band_is_none_when_only_static_or_too_few_hits():
    assert band_from_hits([TextHit(i, 92.0, 94.0, "影视效果请勿模仿") for i in range(10)]) is None
    assert band_from_hits([TextHit(0, 70.0, 73.0, "你好"), TextHit(1, 70.0, 73.0, "再见")]) is None


def test_hits_drop_off_center_oversized_and_low_confidence_boxes():
    good = {"x": 40, "y": 70, "w": 20, "h": 3, "text": "你好", "confidence": 0.9}
    boxes = [good, {**good, "x": 2, "w": 10}, {**good, "h": 20}, {**good, "confidence": 0.2}]
    assert len(hits_from_boxes(0, boxes, min_confidence=0.65)) == 1


@pytest.mark.parametrize(
    ("count", "score", "duration", "user_region", "rejected"),
    [
        (0, 85, 180.0, False, True),
        (2, 85, 180.0, False, True),  # measured: wrong region, still scored 85
        (61, 96, 180.0, False, False),  # measured: correct region
        (2, 85, 180.0, True, False),
        (61, 30, 180.0, True, True),
        (2, 85, 20.0, False, False),
    ],
)
def test_ocr_rejection_rules(count, score, duration, user_region, rejected):
    reason = ocr_quality.ocr_rejection_reason(
        _records(count, score), duration_sec=duration, user_selected_region=user_region
    )
    assert (reason is not None) is rejected


def _capture_bands(monkeypatch, *, tuning, detected, **kwargs):
    seen = {"detect_calls": 0, "reported": []}

    async def _meta(_path):
        return 1080, 1920, 600.0

    def _detect(_path, **_kw):
        seen["detect_calls"] += 1
        return detected

    def _extract(_path, **kw):
        seen["bands"] = kw["bands"]
        return [], 0, 0

    monkeypatch.setattr(ocr_hardsub, "_probe_video_meta", _meta)
    monkeypatch.setattr(ocr_hardsub, "detect_subtitle_band_sync", _detect)
    monkeypatch.setattr(ocr_hardsub, "_extract_observations_sync", _extract)
    asyncio.run(
        ocr_hardsub.extract_hardsub_srt_detailed(
            Path(__file__),
            tuning=tuning,
            engine_override=object(),
            on_band_detected=seen["reported"].append,
            **kwargs,
        )
    )
    return seen


def test_detected_band_is_used_only_without_a_chosen_region(monkeypatch):
    detected = ocr_quality.Band(0.0, 60.0, 100.0, 20.0)
    default = ocr_quality.default_bands(0.24, 0.02)
    auto = ocr_quality.tuning_from_config(None)
    chosen = ocr_quality.tuning_from_config({"bands": [{"x": 0, "y": 5, "w": 100, "h": 20}]})

    found = _capture_bands(monkeypatch, tuning=auto, detected=detected)
    assert found["bands"] == (detected,) and found["reported"] == [detected]
    unclear = _capture_bands(monkeypatch, tuning=auto, detected=None)
    assert unclear["bands"] == default and unclear["reported"] == []
    for kwargs in (
        {"tuning": chosen},
        {"tuning": None},
        {"tuning": auto, "roi_bottom_pct": 0.36},
    ):
        skipped = _capture_bands(monkeypatch, detected=detected, **kwargs)
        assert skipped["detect_calls"] == 0 and skipped["reported"] == []


def test_mask_band_prefers_lowest_user_band_then_detected():
    two = {"bands": [{"x": 0, "y": 5, "w": 100, "h": 10}, {"x": 0, "y": 70, "w": 100, "h": 12}]}
    assert ocr_quality.mask_band(two) == ocr_quality.Band(0.0, 70.0, 100.0, 12.0)
    # Detected bands carry the detection padding; the mask only keeps 0.5% of it.
    detected = ocr_quality.with_detected_band(None, ocr_quality.Band(0.0, 72.0, 100.0, 14.8))
    assert ocr_quality.mask_band(detected) == ocr_quality.Band(0.0, 76.5, 100.0, 5.8)
    at_bottom = ocr_quality.with_detected_band(None, ocr_quality.Band(0.0, 85.0, 100.0, 15.0))
    assert ocr_quality.mask_band(at_bottom) == ocr_quality.Band(0.0, 89.5, 100.0, 10.5)
    both = {**two, "detectedBand": {"x": 0, "y": 40, "w": 100, "h": 10}}
    assert ocr_quality.mask_band(both).y == 70.0
    assert ocr_quality.mask_band(None) is None
    assert ocr_quality.mask_band({"detectedBand": "broken"}) is None


def test_detected_band_does_not_mark_config_as_user_chosen():
    stored = ocr_quality.with_detected_band(None, ocr_quality.Band(0.0, 72.0, 100.0, 16.0))
    assert ocr_quality.normalize_ocr_config(stored) == ocr_quality.DEFAULT_OCR_CONFIG
    assert ocr_quality.tuning_from_config(stored).bands == ()


@pytest.mark.parametrize(("count", "falls_back"), [(2, True), (60, False)])
def test_sparse_ocr_falls_back_to_asr(monkeypatch, count, falls_back):
    state = ocr_stage.HardsubOcrState()
    cues = [srt_utils.SrtCue(i + 1, "00:00:01,000", "00:00:02,000", "福") for i in range(count)]

    async def _pass(**kw):
        kw["ocr_state"].score_records[:] = _records(count)
        return cues

    monkeypatch.setattr(ocr_stage, "run_hardsub_ocr_pass", _pass)
    monkeypatch.setattr(ocr_hardsub, "is_ocr_available", lambda: True)
    task = SimpleNamespace(
        id=uuid4(), batch_id=uuid4(), file_name="a.mp4", duration=180.0, ocr_config=None
    )
    srt, skip_asr, fell_back = asyncio.run(
        ocr_stage.run_primary_hardsub_ocr(
            db=None, task=task, worker_id=uuid4(), attempts=1, lost_lease_event=asyncio.Event(),
            source_path=Path(__file__), step1_mode="hardsub_ocr", ocr_state=state, timings=None,
        )
    )
    assert fell_back is falls_back and skip_asr is not falls_back
    assert (srt is None) is falls_back
    assert bool(state.score_records) is not falls_back


@pytest.mark.parametrize(("count", "saved"), [(2, False), (60, True)])
def test_detected_band_saved_only_when_ocr_is_accepted(monkeypatch, count, saved):
    band = ocr_quality.Band(0.0, 72.0, 100.0, 16.0)
    state = ocr_stage.HardsubOcrState()
    cues = [srt_utils.SrtCue(i + 1, "00:00:01,000", "00:00:02,000", "福") for i in range(count)]
    updates = []

    async def _pass(**kw):
        kw["ocr_state"].score_records[:] = _records(count)
        kw["ocr_state"].detected_band = band
        return cues

    async def _update(_db, _task, **kw):
        updates.append(kw["values"])

    monkeypatch.setattr(ocr_stage, "run_hardsub_ocr_pass", _pass)
    monkeypatch.setattr(ocr_stage, "_fenced_update_task", _update)
    monkeypatch.setattr(ocr_hardsub, "is_ocr_available", lambda: True)
    task = SimpleNamespace(
        id=uuid4(), batch_id=uuid4(), file_name="a.mp4", duration=180.0, ocr_config=None
    )
    asyncio.run(
        ocr_stage.run_primary_hardsub_ocr(
            db=None, task=task, worker_id=uuid4(), attempts=1, lost_lease_event=asyncio.Event(),
            source_path=Path(__file__), step1_mode="hardsub_ocr", ocr_state=state, timings=None,
        )
    )
    saved_configs = [v["ocr_config"] for v in updates if "ocr_config" in v]
    if saved:
        assert saved_configs == [{**ocr_quality.DEFAULT_OCR_CONFIG, "detectedBand": band.to_dict()}]
        assert task.ocr_config["detectedBand"] == band.to_dict()
    else:
        assert saved_configs == [] and task.ocr_config is None


def test_ocr_threads_are_capped_in_max_mode(monkeypatch):
    used = {}

    def _rapid(**kwargs):
        used.update(kwargs)
        return object()

    monkeypatch.setitem(
        __import__("sys").modules, "rapidocr_onnxruntime", SimpleNamespace(RapidOCR=_rapid)
    )
    monkeypatch.setattr(ocr_engine, "is_ocr_available", lambda: True)
    monkeypatch.setattr(ocr_engine, "_ocr_engine_cache", None)
    monkeypatch.setattr(
        ocr_engine.hardware_policy,
        "get_active_hardware_limits",
        lambda: SimpleNamespace(whisper_cpu_threads=18),
    )
    ocr_engine._get_rapidocr_engine()
    assert used["intra_op_num_threads"] == ocr_engine.MAX_OCR_CPU_THREADS
    assert used["det_limit_side_len"] == ocr_engine.DET_LIMIT_SIDE_LEN
