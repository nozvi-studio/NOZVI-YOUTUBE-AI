"""Best-effort cloud job execution tracker writing lightweight summaries to Supabase `public.job_runs`."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import logging
import socket
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import database
from backend.app.models.job_run import JobRun
from backend.app.models.profile import Profile
from backend.app.modules.speakers import speaker_review

logger = logging.getLogger(__name__)

_VALID_STATUSES: frozenset[str] = frozenset({"running", "completed", "failed", "cancelled"})


def _hostname() -> str:
    try:
        return (socket.gethostname() or "local-machine")[:255]
    except Exception:
        return "local-machine"


async def record_job_run_milestone(
    *,
    task_id: UUID,
    video_name: str,
    user_id: UUID | None = None,
    actor_email: str | None = None,
    folder_name: str | None = None,
    duration_sec: float | None = None,
    market_codes: list[str] | None = None,
    pipeline_steps: list[str] | None = None,
    current_stage: str | None = None,
    status: str | None = None,
    progress_pct: int | None = None,
    elapsed_sec: float | None = None,
    delta_cost_usd: float | Decimal | None = None,
    error_message: str | None = None,
    clear_error: bool = False,
    stage_timings_update: dict[str, Any] | None = None,
    session_factory: Any = None,
) -> bool:
    """Upsert a lightweight execution summary row in Supabase `public.job_runs`.

    Always best-effort: never raises to callers so local media processing is never
    interrupted by cloud DB hiccups.
    """
    factory = session_factory if session_factory is not None else database.AsyncSessionLocal
    now = datetime.now(timezone.utc)
    try:
        async with factory() as db:
            row = await db.get(JobRun, task_id)
            resolved_email = (actor_email or "").strip() or None
            if resolved_email is None and user_id is not None and (row is None or not row.actor_email):
                prof = await db.get(Profile, user_id)
                if prof is not None:
                    resolved_email = prof.email

            norm_status = status if status in _VALID_STATUSES else None
            if row is None:
                init_cost = (
                    Decimal(str(round(float(delta_cost_usd), 6)))
                    if delta_cost_usd is not None
                    else Decimal("0")
                )
                row = JobRun(
                    id=task_id,
                    user_id=user_id,
                    actor_email=resolved_email,
                    machine_name=_hostname(),
                    volume=speaker_review.volume_id(),
                    video_name=(video_name or "video")[:512],
                    folder_name=folder_name,
                    duration_sec=duration_sec,
                    market_codes=list(market_codes or []),
                    pipeline_steps=list(pipeline_steps or []),
                    current_stage=(current_stage or "queued")[:64],
                    status=norm_status or "running",
                    progress_pct=max(0, min(100, int(progress_pct or 0))),
                    elapsed_sec=elapsed_sec,
                    cost_usd=init_cost,
                    error_message=None if clear_error else (error_message[:500] if error_message else None),
                    stage_timings=dict(stage_timings_update) if stage_timings_update else None,
                    started_at=now,
                    updated_at=now,
                    finished_at=now if (norm_status in {"completed", "failed", "cancelled"}) else None,
                )
                db.add(row)
            else:
                if user_id is not None and row.user_id is None:
                    row.user_id = user_id
                if resolved_email and not row.actor_email:
                    row.actor_email = resolved_email
                if video_name:
                    row.video_name = video_name[:512]
                if folder_name:
                    row.folder_name = folder_name
                if duration_sec is not None and duration_sec > 0:
                    row.duration_sec = float(duration_sec)
                if market_codes:
                    merged_codes = list(dict.fromkeys([*(row.market_codes or []), *market_codes]))
                    row.market_codes = merged_codes
                if pipeline_steps:
                    row.pipeline_steps = list(pipeline_steps)
                if current_stage:
                    row.current_stage = current_stage[:64]
                if norm_status is not None:
                    row.status = norm_status
                    if norm_status in {"completed", "failed", "cancelled"}:
                        row.finished_at = now
                    elif norm_status == "running":
                        row.finished_at = None
                if progress_pct is not None:
                    row.progress_pct = max(0, min(100, int(progress_pct)))
                if elapsed_sec is not None:
                    row.elapsed_sec = round(float(elapsed_sec), 2)
                elif row.started_at is not None and norm_status in {"completed", "failed", "cancelled"}:
                    started = row.started_at
                    if started.tzinfo is None:
                        started = started.replace(tzinfo=timezone.utc)
                    row.elapsed_sec = round(max(0.0, (now - started).total_seconds()), 2)
                if delta_cost_usd is not None:
                    prev_cost = Decimal(str(row.cost_usd or 0))
                    row.cost_usd = prev_cost + Decimal(str(round(float(delta_cost_usd), 6)))
                if clear_error:
                    row.error_message = None
                elif error_message is not None:
                    row.error_message = error_message[:500]
                if stage_timings_update:
                    merged_timings = dict(row.stage_timings or {})
                    merged_timings.update(stage_timings_update)
                    row.stage_timings = merged_timings
                row.machine_name = row.machine_name or _hostname()
                row.volume = row.volume or speaker_review.volume_id()
                row.updated_at = now

            await db.commit()
            return True
    except Exception as exc:
        logger.debug("Best-effort job_runs sync skipped for task %s: %s", task_id, exc)
        return False


def serialize_job_run(row: JobRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "userId": str(row.user_id) if row.user_id else None,
        "actorEmail": row.actor_email,
        "machineName": row.machine_name,
        "volume": row.volume,
        "videoName": row.video_name,
        "folderName": row.folder_name,
        "durationSec": row.duration_sec,
        "marketCodes": list(row.market_codes or []),
        "pipelineSteps": list(row.pipeline_steps or []),
        "currentStage": row.current_stage,
        "status": row.status,
        "progressPct": int(row.progress_pct or 0),
        "elapsedSec": row.elapsed_sec,
        "costUsd": float(row.cost_usd or 0),
        "errorMessage": row.error_message,
        "stageTimings": dict(row.stage_timings) if isinstance(row.stage_timings, dict) else None,
        "startedAt": row.started_at.isoformat() if row.started_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
        "finishedAt": row.finished_at.isoformat() if row.finished_at else None,
    }


async def list_job_runs(
    db: AsyncSession,
    *,
    user_id: UUID,
    is_admin: bool = False,
    status: str | None = None,
    machine_name: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Query paginated cloud job execution records for monitoring."""
    filters = []
    if not is_admin:
        filters.append(JobRun.user_id == user_id)
    if status and status in _VALID_STATUSES:
        filters.append(JobRun.status == status)
    if machine_name and machine_name.strip():
        filters.append(JobRun.machine_name == machine_name.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                JobRun.video_name.ilike(pattern),
                JobRun.actor_email.ilike(pattern),
                JobRun.machine_name.ilike(pattern),
            )
        )

    count_stmt = select(func.count(JobRun.id))
    query_stmt = select(JobRun)
    if filters:
        count_stmt = count_stmt.where(*filters)
        query_stmt = query_stmt.where(*filters)

    total = int((await db.execute(count_stmt)).scalar() or 0)
    rows = list(
        (
            await db.execute(
                query_stmt.order_by(JobRun.started_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [serialize_job_run(r) for r in rows], total
