"""Step 1 SRT finalisation: render/merge SRT, diarize, write + score, commit completion."""

import asyncio
from datetime import datetime, timezone
import inspect
import logging
import os
from pathlib import Path
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.speakers import speaker_review
from backend.app.shared import media_processor
from backend.app.shared import resource_lanes
from backend.app.worker.job_queue import _fenced_update_task, commit_task_completion
from backend.app.worker.stages import ocr_stage
from backend.app.worker.state import TaskLeaseLostError, TaskStageTimings

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


SRT_ENGINE_OCR_FALLBACK_ASR = "ocr_fallback_asr"


def resolve_srt_source_engine(
    step1_mode: str,
    *,
    used_ocr_only: bool,
    hybrid_merged: bool,
    ocr_fell_back_to_asr: bool,
) -> str:
    """Return the engine that actually produced the Step 1 SRT (vs. the requested provider)."""
    if step1_mode == "hardsub_ocr":
        if used_ocr_only:
            return "hardsub_ocr"
        return SRT_ENGINE_OCR_FALLBACK_ASR
    if step1_mode == "hybrid_ocr":
        if hybrid_merged:
            return "hybrid_ocr"
        return SRT_ENGINE_OCR_FALLBACK_ASR
    if ocr_fell_back_to_asr:
        return SRT_ENGINE_OCR_FALLBACK_ASR
    return step1_mode or "faster_whisper"


