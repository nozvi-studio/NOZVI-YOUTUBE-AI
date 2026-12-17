"""Step 1 SRT pipeline orchestration.

The individual steps live in sibling modules:

- ``download_stage``: local upload resolution / Drive download (``_acquire_media_source``)
- ``extract_stage``: reuse retry segments or probe + extract audio segments
- ``asr_stage``: mark transcribing, resume persisted chunks, chunked ASR
- ``ocr_stage``: hardsub OCR (primary pass and hybrid OCR+ASR merge)
- ``srt_output_stage``: SRT render/diarize/write/score and completion commit
- ``followup_stage``: auto-chain Step 2 translation
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask
from backend.app.modules.drive import drive_provider
from backend.app.shared import media_processor
from backend.app.worker.stages import (
    asr_stage,
    extract_stage,
    followup_stage,
    ocr_stage,
    srt_output_stage,
)
from backend.app.worker.stages.srt_output_stage import (
    SRT_ENGINE_OCR_FALLBACK_ASR,
    resolve_srt_source_engine,
)
from backend.app.worker.state import TaskStageTimings

__all__ = [
    "SRT_ENGINE_OCR_FALLBACK_ASR",
    "resolve_srt_source_engine",
    "run_srt_stage",
]


async def run_srt_stage(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    workspace_dir: Path,
    task_dir: Path,
    lost_lease_event: asyncio.Event,
    reserved_state: dict[str, bool],
    heartbeat_stop_event: asyncio.Event | None = None,
    on_download_finished: Callable[[], None] | None = None,
    on_schedule_translate: Callable[[UUID, list[UUID], UUID], None] | None = None,
    timings: TaskStageTimings | None = None,
) -> None:
    """Execute Step 1 SRT pipeline: acquire media -> single-pass extract audio -> ASR -> proofread -> 2-voice analysis -> local SRT save."""
    provider = drive_provider.PersonalOAuthDriveProvider()
    segments_dir = task_dir / "segments"
    reusable_segments = media_processor.load_reusable_audio_segments(segments_dir)

    # 1. Acquire media + extract audio (or reuse segments from a previous attempt).
    source_path, segments = await extract_stage.extract_audio_stage(
        db=db,
        task=task,
        worker_id=worker_id,
        attempts=attempts,
        workspace_dir=workspace_dir,
        task_dir=task_dir,
        segments_dir=segments_dir,
        reusable_segments=reusable_segments,
        lost_lease_event=lost_lease_event,
        reserved_state=reserved_state,
        provider=provider,
        on_download_finished=on_download_finished,
        timings=timings,
    )

    # 2. Mark transcribing, load persisted chunks and build the ASR provider.
    transcription = await asr_stage.prepare_asr_transcription(
        db=db,
        task=task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        segments=segments,
        timings=timings,
    )

    step1_mode = config_module.parse_asr_provider(
        task.asr_provider or config_module.settings.ASR_PROVIDER
    )
    ocr_state = ocr_stage.HardsubOcrState()

    # 3. Hardsub OCR first when requested (falls back to ASR on no cues / no engine).
    (
        ocr_srt_override,
        skip_asr_for_ocr,
        ocr_fell_back_to_asr,
    ) = await ocr_stage.run_primary_hardsub_ocr(
        db=db,
        task=task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        source_path=source_path,
        step1_mode=step1_mode,
        ocr_state=ocr_state,
        timings=timings,
    )

    # 4. Chunked ASR (skipped when OCR already produced the SRT).
    chunk_transcripts = await transcription.run(skip_asr_for_ocr=skip_asr_for_ocr)

    # 5. Render/merge SRT, diarize, write + score, commit completion.
    await srt_output_stage.finalize_srt_output(
        db=db,
        task=task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        segments_dir=segments_dir,
        source_path=source_path,
        step1_mode=step1_mode,
        chunk_transcripts=chunk_transcripts,
        ocr_srt_override=ocr_srt_override,
        ocr_fell_back_to_asr=ocr_fell_back_to_asr,
        ocr_state=ocr_state,
        heartbeat_stop_event=heartbeat_stop_event,
        timings=timings,
    )

    # 6. Auto-chain Step 2 translation.
    await followup_stage.schedule_auto_translate(
        task=task,
        on_schedule_translate=on_schedule_translate,
    )
