import asyncio
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import shutil
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.models.transvoice import DubTask, DubTaskChunk
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import disk_ledger
from backend.app.shared import media_processor
from backend.app.modules.speakers import speaker_review
from backend.app.worker.state import ACTIVE_TASK_STATUSES, TaskLeaseLostError

logger = logging.getLogger(__name__)


async def _fenced_update_task(
    db: AsyncSession,
    task: DubTask,
    *,
    worker_id: UUID,
    attempts: int,
    lost_lease_event: asyncio.Event,
    values: dict[str, Any],
    emit_sse: bool = True,
) -> None:
    """Atomically update DubTask guarded by (locked_by, attempts, status != cancelled)."""
    # Capture scalar UUID before db.rollback() expires ORM attributes on AsyncSession
    task_id = task.id
    now = datetime.now(timezone.utc)
    update_values = {**values, "updated_at": now}
    stmt = (
        update(DubTask)
        .where(
            DubTask.id == task_id,
            DubTask.locked_by == worker_id,
            DubTask.attempts == attempts,
            DubTask.status != "cancelled",
        )
        .values(**update_values)
    )
    result = await db.execute(stmt)
    if int(result.rowcount or 0) != 1:
        await db.rollback()
        lost_lease_event.set()
        raise TaskLeaseLostError(f"Lease lost or task cancelled: {task_id}")

    for col_name, col_val in update_values.items():
        setattr(task, col_name, col_val)

    if emit_sse:
        await batch_state.emit_task_update(db, task)
    await db.commit()


async def claim_next_task(
    db: AsyncSession,
    worker_id: UUID,
    lease_timeout_sec: int = 90,
    *,
    allow_gdrive: bool = True,
) -> DubTask | None:
    """Atomically claim next queued task (FOR UPDATE SKIP LOCKED on Postgres, CAS on SQLite)."""
    now = datetime.now(timezone.utc)
    is_sqlite = local_db.is_sqlite_session(db)
    conditions = [
        DubTask.status == "queued",
        DubTask.next_run_at <= (now if is_sqlite else func.now()),
    ]
    if not allow_gdrive:
        conditions.append(DubTask.source_type != "gdrive")
    local_volume = speaker_review.volume_id()
    if local_volume:
        conditions.append(or_(DubTask.volume.is_(None), DubTask.volume == local_volume))

    stmt = (
        select(DubTask)
        .where(*conditions)
        .order_by(DubTask.next_run_at.asc(), DubTask.created_at.asc())
        .limit(1)
    )
    stmt = local_db.with_for_update_safe(stmt, db, skip_locked=True)
    result = await db.execute(stmt)
    task = result.scalar_one_or_none()
    if task is None:
        return None

    workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)
    if media_processor.has_reusable_audio_segments(workspace_dir, task.id):
        next_status = "transcribing"
        next_pct = max(int(task.progress_pct or 0), 40)
    elif task.source_type == "gdrive":
        next_status = "downloading"
        next_pct = int(task.progress_pct or 0)
    else:
        next_status = "extracting"
        next_pct = max(int(task.progress_pct or 0), 30)

    next_attempts = int(task.attempts or 0) + 1
    if is_sqlite:
        cas = await db.execute(
            update(DubTask)
            .where(DubTask.id == task.id, DubTask.status == "queued")
            .values(
                locked_by=worker_id,
                locked_at=now,
                visibility_timeout_sec=lease_timeout_sec,
                attempts=next_attempts,
                status=next_status,
                progress_pct=next_pct,
                error_code=None,
                error_message=None,
                updated_at=now,
            )
        )
        if int(cas.rowcount or 0) != 1:
            await db.rollback()
            return None

    task.locked_by = worker_id
    task.locked_at = now
    task.visibility_timeout_sec = lease_timeout_sec
    task.attempts = next_attempts
    task.status = next_status
    task.progress_pct = next_pct
    task.error_code = None
    task.error_message = None
    task.updated_at = now

    await batch_state.sync_batch_status_and_notify(db, task.batch_id, task.user_id)
    await batch_state.emit_task_update(db, task)
    await db.commit()
    return task


