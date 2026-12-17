"""Narration job lease management: reclaim, requeue, renew and heartbeat."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from sqlalchemy import or_, select, update

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.models.narration import Narration
from backend.app.modules.speakers import speaker_review as speakers

logger = logging.getLogger(__name__)


async def reclaim_expired_leases(lease_timeout_sec: int | None = None) -> int:
    """Re-queue narration jobs whose worker lease has expired (multi-worker safe)."""
    volume = speakers.volume_id()
    if not volume:
        return 0
    timeout = max(
        30,
        int(
            lease_timeout_sec
            if lease_timeout_sec is not None
            else getattr(settings, "WORKER_LEASE_TIMEOUT_SEC", 90)
        ),
    )
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout)
    reclaimed = 0
    async with local_db.LocalAsyncSessionLocal() as db:
        stmt = local_db.with_for_update_safe(
            select(Narration).where(
                Narration.volume == volume,
                Narration.state == "running",
                or_(Narration.locked_at.is_(None), Narration.locked_at < cutoff),
            ),
            db,
            skip_locked=True,
        )
        rows = list((await db.scalars(stmt)).all())
        for row in rows:
            has_render_draft = bool(
                row.draft
                and row.draft.get("lines")
                and (row.draft.get("provider") or row.draft.get("voiceIds") or row.draft.get("refAudio"))
            )
            row.state = "queued" if has_render_draft else "preparing"
            row.version += 1
            row.message = None
            row.locked_by = None
            row.locked_at = None
            reclaimed += 1
        if reclaimed:
            await db.commit()
    return reclaimed


async def reclaim_interrupted_jobs(lease_timeout_sec: int | None = None) -> int:
    """Backward-compatible wrapper that reclaims only expired narration leases."""
    return await reclaim_expired_leases(lease_timeout_sec=lease_timeout_sec)


async def requeue_owned_jobs(worker_id: UUID) -> int:
    """On graceful shutdown, return active narration jobs owned by this worker to queued/preparing."""
    requeued = 0
    async with local_db.LocalAsyncSessionLocal() as db:
        rows = list(
            (
                await db.scalars(
                    select(Narration).where(
                        Narration.locked_by == worker_id,
                        Narration.state == "running",
                    )
                )
            ).all()
        )
        for row in rows:
            has_render_draft = bool(
                row.draft
                and row.draft.get("lines")
                and (row.draft.get("provider") or row.draft.get("voiceIds") or row.draft.get("refAudio"))
            )
            row.state = "queued" if has_render_draft else "preparing"
            row.version += 1
            row.message = None
            row.locked_by = None
            row.locked_at = None
            requeued += 1
        if requeued:
            await db.commit()
    return requeued


async def _renew_narration_lease(
    task_id: UUID,
    market_id: UUID,
    worker_id: UUID,
    claimed_version: int,
) -> bool:
    async with local_db.LocalAsyncSessionLocal() as db:
        result = await db.execute(
            update(Narration)
            .where(
                Narration.task_id == task_id,
                Narration.market_id == market_id,
                Narration.locked_by == worker_id,
                Narration.version == claimed_version,
                Narration.state == "running",
            )
            .values(locked_at=datetime.now(timezone.utc))
            .returning(Narration.task_id)
        )
        ok = result.first() is not None
        if ok:
            await db.commit()
        return ok


async def _narration_heartbeat_loop(
    task_id: UUID,
    market_id: UUID,
    worker_id: UUID,
    claimed_version: int,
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
            ok = await _renew_narration_lease(
                task_id, market_id, worker_id, claimed_version
            )
            if not ok:
                return
        except Exception as exc:
            logger.warning(
                "Narration heartbeat failed for %s/%s: %s",
                task_id,
                market_id,
                exc,
            )
