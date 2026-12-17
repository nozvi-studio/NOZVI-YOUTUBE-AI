"""Step 1 ASR: mark transcribing, resume persisted chunks and transcribe audio segments."""

import asyncio
from datetime import datetime, timezone
import inspect
import logging
import time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask, DubTaskChunk
from backend.app.modules.asr import asr_provider
from backend.app.modules.pipeline import monitoring_service
from backend.app.shared import hardware_policy
from backend.app.shared import media_processor
from backend.app.shared import resource_lanes
from backend.app.worker.job_queue import _fenced_update_task
from backend.app.worker.state import (
    TaskLeaseLostError,
    TaskStageTimings,
    _get_whisper_semaphore,
)

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


class AsrTranscription:
    """Chunked ASR state for one task (formerly closure state inside run_srt_stage).

    Built by :func:`prepare_asr_transcription`; :meth:`run` executes (or skips) the
    transcription and returns the ordered chunk transcripts.
    """

    def __init__(
        self,
        *,
        db: AsyncSession,
        task: DubTask,
        worker_id: UUID,
        attempts: int,
        lost_lease_event: asyncio.Event,
        segments: list[media_processor.AudioSegmentSpec],
        timings: TaskStageTimings | None,
        existing_chunks: dict[int, DubTaskChunk],
        asr: Any,
        detected_language: str | None,
        asr_chunk_concurrency: int,
    ) -> None:
        self.db = db
        self.task = task
        self.worker_id = worker_id
        self.attempts = attempts
        self.lost_lease_event = lost_lease_event
        self.segments = segments
        self.timings = timings
        self.existing_chunks = existing_chunks
        self.asr = asr
        self.detected_language = detected_language

        self.results_by_index: dict[int, media_processor.ChunkTranscript] = {}
        self.total_segments = max(1, len(segments))
        self.chunks_reused = 0
        self.chunks_transcribed = 0
        self.completed_count = 0
        self.retry_count = 0

        self.transcribe_params = inspect.signature(asr.transcribe_chunk).parameters
        self.accepts_var_kw = any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in self.transcribe_params.values()
        )

        self.asr_chunk_sem = asyncio.Semaphore(asr_chunk_concurrency)
        self.db_lock = asyncio.Lock()

        self.transcribe_started: float = 0.0
        self.transcribe_elapsed_s: float | None = None
        self.pipeline_tasks: list[asyncio.Task[None]] = []
        self.asr_lane: Any = None

    def _on_whisper_retry(self) -> None:
        self.retry_count += 1
        if self.timings is not None:
            self.timings.retry_count = self.retry_count

    async def _transcribe_single_segment(
        self,
        seg: media_processor.AudioSegmentSpec,
        lang_hint: str | None,
    ) -> dict[str, Any]:
        task = self.task
        lost_lease_event = self.lost_lease_event
        transcribe_params = self.transcribe_params
        accepts_var_kw = self.accepts_var_kw
        if lost_lease_event.is_set():
            raise TaskLeaseLostError(f"Task {task.id} lease lost during transcription")
        call_kwargs: dict[str, Any] = {"language": lang_hint}
        if accepts_var_kw or "task_id" in transcribe_params:
            call_kwargs["task_id"] = str(task.id)
        if accepts_var_kw or "chunk_index" in transcribe_params:
            call_kwargs["chunk_index"] = seg.chunk_index
        if accepts_var_kw or "on_retry" in transcribe_params:
            call_kwargs["on_retry"] = self._on_whisper_retry
        async with self.asr_chunk_sem:
            if lost_lease_event.is_set():
                raise TaskLeaseLostError(
                    f"Task {task.id} lease lost during transcription"
                )
            transcript_json = await self.asr.transcribe_chunk(
                seg.audio_path,
                **call_kwargs,
            )
        self.chunks_transcribed += 1
        return transcript_json

    async def _finalize_segment(
        self,
        seg: media_processor.AudioSegmentSpec,
        transcript_json: dict[str, Any],
        *,
        was_reused: bool,
    ) -> None:
        db = self.db
        task = self.task
        lost_lease_event = self.lost_lease_event
        existing_chunks = self.existing_chunks

        if not self.detected_language and isinstance(transcript_json, dict):
            normalized = asr_provider.normalize_whisper_language_code(
                transcript_json.get("language")
            )
            if normalized:
                self.detected_language = normalized

        async with self.db_lock:
            if lost_lease_event.is_set():
                raise TaskLeaseLostError(
                    f"Task {task.id} lease lost during chunk persistence"
                )
            if not was_reused:
                existing = existing_chunks.get(seg.chunk_index)
                now_ts = datetime.now(timezone.utc)
                if existing is not None:
                    existing.start_ms = seg.start_ms
                    existing.end_ms = seg.end_ms
                    existing.status = "completed"
                    existing.transcript_json = transcript_json
                    existing.updated_at = now_ts
                else:
                    db.add(
                        DubTaskChunk(
                            task_id=task.id,
                            chunk_index=seg.chunk_index,
                            start_ms=seg.start_ms,
                            end_ms=seg.end_ms,
                            status="completed",
                            transcript_json=transcript_json,
                            updated_at=now_ts,
                        )
                    )
                await db.commit()

            self.results_by_index[seg.chunk_index] = media_processor.ChunkTranscript(
                chunk_index=seg.chunk_index,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                transcript_json=transcript_json,
            )
            self.completed_count += 1
            completed_count = self.completed_count
            total_segments = self.total_segments
            elapsed_srt = max(0.1, time.monotonic() - self.transcribe_started)
            fresh_chunks = max(1, completed_count - self.chunks_reused)
            avg_sec_per_chunk = elapsed_srt / fresh_chunks
            chunks_per_min = 60.0 / avg_sec_per_chunk if avg_sec_per_chunk > 0 else 0.0
            remaining_chunks = max(0, total_segments - completed_count)
            eta_sec_srt = (
                int(remaining_chunks * avg_sec_per_chunk) if remaining_chunks > 0 else 0
            )
            monitoring_service.record_task_telemetry(
                task.id,
                phase="extracting",
                completed_chunks=completed_count,
                total_chunks=total_segments,
                srt_chunks_per_min=chunks_per_min,
                srt_avg_sec_per_chunk=avg_sec_per_chunk,
                eta_seconds=eta_sec_srt,
            )
            next_pct = max(
                int(task.progress_pct or 0),
                40 + int((completed_count / total_segments) * 50),
            )
            await _fenced_update_task(
                db,
                task,
                worker_id=self.worker_id,
                attempts=self.attempts,
                lost_lease_event=lost_lease_event,
                values={"progress_pct": next_pct},
                emit_sse=True,
            )

    async def _process_segment_pipeline(
        self,
        seg: media_processor.AudioSegmentSpec,
    ) -> None:
        existing = self.existing_chunks.get(seg.chunk_index)
        if (
            existing is not None
            and existing.status == "completed"
            and existing.transcript_json is not None
        ):
            self.chunks_reused += 1
            await self._finalize_segment(seg, existing.transcript_json, was_reused=True)
            return

        transcript_json = await self._transcribe_single_segment(seg, self.detected_language)
        await self._finalize_segment(seg, transcript_json, was_reused=False)

    async def _run_transcribe_pipeline(self) -> None:
        existing_chunks = self.existing_chunks
        pipeline_tasks = self.pipeline_tasks
        remaining_segments = list(self.segments)
        # Bootstrap language detection on chunk 0 when unknown, then run remaining chunks concurrently.
        if remaining_segments and self.detected_language is None:
            first_seg = remaining_segments[0]
            first_existing = existing_chunks.get(first_seg.chunk_index)
            if not (
                first_existing is not None
                and first_existing.status == "completed"
                and first_existing.transcript_json is not None
            ):
                first_transcript = await self._transcribe_single_segment(first_seg, None)
                if isinstance(first_transcript, dict):
                    normalized = asr_provider.normalize_whisper_language_code(
                        first_transcript.get("language")
                    )
                    if normalized:
                        self.detected_language = normalized
                pipeline_tasks.append(
                    asyncio.create_task(
                        self._finalize_segment(first_seg, first_transcript, was_reused=False)
                    )
                )
                remaining_segments = remaining_segments[1:]

        for seg in remaining_segments:
            pipeline_tasks.append(asyncio.create_task(self._process_segment_pipeline(seg)))

        if pipeline_tasks:
            try:
                await asyncio.gather(*pipeline_tasks)
            except BaseException:
                for pending in pipeline_tasks:
                    if not pending.done():
                        pending.cancel()
                await asyncio.gather(*pipeline_tasks, return_exceptions=True)
                raise

        self.transcribe_elapsed_s = max(0.0, time.monotonic() - self.transcribe_started)

    async def run(
        self, *, skip_asr_for_ocr: bool
    ) -> list[media_processor.ChunkTranscript]:
        """Run ASR in its resource lane (unless OCR already produced the SRT) and log the stage."""
        task = self.task
        timings = self.timings
        segments = self.segments
        asr_lane = self.asr_lane
        chunk_transcripts: list[media_processor.ChunkTranscript] = []
        try:
            if not skip_asr_for_ocr:
                if asr_lane is not None:
                    async with asr_lane.hold(
                        priority=resource_lanes.PRIORITY_ASR,
                        label=f"asr:{task.id}",
                        cancel_event=self.lost_lease_event,
                    ):
                        await self._run_transcribe_pipeline()
                else:
                    await self._run_transcribe_pipeline()

                chunk_transcripts = [self.results_by_index[seg.chunk_index] for seg in segments]
        finally:
            if timings is not None and not skip_asr_for_ocr:
                timings.transcribe_s = (
                    self.transcribe_elapsed_s
                    if self.transcribe_elapsed_s is not None
                    else max(0.0, time.monotonic() - self.transcribe_started)
                )
                timings.chunks_reused = self.chunks_reused
                timings.chunks_transcribed = self.chunks_transcribed
                timings.detected_language = self.detected_language
                timings.retry_count = self.retry_count

        if not skip_asr_for_ocr:
            logger.info(
                "event=stage_completed stage=transcribe task_id=%s batch_id=%s "
                "segments_total=%d chunks_reused=%d chunks_transcribed=%d "
                "detected_language=%s retry_count=%d elapsed_s=%.3f",
                task.id,
                task.batch_id,
                len(segments),
                self.chunks_reused,
                self.chunks_transcribed,
                self.detected_language or "unknown",
                self.retry_count,
                self.transcribe_elapsed_s,
            )
        return chunk_transcripts