async def renew_task_lease(
    db: AsyncSession,
    task_id: UUID,
    worker_id: UUID,
    attempts: int,
) -> bool:
    """Heartbeat renewal updating locked_at strictly for active non-cancelled lease owner."""
    now = datetime.now(timezone.utc)
    stmt = (
        update(DubTask)
        .where(
            DubTask.id == task_id,
            DubTask.locked_by == worker_id,
            DubTask.attempts == attempts,
            DubTask.status != "cancelled",
        )
        .values(locked_at=now, updated_at=now)
    )
    result = await db.execute(stmt)
    await db.commit()
    return int(result.rowcount or 0) == 1


async def commit_task_completion(
    db: AsyncSession,
    task_id: UUID,
    worker_id: UUID,
    attempts: int,
    output_srt_drive_file_id: str,
    output_drive_web_link: str,
) -> bool:
    """Fenced completion commit that verifies (locked_by, attempts, not cancelled) and deletes chunks."""
    now = datetime.now(timezone.utc)
    stmt = (
        update(DubTask)
        .where(
            DubTask.id == task_id,
            DubTask.locked_by == worker_id,
            DubTask.attempts == attempts,
            DubTask.status != "cancelled",
        )
        .values(
            status="completed",
            progress_pct=100,
            output_srt_drive_file_id=output_srt_drive_file_id,
            output_drive_web_link=output_drive_web_link,
            locked_by=sa.null(),
            locked_at=sa.null(),
            error_code=sa.null(),
            error_message=sa.null(),
            updated_at=now,
        )
    )
    result = await db.execute(stmt)
    if int(result.rowcount or 0) != 1:
        await db.rollback()
        return False

    await db.execute(delete(DubTaskChunk).where(DubTaskChunk.task_id == task_id))
    await db.commit()
    return True


async def reclaim_expired_leases(
    db: AsyncSession,
    workspace_dir: Path,
    *,
    in_flight_task_ids: set[UUID] | None = None,
) -> int:
    """Reclaim expired task leases without ever cancelling queued tasks."""
    now = datetime.now(timezone.utc)
    if local_db.is_sqlite_session(db):
        leased_stmt = select(DubTask).where(
            DubTask.status.in_(list(ACTIVE_TASK_STATUSES)),
            DubTask.locked_at.is_not(None),
        )
        leased_tasks = list((await db.execute(leased_stmt)).scalars().all())
        expired_tasks = []
        for candidate in leased_tasks:
            locked_ts = candidate.locked_at
            if locked_ts is None:
                continue
            if locked_ts.tzinfo is None:
                locked_ts = locked_ts.replace(tzinfo=timezone.utc)
            timeout_s = max(1, int(candidate.visibility_timeout_sec or 90))
            if (locked_ts + timedelta(seconds=timeout_s)) < now:
                expired_tasks.append(candidate)
    else:
        expired_stmt = select(DubTask).from_statement(
            sa.text(
                "SELECT * FROM public.dub_tasks "
                "WHERE status IN :active_statuses "
                "AND locked_at IS NOT NULL "
                "AND (locked_at + make_interval(secs => visibility_timeout_sec)) < now()"
            ).bindparams(
                sa.bindparam("active_statuses", value=list(ACTIVE_TASK_STATUSES), expanding=True)
            )
        )
        expired_tasks = list((await db.execute(expired_stmt)).scalars().all())
    local_volume = speaker_review.volume_id()
    if local_volume:
        expired_tasks = [
            t for t in expired_tasks if not getattr(t, "volume", None) or t.volume == local_volume
        ]

    touched_batches: dict[UUID, UUID] = {}
    exhausted_task_ids: list[UUID] = []
    for task in expired_tasks:
        attempts = int(task.attempts or 0)
        max_attempts = int(task.max_attempts or 3)
        task.locked_by = None
        task.locked_at = None
        task.updated_at = now
        if attempts < max_attempts:
            backoff_sec = min(30 * (2 ** max(0, attempts - 1)), 300)
            task.status = "queued"
            task.next_run_at = now + timedelta(seconds=backoff_sec)
        else:
            task.status = "failed"
            task.error_code = "lease_timeout"
            task.error_message = (
                "Tác vụ xử lý bị gián đoạn quá thời gian cho phép sau nhiều lần thử lại."
            )
            exhausted_task_ids.append(task.id)
        touched_batches[task.batch_id] = task.user_id
        await batch_state.emit_task_update(db, task)

    for batch_id, user_id in touched_batches.items():
        await batch_state.sync_batch_status_and_notify(db, batch_id, user_id)

    if expired_tasks:
        await db.commit()

    # Preserve scratch only for leased active tasks, in-flight tasks, or queued tasks awaiting retry within TTL
    active_stmt = select(DubTask).where(
        DubTask.status.in_((*ACTIVE_TASK_STATUSES, "queued"))
    )
    candidate_tasks = list((await db.execute(active_stmt)).scalars().all())
    await db.commit()
    ttl_hours = max(1, int(config_module.settings.TUS_UPLOAD_TTL_HOURS))
    ttl_cutoff = now - timedelta(hours=ttl_hours)

    preserved_ids: set[str] = set()
    for t in candidate_tasks:
        if t.locked_by is not None and t.status in ACTIVE_TASK_STATUSES:
            preserved_ids.add(str(t.id))
            continue
        if t.status == "queued":
            ref_ts = t.updated_at or t.created_at or now
            if ref_ts.tzinfo is None:
                ref_ts = ref_ts.replace(tzinfo=timezone.utc)
            if ref_ts >= ttl_cutoff:
                preserved_ids.add(str(t.id))
    if in_flight_task_ids:
        preserved_ids.update(str(tid) for tid in in_flight_task_ids)

    ws_resolved = workspace_dir.resolve()
    tasks_root = ws_resolved / "tasks"
    if tasks_root.is_dir():
        for entry in tasks_root.iterdir():
            if not entry.is_dir():
                continue
            if entry.name not in preserved_ids:
                resolved_entry = entry.resolve()
                if resolved_entry.is_relative_to(ws_resolved):
                    shutil.rmtree(resolved_entry, ignore_errors=True)

    for task_id in exhausted_task_ids:
        upload_file = (ws_resolved / "uploads" / f"{task_id}.mp4").resolve()
        if upload_file.is_relative_to(ws_resolved) and upload_file.is_file():
            upload_file.unlink(missing_ok=True)
        disk_ledger.shared_disk_ledger.release(task_id)

    return len(expired_tasks)


