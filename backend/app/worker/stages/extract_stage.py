"""Step 1 extraction: reuse cached audio segments or acquire media, probe and extract audio."""

import asyncio
from collections.abc import Callable
import inspect
import logging
from pathlib import Path
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import disk_ledger
from backend.app.modules.drive import drive_provider
from backend.app.shared import media_processor
from backend.app.worker.job_queue import _fenced_update_task
from backend.app.worker.stages import download_stage
from backend.app.worker.state import TaskLeaseLostError, TaskStageTimings

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


async def extract_audio_stage(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    workspace_dir: Path,
    task_dir: Path,
    segments_dir: Path,
    reusable_segments: list[media_processor.AudioSegmentSpec],
    lost_lease_event: asyncio.Event,
    reserved_state: dict[str, bool],
    provider: drive_provider.PersonalOAuthDriveProvider,
    on_download_finished: Callable[[], None] | None,
    timings: TaskStageTimings | None,
) -> tuple[Path, list[media_processor.AudioSegmentSpec]]:
    """Return (source video path, audio segments), reusing retry segments when available."""
    if reusable_segments:
        if on_download_finished is not None:
            on_download_finished()
        source_path = media_processor.resolve_video_file_path(
            Path(config_module.settings.MEDIA_DATA_DIR),
            task.file_name,
        )
        segments = reusable_segments
        inferred_duration = max((seg.end_ms for seg in reusable_segments), default=0) / 1000.0
        if task.duration is None and inferred_duration > 0:
            await _fenced_update_task(
                db,
                task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                values={"duration": inferred_duration},
                emit_sse=False,
            )
        duration_sec = float(task.duration or inferred_duration or 0.0)
        if timings is not None:
            timings.extract_s = 0.0
            timings.duration_sec = duration_sec
            timings.segments_count = len(segments)
            timings.reused_segments = True
        logger.info(
            "event=stage_completed stage=extract task_id=%s batch_id=%s "
            "duration_sec=%.2f segments_count=%d reused_segments=true elapsed_s=%.3f",
            task.id,
            task.batch_id,
            duration_sec,
            len(segments),
            0.0,
        )
    else:
        source_path = await download_stage._acquire_media_source(
            db=db,
            task=task,
            worker_id=worker_id,
            attempts=attempts,
            workspace_dir=workspace_dir,
            task_dir=task_dir,
            lost_lease_event=lost_lease_event,
            reserved_state=reserved_state,
            provider=provider,
            on_download_finished=on_download_finished,
            timings=timings,
        )

        if lost_lease_event.is_set():
            raise TaskLeaseLostError(f"Task {task.id} lease lost before extraction")

        await _fenced_update_task(
            db,
            task,
            worker_id=worker_id,
            attempts=attempts,
            lost_lease_event=lost_lease_event,
            values={
                "status": "extracting",
                "progress_pct": max(int(task.progress_pct or 0), 35),
            },
            emit_sse=True,
        )

        extract_started = time.monotonic()
        extract_elapsed_s: float | None = None
        try:
            probe_result = await media_processor.probe_media(source_path)
            await _fenced_update_task(
                db,
                task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                values={"duration": probe_result.duration_sec},
                emit_sse=False,
            )

            shared_wav_path = segments_dir / media_processor.SHARED_AUDIO_WAV_NAME
            extract_kwargs: dict[str, Any] = {}
            if "wav_output_path" in inspect.signature(media_processor.extract_audio_segments).parameters:
                extract_kwargs["wav_output_path"] = shared_wav_path
            segments = await media_processor.extract_audio_segments(
                source_path,
                segments_dir,
                **extract_kwargs,
            )
            media_processor.mark_audio_segments_complete(segments_dir)

            # Retain source video inside data/<video-name>/ alongside the generated .srt;
            # release reservation ledger because physical bytes are now counted on disk.
            if reserved_state["reserved"]:
                disk_ledger.shared_disk_ledger.release(task.id)
                reserved_state["reserved"] = False
            extract_elapsed_s = max(0.0, time.monotonic() - extract_started)
        finally:
            if timings is not None:
                timings.extract_s = (
                    extract_elapsed_s
                    if extract_elapsed_s is not None
                    else max(0.0, time.monotonic() - extract_started)
                )

        duration_sec = float(probe_result.duration_sec or 0.0)
        if timings is not None:
            timings.duration_sec = duration_sec
            timings.segments_count = len(segments)
            timings.reused_segments = False
        logger.info(
            "event=stage_completed stage=extract task_id=%s batch_id=%s "
            "duration_sec=%.2f segments_count=%d reused_segments=false elapsed_s=%.3f",
            task.id,
            task.batch_id,
            duration_sec,
            len(segments),
            extract_elapsed_s,
        )

    return source_path, segments