async def prepare_asr_transcription(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    segments: list[media_processor.AudioSegmentSpec],
    timings: TaskStageTimings | None,
) -> AsrTranscription:
    """Mark the task transcribing, load persisted chunks, build the ASR provider and pick its lane."""
    if lost_lease_event.is_set():
        raise TaskLeaseLostError(f"Task {task.id} lease lost before transcription")

    await _fenced_update_task(
        db,
        task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        values={
            "status": "transcribing",
            "progress_pct": max(int(task.progress_pct or 0), 40),
        },
        emit_sse=True,
    )

    existing_chunks_stmt = select(DubTaskChunk).where(DubTaskChunk.task_id == task.id)
    existing_chunks = {
        ch.chunk_index: ch
        for ch in (await db.execute(existing_chunks_stmt)).scalars().all()
    }
    await db.commit()

    hw_limits = hardware_policy.get_active_hardware_limits()
    asr_build_kwargs: dict[str, Any] = {
        "provider": task.asr_provider,
        "semaphore": _get_whisper_semaphore(),
    }
    if "cpu_threads" in inspect.signature(asr_provider.build_asr_provider).parameters:
        asr_build_kwargs["cpu_threads"] = hw_limits.whisper_cpu_threads
    asr = asr_provider.build_asr_provider(
        config_module.settings,
        **asr_build_kwargs,
    )

    detected_language: str | None = None
    for seg in segments:
        existing = existing_chunks.get(seg.chunk_index)
        if (
            existing is not None
            and existing.status == "completed"
            and isinstance(existing.transcript_json, dict)
        ):
            normalized = asr_provider.normalize_whisper_language_code(
                existing.transcript_json.get("language")
            )
            if normalized:
                detected_language = normalized
                break

    transcription = AsrTranscription(
        db=db,
        task=task,
        worker_id=worker_id,
        attempts=attempts,
        lost_lease_event=lost_lease_event,
        segments=segments,
        timings=timings,
        existing_chunks=existing_chunks,
        asr=asr,
        detected_language=detected_language,
        asr_chunk_concurrency=max(1, int(hw_limits.asr_chunk_concurrency)),
    )

    transcription.transcribe_started = time.monotonic()
    needs_fresh_asr = any(
        not (
            existing_chunks.get(seg.chunk_index) is not None
            and existing_chunks[seg.chunk_index].status == "completed"
            and existing_chunks[seg.chunk_index].transcript_json is not None
        )
        for seg in segments
    )
    if needs_fresh_asr:
        effective_provider = str(
            task.asr_provider or config_module.settings.ASR_PROVIDER or ""
        ).strip().lower()
        if effective_provider == "groq":
            asr_lane = resource_lanes.lanes.network
        elif resource_lanes.is_local_cuda_asr_enabled(config_module.settings):
            asr_lane = resource_lanes.lanes.gpu_compute
        else:
            asr_lane = resource_lanes.lanes.cpu_heavy
    else:
        asr_lane = None
    transcription.asr_lane = asr_lane
    return transcription
