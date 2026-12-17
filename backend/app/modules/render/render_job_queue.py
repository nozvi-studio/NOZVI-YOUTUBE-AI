"""RenderJob queue: enqueue, lease reclaim/requeue, heartbeat and progress updates."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core import local_db
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import batch_state
from backend.app.modules.speakers import speaker_review
from backend.app.modules.render.render_config import normalize_subtitle_config

logger = logging.getLogger(__name__)


async def enqueue_render_job(
    db: AsyncSession,
    *,
    task: DubTask,
    market: Market,
    force: bool = False,
    subtitle_config: dict[str, object] | None = None,
) -> RenderJob:
    """Create or reset a RenderJob to `queued` and notify SSE."""
    existing = await db.get(RenderJob, (task.id, market.id))
    now = datetime.now(timezone.utc)
    normalized_sub_cfg = (
        normalize_subtitle_config(subtitle_config)
        if subtitle_config is not None
        else None
    )
    local_volume = speaker_review.volume_id(create=True)
    if existing is not None:
        if existing.state in {"queued", "separating", "mixing"} and not force:
            return existing
        existing.state = "queued"
        existing.progress_pct = 0
        existing.stage = "queued"
        existing.message = None
        existing.volume = local_volume
        existing.locked_by = None
        existing.locked_at = None
        if normalized_sub_cfg is not None:
            existing.subtitle_config = normalized_sub_cfg
        existing.updated_at = now
        job = existing
    else:
        initial_sub_cfg = (
            normalized_sub_cfg
            if normalized_sub_cfg is not None
            else normalize_subtitle_config(None)
        )
        stmt = local_db.build_upsert_stmt(
            db,
            RenderJob,
            values={
                "task_id": task.id,
                "market_id": market.id,
                "state": "queued",
                "progress_pct": 0,
                "stage": "queued",
                "output_path": None,
                "file_size": None,
                "message": None,
                "subtitle_config": initial_sub_cfg,
                "volume": local_volume,
                "created_at": now,
                "updated_at": now,
            },
            index_elements=["task_id", "market_id"],
            set_={
                "state": "queued",
                "progress_pct": 0,
                "stage": "queued",
                "message": None,
                "subtitle_config": initial_sub_cfg,
                "volume": local_volume,
                "updated_at": now,
            },
        )
        await db.execute(stmt)
        job = await db.get(RenderJob, (task.id, market.id))
        assert job is not None

    await batch_state.emit_render_update(
        db,
        user_id=task.user_id,
        task_id=task.id,
        market_id=market.id,
        state=job.state,
        progress_pct=job.progress_pct,
        stage=job.stage,
        output_path=job.output_path,
        file_size=job.file_size,
        message=job.message,
    )
    return job


async def enqueue_render_if_enabled(
    db: AsyncSession,
    *,
    task_id: UUID,
    market_id: UUID,
) -> bool:
    """Auto-chain Step 3 -> Step 4 when `tts` or `render` is enabled in task.pipeline_steps."""
    task = await db.get(DubTask, task_id)
    if local_db.is_sqlite_session(db):
        async with AsyncSessionLocal() as cloud_db:
            market = await cloud_db.get(Market, market_id)
    else:
        market = await db.get(Market, market_id)
    if task is None or market is None:
        return False
    steps = [str(s).strip().lower() for s in (task.pipeline_steps or [])]
    if "render" not in steps and "tts" not in steps:
        return False
    await enqueue_render_job(db, task=task, market=market, force=False)
    return True


async def reclaim_expired_leases(lease_timeout_sec: int | None = None) -> int:
    """Return render jobs whose worker lease has expired back to queued (multi-worker safe)."""
    timeout = max(
        30,
        int(
            lease_timeout_sec
            if lease_timeout_sec is not None
            else getattr(settings, "WORKER_LEASE_TIMEOUT_SEC", 90)
        ),
    )
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout)
    local_volume = speaker_review.volume_id()
    conditions = [
        RenderJob.state.in_(("separating", "mixing")),
        or_(RenderJob.locked_at.is_(None), RenderJob.locked_at < cutoff),
    ]
    if local_volume:
        conditions.append(or_(RenderJob.volume.is_(None), RenderJob.volume == local_volume))
    async with local_db.LocalAsyncSessionLocal() as db:
        result = await db.execute(
            update(RenderJob)
            .where(*conditions)
            .values(
                state="queued",
                progress_pct=0,
                stage="queued",
                message=None,
                locked_by=None,
                locked_at=None,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(RenderJob.task_id)
        )
        count = len(result.all())
        if count:
            await db.commit()
            logger.info("Reclaimed %d expired render job(s) back to queued", count)
        return count


async def reclaim_interrupted_jobs(lease_timeout_sec: int | None = None) -> int:
    """Backward-compatible wrapper that reclaims only expired render leases."""
    return await reclaim_expired_leases(lease_timeout_sec=lease_timeout_sec)


async def requeue_owned_jobs(worker_id: UUID) -> int:
    """On graceful shutdown, return active render jobs owned by this worker back to queued."""
    async with local_db.LocalAsyncSessionLocal() as db:
        result = await db.execute(
            update(RenderJob)
            .where(
                RenderJob.locked_by == worker_id,
                RenderJob.state.in_(("separating", "mixing")),
            )
            .values(
                state="queued",
                progress_pct=0,
                stage="queued",
                message=None,
                locked_by=None,
                locked_at=None,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(RenderJob.task_id)
        )
        count = len(result.all())
        if count:
            await db.commit()
            logger.info(
                "Requeued %d render job(s) owned by worker=%s on shutdown",
                count,
                worker_id,
            )
        return count


async def _renew_render_lease(
    task_id: UUID,
    market_id: UUID,
    worker_id: UUID,
) -> bool:
    async with local_db.LocalAsyncSessionLocal() as db:
        result = await db.execute(
            update(RenderJob)
            .where(
                RenderJob.task_id == task_id,
                RenderJob.market_id == market_id,
                RenderJob.locked_by == worker_id,
                RenderJob.state.in_(("separating", "mixing")),
            )
            .values(locked_at=datetime.now(timezone.utc))
            .returning(RenderJob.task_id)
        )
        ok = result.first() is not None
        if ok:
            await db.commit()
        return ok


async def _render_heartbeat_loop(
    task_id: UUID,
    market_id: UUID,
    worker_id: UUID,
    stop_event: asyncio.Event,
) -> None:
    interval = max(5, int(getattr(settings, "WORKER_HEARTBEAT_SEC", 30)))
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            pass
        try:
            ok = await _renew_render_lease(task_id, market_id, worker_id)
            if not ok:
                return
        except Exception as exc:
            logger.warning(
                "Render heartbeat failed for task=%s market=%s: %s",
                task_id,
                market_id,
                exc,
            )


async def _update_job_progress(
    task_id: UUID,
    market_id: UUID,
    user_id: UUID,
    *,
    state: str,
    progress_pct: int,
    stage: str,
    output_path: str | None = None,
    file_size: int | None = None,
    message: str | None = None,
    worker_id: UUID | None = None,
) -> None:
    async with local_db.LocalAsyncSessionLocal() as db:
        job = await db.get(RenderJob, (task_id, market_id))
        if job is None:
            return
        if worker_id is not None and job.locked_by is not None and job.locked_by != worker_id:
            return
        # Never allow a late in-flight progress update to overwrite a terminal state
        if state in {"separating", "mixing"} and job.state in {"ready", "failed"}:
            return
        now = datetime.now(timezone.utc)
        job.state = state
        job.progress_pct = max(0, min(100, int(progress_pct)))
        job.stage = stage
        if output_path is not None:
            job.output_path = output_path
        if file_size is not None:
            job.file_size = file_size
        job.message = message
        job.updated_at = now
        if state in {"ready", "failed"}:
            job.locked_by = None
            job.locked_at = None
        elif worker_id is not None:
            job.locked_by = worker_id
            job.locked_at = now
        await batch_state.emit_render_update(
            db,
            user_id=user_id,
            task_id=task_id,
            market_id=market_id,
            state=job.state,
            progress_pct=job.progress_pct,
            stage=job.stage,
            output_path=job.output_path,
            file_size=job.file_size,
            message=job.message,
        )
        if state in {"ready", "failed"}:
            try:
                from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log

                await safe_record_event_log(
                    db,
                    level="success" if state == "ready" else "error",
                    event_type="render_completed" if state == "ready" else "render_failed",
                    message=(
                        f"Hoàn tất render video ({round((file_size or 0) / (1024 * 1024), 1)} MB)"
                        if state == "ready"
                        else f"Lỗi render video: {message or 'không xác định'}"
                    ),
                    task_id=task_id,
                    actor_id=user_id,
                    metadata={
                        "marketId": str(market_id),
                        "fileSize": file_size,
                        "outputPath": output_path,
                    },
                )
            except Exception:
                pass
        await db.commit()
