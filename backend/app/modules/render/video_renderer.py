"""Step 4 Video Renderer: mix separated instrumental + market dubbed voice, remux `-c:v copy`.

Output path convention (saved alongside original video, SRT, and dubbed MP3):
    data/<video_stem>/<video_stem>.<MARKET_CODE>.mp4
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import time
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update

from backend.app.core import local_db
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.render import background_audio
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import job_tracker
from backend.app.shared import resource_lanes
from backend.app.modules.speakers import speaker_review
from backend.app.modules.render import vocal_separator
from backend.app.modules.render.render_config import (
    ASPECT_PRESET_DIMENSIONS,
    apply_task_render_overrides,
    resolve_render_config,
    normalize_subtitle_config,
    normalize_task_render_overrides,
)
from backend.app.modules.render.render_encoders import detect_video_encoder
from backend.app.modules.render.render_errors import RenderError
from backend.app.modules.render.render_ffmpeg import _run_ffmpeg_remux
from backend.app.modules.render.render_job_queue import (
    _render_heartbeat_loop,
    _update_job_progress,
    enqueue_render_if_enabled,
    enqueue_render_job,
    reclaim_expired_leases,
    requeue_owned_jobs,
)
from backend.app.modules.render.render_paths import (
    resolve_dubbed_audio_path,
    resolve_render_output_path,
)
from backend.app.modules.render.render_preview import render_quick_preview
from backend.app.modules.render.render_probe import probe_video_dimensions
from backend.app.modules.render.render_source_plan import (
    mask_fallback_message,
    resolve_dialogue_plan,
    resolve_inpaint_plan,
)
from backend.app.modules.render.render_subtitles import (
    collect_subtitle_cues,
    write_ass_subtitle_file,
)

# Public entry point re-exports (imported via `video_renderer` by routers, worker and services).
__all__ = [
    "RenderError",
    "apply_task_render_overrides",
    "resolve_render_config",
    "enqueue_render_if_enabled",
    "enqueue_render_job",
    "normalize_subtitle_config",
    "normalize_task_render_overrides",
    "process_next",
    "reclaim_expired_leases",
    "render_quick_preview",
    "requeue_owned_jobs",
    "resolve_render_output_path",
]

logger = logging.getLogger(__name__)


async def process_next(
    worker_id: UUID | None = None,
    *,
    preferred_encoder: str | None = None,
) -> bool:
    """Claim one queued RenderJob (SKIP LOCKED), separate vocals if needed, and remux."""
    active_worker_id = worker_id or uuid4()
    local_volume = speaker_review.volume_id()
    claim_conditions = [RenderJob.state == "queued"]
    if local_volume:
        claim_conditions.append(
            or_(RenderJob.volume.is_(None), RenderJob.volume == local_volume)
        )
    async with local_db.LocalAsyncSessionLocal() as db:
        stmt = local_db.with_for_update_safe(
            select(RenderJob)
            .where(*claim_conditions)
            .order_by(RenderJob.updated_at.asc())
            .limit(1),
            db,
            skip_locked=True,
        )
        job = (await db.execute(stmt)).scalar_one_or_none()
        if job is None:
            return False

        task = await db.get(DubTask, job.task_id)
        async with AsyncSessionLocal() as cloud_mkt_db:
            market = await cloud_mkt_db.get(Market, job.market_id)
        narr = await db.get(Narration, (job.task_id, job.market_id))
        now = datetime.now(timezone.utc)
        if task is None or market is None:
            job.state = "failed"
            job.message = "Không tìm thấy video hoặc thị trường tương ứng."
            job.locked_by = None
            job.locked_at = None
            job.updated_at = now
            await db.commit()
            return True

        task_id = task.id
        market_id = market.id
        user_id = task.user_id
        task_file_name = task.file_name
        task_folder_name = task.resolved_output_folder_id or task.target_output_folder_id
        task_pipeline_steps = list(task.pipeline_steps or [])
        duration_sec = float(task.duration or 0.0) or None
        # Per-video overrides (DubTask.render_overrides) win over the job/global render config,
        # and the OCR subtitle band, when known, places the hardsub mask.
        sub_cfg = resolve_render_config(
            job.subtitle_config,
            getattr(task, "render_overrides", None),
            getattr(task, "ocr_config", None),
        )
        sub_cues = (
            collect_subtitle_cues(task, market, narr)
            if bool(sub_cfg["enabled"])
            else []
        )

        if narr is None or narr.state != "ready":
            job.state = "failed"
            job.message = "Cần hoàn tất tạo giọng đọc (Bước 3) trước khi render video."
            job.locked_by = None
            job.locked_at = None
            job.updated_at = now
            await batch_state.emit_render_update(
                db,
                user_id=user_id,
                task_id=task_id,
                market_id=market_id,
                state=job.state,
                progress_pct=0,
                stage="failed",
                message=job.message,
            )
            await db.commit()
            return True

        has_inst = vocal_separator.has_cached_instrumental(
            task.file_name,
            task.resolved_output_folder_id,
        )
        next_state = "mixing" if has_inst else "separating"
        next_pct = 70 if has_inst else 2
        if local_db.is_sqlite_session(db):
            cas_res = await db.execute(
                update(RenderJob)
                .where(
                    RenderJob.task_id == task_id,
                    RenderJob.market_id == market_id,
                    RenderJob.state == "queued",
                )
                .values(
                    state=next_state,
                    stage=next_state,
                    progress_pct=next_pct,
                    message=None,
                    locked_by=active_worker_id,
                    locked_at=now,
                    updated_at=now,
                )
            )
            if (cas_res.rowcount or 0) != 1:
                await db.rollback()
                return False
            job.state = next_state
            job.stage = next_state
            job.progress_pct = next_pct
            job.message = None
            job.locked_by = active_worker_id
            job.locked_at = now
            job.updated_at = now
        else:
            job.state = next_state
            job.stage = next_state
            job.progress_pct = next_pct
            job.message = None
            job.locked_by = active_worker_id
            job.locked_at = now
            job.updated_at = now
        await batch_state.emit_render_update(
            db,
            user_id=user_id,
            task_id=task_id,
            market_id=market_id,
            state=job.state,
            progress_pct=job.progress_pct,
            stage=job.stage,
        )
        try:
            from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log

            await safe_record_event_log(
                db,
                level="info",
                event_type="render_started",
                message=f"Bắt đầu render video ({market.code}): {task.file_name}",
                task_id=task_id,
                actor_id=user_id,
                metadata={
                    "marketId": str(market_id),
                    "marketCode": market.code,
                    "stage": job.stage,
                },
            )
        except Exception:
            pass
        await db.commit()

    loop = asyncio.get_running_loop()
    last_emit = {"pct": -1}
    hb_stop = asyncio.Event()
    hb_task = asyncio.create_task(
        _render_heartbeat_loop(task_id, market_id, active_worker_id, hb_stop)
    )

    def _schedule_progress(state: str, stage: str, mapped_pct: int) -> None:
        if mapped_pct == last_emit["pct"]:
            return
        last_emit["pct"] = mapped_pct
        asyncio.run_coroutine_threadsafe(
            _update_job_progress(
                task_id,
                market_id,
                user_id,
                state=state,
                progress_pct=mapped_pct,
                stage=stage,
                worker_id=active_worker_id,
            ),
            loop,
        )

    render_started = time.monotonic()
    try:
        video_path = speaker_review.video(task)
        if not video_path.is_file():
            raise RenderError("Không tìm thấy tệp video gốc trên máy chủ.")

        dubbed_path = resolve_dubbed_audio_path(task, market)
        if dubbed_path is None:
            raise RenderError("Không tìm thấy tệp giọng đọc lồng tiếng của thị trường này.")

        # Phase 1 (0% -> 70%): Audio separation (3-stem GPU sidecar with automatic 2-stem fallback)
        sfx_path: Path | None = None
        three_stems: audio_separator_3stem.ThreeStemPaths | None = None
        want_3stem = str(sub_cfg.get("separationMode") or "fast_2stem") == "cinematic_3stem"
        want_deep_clean = bool(sub_cfg.get("deepClean"))
        # Deep clean only re-runs separation when the sidecar can be reached; otherwise the
        # existing (not deep-cleaned) 3-stem cache is reused as before.
        async def _render_cancelled() -> bool:
            async with local_db.LocalAsyncSessionLocal() as check_db:
                job_row = await check_db.get(RenderJob, (task_id, market_id))
            return job_row is None or job_row.state not in ("queued", "separating", "mixing")

        if want_3stem and (
            audio_separator_3stem.has_cached_3stem(task.file_name, task.resolved_output_folder_id)
            or audio_separator_3stem.is_sep3_configured()
        ):
            try:
                three_stems = await audio_separator_3stem.separate_3stem(
                    video_path=video_path,
                    file_name=task.file_name,
                    folder_name=task.resolved_output_folder_id,
                    deep_clean=want_deep_clean and audio_separator_3stem.is_sep3_configured(),
                    progress_cb=lambda p: _schedule_progress(
                        "separating",
                        "separating",
                        2 + int(p * 0.68),
                    ),
                    should_stop=_render_cancelled,
                )
                instrumental_path = three_stems.music_path
                sfx_path = three_stems.sfx_path
            except audio_separator_3stem.AudioSep3Cancelled:
                logger.info("Render cancelled during 3-stem separation: task=%s market=%s", task_id, market.code)
                return True
            except Exception as sep3_err:
                three_stems = None
                logger.warning(
                    "3-stem GPU separation unavailable for task=%s (%s); falling back to fast_2stem",
                    task_id,
                    sep3_err,
                )
                sfx_path = None

        if sfx_path is None:
            instrumental_path = await background_audio.ensure_for_render(
                task,
                video_path,
                duration_sec=duration_sec,
                progress_cb=lambda p: _schedule_progress(
                    "separating",
                    "separating",
                    2 + int(p * 0.68),
                ),
            )
        separate_s = time.monotonic() - render_started

        # Cooperative cancellation check before starting Phase 2 (FFmpeg remux/encode)
        async with local_db.LocalAsyncSessionLocal() as check_db:
            alive_job = await check_db.get(RenderJob, (task_id, market_id))
        if alive_job is None or alive_job.state not in ("queued", "separating", "mixing"):
            logger.info(
                "Render cancelled before mixing: task=%s market=%s",
                task_id,
                market.code,
            )
            return True

        # Phase 2 (70% -> 99%): Mix instrumental + dubbed voice and remux `-c:v copy`
        await _update_job_progress(
            task_id,
            market_id,
            user_id,
            state="mixing",
            progress_pct=72,
            stage="mixing",
            worker_id=active_worker_id,
        )
        output_path = resolve_render_output_path(task, market)

        pending_progress_tasks: set[asyncio.Task[None]] = set()

        def _mix_progress(p: int) -> None:
            mapped = 72 + int(p * 0.27)
            if mapped != last_emit["pct"]:
                last_emit["pct"] = mapped
                t = loop.create_task(
                    _update_job_progress(
                        task_id,
                        market_id,
                        user_id,
                        state="mixing",
                        progress_pct=mapped,
                        stage="mixing",
                        worker_id=active_worker_id,
                    )
                )
                pending_progress_tasks.add(t)
                t.add_done_callback(pending_progress_tasks.discard)

        tmp_ass_path: Path | None = None
        video_width, video_height = 1920, 1080
        burn_subtitles = bool(sub_cfg["enabled"]) and bool(sub_cues)
        needs_dimensions = burn_subtitles or str(sub_cfg["aspectPreset"]) in ASPECT_PRESET_DIMENSIONS
        if needs_dimensions:
            video_width, video_height = await probe_video_dimensions(video_path)

        if str(sub_cfg["maskMode"]) == "inpaint" and burn_subtitles:
            await _update_job_progress(
                task_id,
                market_id,
                user_id,
                state="mixing",
                progress_pct=71,
                stage="inpainting",
                worker_id=active_worker_id,
            )
        source_plan = await resolve_inpaint_plan(
            task,
            sub_cfg,
            video_path,
            source_width=video_width,
            source_height=video_height,
            burn_subtitles=burn_subtitles,
            allow_create=True,
        )
        source_plan = await resolve_dialogue_plan(source_plan, three_stems, has_background_stem=True)
        sub_cfg = source_plan.config
        render_note = mask_fallback_message(source_plan.mask_status)
        if bool(sub_cfg["enabled"]) and sub_cues:
            tmp_ass_path = output_path.with_name(
                f"{output_path.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.ass"
            )
            write_ass_subtitle_file(
                sub_cues,
                tmp_ass_path,
                video_width=video_width,
                video_height=video_height,
                subtitle_config=sub_cfg,
                market_code=market.code,
                target_language=market.target_language,
            )

        try:
            resolved_encoder = await asyncio.to_thread(
                detect_video_encoder, preferred_encoder
            )
            render_lane = (
                resource_lanes.lanes.nvenc
                if resource_lanes.is_hardware_video_encoder(resolved_encoder)
                else resource_lanes.lanes.cpu_heavy
            )
            async with render_lane.hold(label=f"render:{task_id}:{resolved_encoder}"):
                final_path = await _run_ffmpeg_remux(
                    source_plan.video_path,
                    dubbed_path,
                    instrumental_path,
                    output_path,
                    sfx_path=sfx_path,
                    duration_sec=duration_sec,
                    progress_cb=_mix_progress,
                    subtitle_ass_path=tmp_ass_path,
                    subtitle_config=sub_cfg,
                    video_width=video_width,
                    video_height=video_height,
                    preferred_encoder=preferred_encoder,
                    dialogue_path=source_plan.dialogue_path,
                    dialogue_from_residual=source_plan.dialogue_from_residual,
                )
        finally:
            if tmp_ass_path is not None:
                with suppress(OSError):
                    tmp_ass_path.unlink(missing_ok=True)
        for pt in list(pending_progress_tasks):
            if not pt.done():
                pt.cancel()
        if pending_progress_tasks:
            await asyncio.gather(*pending_progress_tasks, return_exceptions=True)
        size_bytes = final_path.stat().st_size
        await _update_job_progress(
            task_id,
            market_id,
            user_id,
            state="ready",
            progress_pct=100,
            stage="done",
            output_path=str(final_path),
            file_size=size_bytes,
            message=render_note,
            worker_id=active_worker_id,
        )
        logger.info(
            "Render completed: task=%s market=%s output=%s (%d bytes, mask=%s, dialogue=%s)",
            task_id,
            market.code,
            final_path,
            size_bytes,
            source_plan.mask_status,
            source_plan.dialogue_source,
        )
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=user_id,
            video_name=task_file_name,
            folder_name=task_folder_name,
            duration_sec=duration_sec,
            pipeline_steps=task_pipeline_steps,
            market_codes=[market.code],
            current_stage="completed",
            status="completed",
            progress_pct=100,
            clear_error=True,
            stage_timings_update={
                f"separate_s:{market.code}": round(separate_s, 2),
                f"render_s:{market.code}": round(
                    time.monotonic() - render_started - separate_s, 2
                ),
            },
        )
    except (RenderError, vocal_separator.VocalSeparationError, vocal_separator.VocalSeparationCancelled) as exc:
        logger.warning("Render failed for task=%s market=%s: %s", task_id, market_id, exc)
        await _update_job_progress(
            task_id,
            market_id,
            user_id,
            state="failed",
            progress_pct=0,
            stage="failed",
            message=str(exc)[:300],
            worker_id=active_worker_id,
        )
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=user_id,
            video_name=task_file_name,
            folder_name=task_folder_name,
            duration_sec=duration_sec,
            pipeline_steps=task_pipeline_steps,
            market_codes=[market.code],
            current_stage="render",
            status="failed",
            error_message=str(exc)[:300],
        )
    except Exception as exc:
        logger.exception("Unexpected render error for task=%s market=%s", task_id, market_id)
        await _update_job_progress(
            task_id,
            market_id,
            user_id,
            state="failed",
            progress_pct=0,
            stage="failed",
            message=f"Lỗi render video: {str(exc)[:260]}",
            worker_id=active_worker_id,
        )
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=user_id,
            video_name=task_file_name,
            folder_name=task_folder_name,
            duration_sec=duration_sec,
            pipeline_steps=task_pipeline_steps,
            market_codes=[market.code],
            current_stage="render",
            status="failed",
            error_message=f"Lỗi render video: {str(exc)[:260]}",
        )
    finally:
        hb_stop.set()
        hb_task.cancel()
        with suppress(asyncio.CancelledError):
            await hb_task
    return True