async def finalize_srt_output(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    segments_dir: Path,
    source_path: Path,
    step1_mode: str,
    chunk_transcripts: list[media_processor.ChunkTranscript],
    ocr_srt_override: str | None,
    ocr_fell_back_to_asr: bool,
    ocr_state: ocr_stage.HardsubOcrState,
    heartbeat_stop_event: asyncio.Event | None,
    timings: TaskStageTimings | None,
) -> None:
    """Produce the final SRT next to the source video and commit task completion."""
    hybrid_merged = False
    upload_output_started = time.monotonic()
    upload_elapsed_s: float | None = None
    try:
        data_dir = Path(config_module.settings.MEDIA_DATA_DIR)
        srt_path = media_processor.resolve_srt_file_path(
            data_dir,
            task.file_name,
        )
        if ocr_srt_override is not None:
            srt_text = ocr_srt_override
        else:
            srt_text = media_processor.render_srt_from_chunks(chunk_transcripts)
            srt_text, hybrid_merged = await ocr_stage.merge_hybrid_ocr(
                db=db,
                task=task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                source_path=source_path,
                step1_mode=step1_mode,
                ocr_state=ocr_state,
                srt_text=srt_text,
            )

        await _fenced_update_task(
            db,
            task,
            worker_id=worker_id,
            attempts=attempts,
            lost_lease_event=lost_lease_event,
            values={"progress_pct": max(int(task.progress_pct or 0), 93)},
            emit_sse=True,
        )
        shared_wav = segments_dir / media_processor.SHARED_AUDIO_WAV_NAME
        analyze_kwargs: dict[str, Any] = {}
        if shared_wav.is_file() and "audio_wav" in inspect.signature(speaker_review.analyze).parameters:
            analyze_kwargs["audio_wav"] = shared_wav
        diarize_queued = time.monotonic()
        async with resource_lanes.lanes.cpu_heavy.hold(
            label=f"diarize:{task.id}",
            cancel_event=lost_lease_event,
        ):
            diarize_started = time.monotonic()
            await speaker_review.analyze(task, srt_text, chunk_transcripts, **analyze_kwargs)
        if timings is not None:
            timings.diarize_wait_s = diarize_started - diarize_queued
            timings.diarize_s = time.monotonic() - diarize_started
        if lost_lease_event.is_set():
            raise TaskLeaseLostError(f"Task {task.id} lease lost before saving output")

        await _fenced_update_task(
            db,
            task,
            worker_id=worker_id,
            attempts=attempts,
            lost_lease_event=lost_lease_event,
            values={
                "status": "uploading_output",
                "progress_pct": 95,
                "srt_source_engine": resolve_srt_source_engine(
                    step1_mode,
                    used_ocr_only=ocr_srt_override is not None,
                    hybrid_merged=hybrid_merged,
                    ocr_fell_back_to_asr=ocr_fell_back_to_asr,
                ),
            },
            emit_sse=True,
        )

        def _write_srt_atomic() -> None:
            srt_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = srt_path.with_suffix(".srt.tmp")
            tmp_path.write_text(srt_text, encoding="utf-8")
            os.replace(str(tmp_path), str(srt_path))

        await asyncio.to_thread(_write_srt_atomic)

        # srt_score: per-cue confidence file next to the SRT + episode summary on the task.
        srt_quality_summary: dict[str, Any] | None = None
        try:
            engine_label = resolve_srt_source_engine(
                step1_mode,
                used_ocr_only=ocr_srt_override is not None,
                hybrid_merged=hybrid_merged,
                ocr_fell_back_to_asr=ocr_fell_back_to_asr,
            )
            cue_scores = await asyncio.to_thread(
                ocr_quality.score_srt_text,
                srt_text,
                ocr_records=ocr_state.score_records,
                asr_segments=ocr_quality.asr_segments_from_chunks(chunk_transcripts),
            )
            srt_quality_summary = await asyncio.to_thread(
                ocr_quality.write_scores, srt_path, engine=engine_label, cue_scores=cue_scores
            )
        except Exception:
            logger.warning("Could not compute srt_score for task %s", task.id, exc_info=True)
        if srt_quality_summary is not None:
            await _fenced_update_task(
                db,
                task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                values={"srt_quality": srt_quality_summary},
                emit_sse=False,
            )

        resolved_folder_name = srt_path.parent.name
        relative_srt_ref = f"{resolved_folder_name}/{srt_path.name}"
        output_download_link = f"/api/v1/transvoice/tasks/{task.id}/srt"

        if task.resolved_output_folder_id != resolved_folder_name:
            await _fenced_update_task(
                db,
                task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                values={"resolved_output_folder_id": resolved_folder_name},
                emit_sse=False,
            )

        if heartbeat_stop_event is not None:
            heartbeat_stop_event.set()

        committed = await commit_task_completion(
            db=db,
            task_id=task.id,
            worker_id=worker_id,
            attempts=attempts,
            output_srt_drive_file_id=relative_srt_ref,
            output_drive_web_link=output_download_link,
        )
        if not committed:
            lost_lease_event.set()
            raise TaskLeaseLostError(
                f"Lease lost or task cancelled during completion commit: {task.id}"
            )

        task.status = "completed"
        task.progress_pct = 100
        task.resolved_output_folder_id = resolved_folder_name
        task.output_srt_drive_file_id = relative_srt_ref
        task.output_drive_web_link = output_download_link
        task.locked_by = None
        task.locked_at = None
        task.error_code = None
        task.error_message = None
        task.updated_at = datetime.now(timezone.utc)
        await batch_state.sync_batch_status_and_notify(db, task.batch_id, task.user_id)
        await batch_state.emit_task_update(db, task)
        await db.commit()
        upload_elapsed_s = max(0.0, time.monotonic() - upload_output_started)
        has_more_steps = any(
            step in (task.pipeline_steps or [])
            for step in ("translate", "tts", "render")
        )
        await job_tracker.record_job_run_milestone(
            task_id=task.id,
            user_id=task.user_id,
            video_name=task.file_name,
            folder_name=resolved_folder_name,
            duration_sec=task.duration,
            pipeline_steps=list(task.pipeline_steps or ["srt"]),
            current_stage="translate" if has_more_steps else "completed",
            status="running" if has_more_steps else "completed",
            progress_pct=25 if has_more_steps else 100,
            clear_error=True,
            stage_timings_update=(
                {
                    "queued_wait_s": round(float(timings.queued_wait_s or 0.0), 2),
                    "extract_s": round(float(timings.extract_s or 0.0), 2),
                    "srt_s": round(float(timings.transcribe_s or 0.0), 2),
                    "diarize_wait_s": round(timings.diarize_wait_s, 2),
                    "diarize_s": round(timings.diarize_s, 2),
                }
                if timings is not None
                else None
            ),
        )
    finally:
        if timings is not None:
            timings.upload_output_s = (
                upload_elapsed_s
                if upload_elapsed_s is not None
                else max(0.0, time.monotonic() - upload_output_started)
            )

    logger.info(
        "event=stage_completed stage=upload_output task_id=%s batch_id=%s elapsed_s=%.3f",
        task.id,
        task.batch_id,
        upload_elapsed_s,
    )
