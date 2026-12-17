"""Per-task run state shared by process_task and its stage helpers."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubTask
from backend.app.worker.job_queue import _heartbeat_loop
from backend.app.worker.state import TaskStageTimings


@dataclass
class TaskRunContext:
    """Mutable state of one process_task run (inputs, paths, outcome flags, timings)."""

    task_id: UUID
    worker_id: UUID
    workspace_dir: Path
    task_dir: Path
    lost_lease_event: asyncio.Event
    worker_stop_event: asyncio.Event | None
    on_download_finished: Callable[[], None] | None
    timings: TaskStageTimings
    task_started: float
    heartbeat_task: asyncio.Task[None] | None = None
    reserved_state: dict[str, bool] = field(default_factory=lambda: {"reserved": False})
    attempts: int = 1
    preserve_retry_segments: bool = False
    requeued_cleanly: bool = False
    batch_id: UUID | None = None
    source_type: str | None = None
    final_status: str | None = None


def new_task_run_context(
    task_id: UUID,
    worker_id: UUID,
    *,
    cancel_event: asyncio.Event | None,
    worker_stop_event: asyncio.Event | None,
    on_download_finished: Callable[[], None] | None,
) -> TaskRunContext:
    workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)
    task_dir = workspace_dir / "tasks" / str(task_id)
    lost_lease_event = cancel_event if cancel_event is not None else asyncio.Event()
    return TaskRunContext(
        task_id=task_id,
        worker_id=worker_id,
        workspace_dir=workspace_dir,
        task_dir=task_dir,
        lost_lease_event=lost_lease_event,
        worker_stop_event=worker_stop_event,
        on_download_finished=on_download_finished,
        timings=TaskStageTimings(),
        task_started=time.monotonic(),
    )


def _to_utc_datetime(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _compute_queued_wait_seconds(task: DubTask, ref_now: datetime) -> float:
    start_dt = getattr(task, "next_run_at", None) or getattr(task, "created_at", None)
    if start_dt is None:
        return 0.0
    end_dt = getattr(task, "locked_at", None) or ref_now
    return max(0.0, (_to_utc_datetime(end_dt) - _to_utc_datetime(start_dt)).total_seconds())


async def load_owned_task(db: AsyncSession, ctx: TaskRunContext) -> DubTask | None:
    """Load the claimed task; return None (after commit) unless this worker still owns it."""
    stmt = select(DubTask).where(DubTask.id == ctx.task_id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if (
        task is None
        or task.status == "cancelled"
        or task.locked_by != ctx.worker_id
        or ctx.lost_lease_event.is_set()
    ):
        await db.commit()
        return None

    ctx.batch_id = task.batch_id
    ctx.source_type = task.source_type
    ctx.attempts = int(task.attempts or 1)
    ctx.timings.queued_wait_s = _compute_queued_wait_seconds(
        task, datetime.now(timezone.utc)
    )
    ctx.task_started = time.monotonic()
    await db.commit()
    return task


def start_heartbeat(ctx: TaskRunContext, task: DubTask) -> asyncio.Event:
    """Start the lease heartbeat task; return the event that stops it."""
    heartbeat_stop_event = asyncio.Event()
    ctx.heartbeat_task = asyncio.create_task(
        _heartbeat_loop(
            task_id=task.id,
            worker_id=ctx.worker_id,
            attempts=ctx.attempts,
            interval_sec=config_module.settings.WORKER_HEARTBEAT_SEC,
            lost_lease_event=ctx.lost_lease_event,
            stop_event=heartbeat_stop_event,
        )
    )
    return heartbeat_stop_event