async def _heartbeat_loop(
    task_id: UUID,
    worker_id: UUID,
    attempts: int,
    interval_sec: int,
    lost_lease_event: asyncio.Event,
    stop_event: asyncio.Event | None = None,
) -> None:
    while not lost_lease_event.is_set():
        if stop_event is not None and stop_event.is_set():
            return
        if stop_event is None:
            await asyncio.sleep(max(1, interval_sec))
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=max(1, interval_sec))
                return
            except asyncio.TimeoutError:
                pass
        if stop_event is not None and stop_event.is_set():
            return
        try:
            async with local_db.LocalAsyncSessionLocal() as hb_db:
                ok = await renew_task_lease(hb_db, task_id, worker_id, attempts)
                if not ok:
                    if stop_event is not None and stop_event.is_set():
                        return
                    current_status = (
                        await hb_db.execute(
                            select(DubTask.status).where(DubTask.id == task_id)
                        )
                    ).scalar_one_or_none()
                    if current_status == "completed":
                        return
                    lost_lease_event.set()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Heartbeat renewal failed temporarily for task %s", task_id)


async def _requeue_task_for_graceful_shutdown(
    task_id: UUID,
    worker_id: UUID,
    attempts: int,
) -> bool:
    """Return an interrupted task to queued cleanly on worker shutdown without burning attempts."""
    async with local_db.LocalAsyncSessionLocal() as shutdown_db:
        stmt = select(DubTask).where(DubTask.id == task_id)
        active_task = (await shutdown_db.execute(stmt)).scalar_one_or_none()
        if (
            active_task is None
            or active_task.status in {"completed", "cancelled"}
            or active_task.locked_by != worker_id
            or int(active_task.attempts or 0) != attempts
        ):
            await shutdown_db.commit()
            return False

        now_ts = datetime.now(timezone.utc)
        active_task.status = "queued"
        active_task.locked_by = None
        active_task.locked_at = None
        active_task.attempts = max(0, int(active_task.attempts or 1) - 1)
        active_task.next_run_at = now_ts
        active_task.updated_at = now_ts
        await batch_state.sync_batch_status_and_notify(
            shutdown_db, active_task.batch_id, active_task.user_id
        )
        await batch_state.emit_task_update(shutdown_db, active_task)
        await shutdown_db.commit()
        return True
