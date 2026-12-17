"""Step 1 hardsub OCR: primary OCR pass (hardsub_ocr mode) and OCR+ASR merge (hybrid_ocr mode)."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
import logging
from pathlib import Path
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.transvoice import DubTask
from backend.app.modules.ocr import ocr_hardsub
from backend.app.modules.ocr import ocr_quality
from backend.app.shared import resource_lanes
from backend.app.shared import srt_utils
from backend.app.worker.job_queue import _fenced_update_task
from backend.app.worker.state import TaskLeaseLostError, TaskStageTimings

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


# OCR lends the GPU to waiting TTS after this long. Each loan lasts one TTS batch
# (about 8 seconds), so much shorter turns mostly delay the SRT.
OCR_GPU_TURN_SEC = 60.0


@dataclass
class HardsubOcrState:
    """OCR results shared across passes of one task (elapsed time + per-cue score records)."""

    elapsed_s: float = 0.0
    score_records: list[dict[str, Any]] = field(default_factory=list)
    detected_band: ocr_quality.Band | None = None


def _rejection_reason(task: DubTask, ocr_state: HardsubOcrState) -> str | None:
    tuning = ocr_quality.tuning_from_config(getattr(task, "ocr_config", None))
    return ocr_quality.ocr_rejection_reason(
        ocr_state.score_records,
        duration_sec=float(task.duration or 0.0),
        user_selected_region=bool(tuning.bands),
    )


def _gpu_checkpoint(
    slot: resource_lanes.LaneSlot, cancel_event: asyncio.Event
) -> Callable[[], None]:
    """Build the OCR-thread callback that lends the GPU to waiting TTS every few seconds."""
    loop = asyncio.get_running_loop()
    turn_started = time.monotonic()

    def _checkpoint() -> None:
        nonlocal turn_started
        if time.monotonic() - turn_started < OCR_GPU_TURN_SEC:
            return
        try:
            resource_lanes.wait_from_thread(
                slot.yield_to_others(), loop, stopped=cancel_event.is_set
            )
        except resource_lanes.LaneCancelledError:
            raise ocr_hardsub.HardsubOcrCancelled("Hardsub OCR cancelled") from None
        turn_started = time.monotonic()

    return _checkpoint


async def run_hardsub_ocr_pass(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    source_path: Path,
    ocr_state: HardsubOcrState,
    pct_start: int,
    pct_end: int,
) -> list[Any]:
    ocr_started = time.monotonic()
    on_gpu = await asyncio.to_thread(ocr_hardsub.uses_gpu_compute)
    ocr_lane = (
        resource_lanes.lanes.gpu_compute
        if on_gpu
        else resource_lanes.lanes.cpu_heavy
    )
    last_pct = pct_start

    async def _on_ocr_progress(done_s: float, total_s: float) -> None:
        nonlocal last_pct
        if total_s <= 0 or lost_lease_event.is_set():
            return
        pct = min(
            pct_end,
            pct_start + int((done_s / total_s) * max(1, pct_end - pct_start)),
        )
        if pct > last_pct:
            last_pct = pct
            with suppress(Exception):
                await _fenced_update_task(
                    db,
                    task,
                    worker_id=worker_id,
                    attempts=attempts,
                    lost_lease_event=lost_lease_event,
                    values={"progress_pct": pct},
                    emit_sse=True,
                )

    try:
        async with ocr_lane.hold(
            priority=resource_lanes.PRIORITY_ASR,
            label=f"ocr:{task.id}",
            cancel_event=lost_lease_event,
        ) as slot:
            cues, records = await ocr_hardsub.extract_hardsub_srt_detailed(
                source_path,
                tuning=ocr_quality.tuning_from_config(getattr(task, "ocr_config", None)),
                cancel_event=lost_lease_event,
                on_progress=_on_ocr_progress,
                checkpoint=_gpu_checkpoint(slot, lost_lease_event) if on_gpu else None,
                on_band_detected=lambda band: setattr(ocr_state, "detected_band", band),
            )
            ocr_state.score_records[:] = records
    except ocr_hardsub.HardsubOcrCancelled as exc:
        raise TaskLeaseLostError(f"Task {task.id} lease lost during Hardsub OCR") from exc
    finally:
        ocr_state.elapsed_s = max(0.0, time.monotonic() - ocr_started)
    return cues


async def _save_detected_band(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    ocr_state: HardsubOcrState,
) -> None:
    """Keep the auto-detected band on the task so render can mask the same region."""
    band = ocr_state.detected_band
    current = getattr(task, "ocr_config", None)
    if band is None or ocr_quality.tuning_from_config(current).bands:
        return
    stored = ocr_quality.with_detected_band(current, band)
    await _fenced_update_task(
        db,
        task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        values={"ocr_config": stored},
        emit_sse=False,
    )
    task.ocr_config = stored


async def run_primary_hardsub_ocr(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    source_path: Path,
    step1_mode: str,
    ocr_state: HardsubOcrState,
    timings: TaskStageTimings | None,
) -> tuple[str | None, bool, bool]:
    """In hardsub_ocr mode, try OCR first.

    Returns (ocr_srt_override, skip_asr_for_ocr, ocr_fell_back_to_asr).
    """
    ocr_srt_override: str | None = None
    skip_asr_for_ocr = False
    ocr_fell_back_to_asr = False
    if step1_mode == "hardsub_ocr":
        if source_path.is_file() and ocr_hardsub.is_ocr_available():
            ocr_cues = await run_hardsub_ocr_pass(
                db=db,
                task=task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                source_path=source_path,
                ocr_state=ocr_state,
                pct_start=40,
                pct_end=90,
            )
            rejection = _rejection_reason(task, ocr_state)
            if ocr_cues and rejection is None:
                ocr_srt_override = srt_utils.render_srt_cues(ocr_cues)
                skip_asr_for_ocr = True
                await _save_detected_band(
                    db=db,
                    task=task,
                    worker_id=worker_id,
                    attempts=attempts,
                    lost_lease_event=lost_lease_event,
                    ocr_state=ocr_state,
                )
                if timings is not None:
                    timings.transcribe_s = ocr_state.elapsed_s
                logger.info(
                    "event=stage_completed stage=hardsub_ocr task_id=%s batch_id=%s cues=%d elapsed_s=%.3f",
                    task.id,
                    task.batch_id,
                    len(ocr_cues),
                    ocr_state.elapsed_s,
                )
            else:
                ocr_fell_back_to_asr = True
                ocr_state.score_records.clear()
                logger.warning(
                    "Hardsub OCR unusable for task %s (%s): cues=%d reason=%s; falling back to ASR",
                    task.id,
                    task.file_name,
                    len(ocr_cues),
                    rejection,
                )
        else:
            ocr_fell_back_to_asr = True
            logger.warning(
                "Hardsub OCR requested for task %s but video/engine unavailable; falling back to Faster-Whisper ASR",
                task.id,
            )
    return ocr_srt_override, skip_asr_for_ocr, ocr_fell_back_to_asr


async def merge_hybrid_ocr(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    source_path: Path,
    step1_mode: str,
    ocr_state: HardsubOcrState,
    srt_text: str,
) -> tuple[str, bool]:
    """In hybrid_ocr mode, merge OCR cues into the ASR SRT. Returns (srt_text, hybrid_merged)."""
    hybrid_merged = False
    if (
        step1_mode == "hybrid_ocr"
        and source_path.is_file()
        and ocr_hardsub.is_ocr_available()
    ):
        ocr_cues = await run_hardsub_ocr_pass(
            db=db,
            task=task,
            worker_id=worker_id,
            attempts=attempts,
            lost_lease_event=lost_lease_event,
            source_path=source_path,
            ocr_state=ocr_state,
            pct_start=85,
            pct_end=91,
        )
        rejection = _rejection_reason(task, ocr_state)
        if rejection is not None:
            ocr_state.score_records.clear()
            logger.warning(
                "Hybrid OCR ignored for task %s: cues=%d reason=%s; keeping ASR only",
                task.id,
                len(ocr_cues),
                rejection,
            )
        elif ocr_cues:
            asr_cues = srt_utils.parse_srt_cues(srt_text)
            merged_cues = ocr_hardsub.merge_ocr_and_asr_cues(ocr_cues, asr_cues)
            srt_text = srt_utils.render_srt_cues(merged_cues)
            hybrid_merged = True
            await _save_detected_band(
                db=db,
                task=task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                ocr_state=ocr_state,
            )
            logger.info(
                "event=stage_completed stage=hybrid_ocr_merge task_id=%s ocr_cues=%d asr_cues=%d merged_cues=%d elapsed_s=%.3f",
                task.id,
                len(ocr_cues),
                len(asr_cues),
                len(merged_cues),
                ocr_state.elapsed_s,
            )
    return srt_text, hybrid_merged
