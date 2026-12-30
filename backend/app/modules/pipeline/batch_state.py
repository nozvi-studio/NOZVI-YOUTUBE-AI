from collections.abc import Sequence
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import local_db
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.shared import sse_hub


ACTIVE_TASK_STATUSES: tuple[str, ...] = (
    "downloading",
    "extracting",
    "transcribing",
    "uploading_output",
)


def derive_batch_status(task_statuses: Sequence[str]) -> str:
    """Single source of truth computing batch status from member task statuses."""
    if not task_statuses:
        return "queued"
    if all(s == "completed" for s in task_statuses):
        return "completed"
    if all(s == "cancelled" for s in task_statuses):
        return "cancelled"
    if all(s == "failed" for s in task_statuses):
        return "failed"
    if any(s in ACTIVE_TASK_STATUSES for s in task_statuses):
        return "processing"
    if any(s == "uploading" for s in task_statuses):
        return "uploading"
    if any(s == "queued" for s in task_statuses):
        if any(s in {"completed", "failed"} for s in task_statuses):
            return "processing"
        return "queued"
    if any(s == "failed" for s in task_statuses) and any(
        s == "completed" for s in task_statuses
    ):
        return "partial_failed"
    if any(s == "failed" for s in task_statuses):
        return "failed"
    if any(s == "completed" for s in task_statuses):
        return "completed"
    return "cancelled"


async def emit_batch_update(
    db: AsyncSession,
    *,
    user_id: UUID,
    batch_id: UUID,
    status: str,
    updated_at: datetime | None = None,
) -> None:
    """Publish batch_update SSE event via PostgreSQL pg_notify."""
    ts = updated_at or datetime.now(timezone.utc)
    await sse_hub.emit_pg_notify(
        db,
        {
            "event": "batch_update",
            "type": "batch_update",
            "userId": str(user_id),
            "batchId": str(batch_id),
            "status": status,
            "updatedAt": ts.isoformat(),
        },
    )


async def emit_task_update(db: AsyncSession, task: DubTask) -> None:
    """Publish task_update SSE event via PostgreSQL pg_notify."""
    now = task.updated_at or datetime.now(timezone.utc)
    await sse_hub.emit_pg_notify(
        db,
        {
            "event": "task_update",
            "type": "task_update",
            "userId": str(task.user_id),
            "taskId": str(task.id),
            "batchId": str(task.batch_id),
            "status": task.status,
            "progressPct": int(task.progress_pct or 0),
            "duration": task.duration,
            "outputDriveWebLink": task.output_drive_web_link,
            "targetMarketId": str(task.target_market_id) if task.target_market_id else None,
            "targetMarketIds": list(task.target_market_ids or (
                [str(task.target_market_id)] if task.target_market_id else []
            )),
            "filmId": str(film_id) if (film_id := getattr(task, "film_id", None)) else None,
            "marketTranslations": dict(task.market_translations or {}),
            "translateStatus": task.translate_status or "idle",
            "translateProgressPct": int(task.translate_progress_pct or 0),
            "translatedSrtPath": task.translated_srt_path,
            "translateErrorMessage": task.translate_error_message,
            "srtSourceEngine": getattr(task, "srt_source_engine", None),
            "errorCode": task.error_code,
            "errorMessage": task.error_message,
            "updatedAt": now.isoformat(),
        },
    )


async def emit_narration_update(
    db: AsyncSession,
    *,
    user_id: UUID,
    task_id: UUID,
    market_id: UUID,
    state: str,
    version: int,
    message: str | None = None,
    progress: dict | None = None,
    provider: str | None = None,
) -> None:
    """Publish lightweight narration_update SSE event via PostgreSQL pg_notify."""
    payload: dict = {
        "event": "narration_update",
        "type": "narration_update",
        "userId": str(user_id),
        "taskId": str(task_id),
        "marketId": str(market_id),
        "state": state,
        "version": int(version),
        "message": (message or "")[:240] if message else None,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    if provider:
        payload["provider"] = str(provider)
    if isinstance(progress, dict):
        payload["progress"] = {
            "completed": int(progress.get("completed") or 0),
            "total": int(progress.get("total") or 0),
            "percent": int(progress.get("percent") or 0),
            "stage": str(progress.get("stage") or ""),
        }
    await sse_hub.emit_pg_notify(db, payload)


async def emit_render_update(
    db: AsyncSession,
    *,
    user_id: UUID,
    task_id: UUID,
    market_id: UUID,
    state: str,
    progress_pct: int = 0,
    stage: str | None = None,
    output_path: str | None = None,
    file_size: int | None = None,
    message: str | None = None,
) -> None:
    """Publish lightweight render_update SSE event via PostgreSQL pg_notify."""
    payload: dict = {
        "event": "render_update",
        "type": "render_update",
        "userId": str(user_id),
        "taskId": str(task_id),
        "marketId": str(market_id),
        "state": state,
        "progressPct": int(progress_pct or 0),
        "stage": stage or "",
        "outputPath": output_path,
        "fileSize": int(file_size) if file_size is not None else None,
        "message": (message or "")[:240] if message else None,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    await sse_hub.emit_pg_notify(db, payload)


async def sync_batch_status_and_notify(
    db: AsyncSession,
    batch_id: UUID,
    user_id: UUID,
    *,
    scope_to_user: bool = False,
) -> str | None:
    """Recompute batch status from its tasks and emit batch_update when changed."""
    batch_stmt = select(DubBatch).where(DubBatch.id == batch_id)
    tasks_stmt = select(DubTask).where(DubTask.batch_id == batch_id)
    if scope_to_user and not local_db.is_sqlite_session(db):
        batch_stmt = batch_stmt.where(DubBatch.user_id == user_id)
        tasks_stmt = tasks_stmt.where(DubTask.user_id == user_id)

    batch = (await db.execute(batch_stmt)).scalar_one_or_none()
    if batch is None:
        return None
    batch_tasks = list((await db.execute(tasks_stmt)).scalars().all())
    next_status = derive_batch_status([t.status for t in batch_tasks])
    now = datetime.now(timezone.utc)
    if batch.status != next_status:
        batch.status = next_status
        batch.updated_at = now
        await emit_batch_update(
            db,
            user_id=user_id,
            batch_id=batch_id,
            status=next_status,
            updated_at=now,
        )
    return next_status
