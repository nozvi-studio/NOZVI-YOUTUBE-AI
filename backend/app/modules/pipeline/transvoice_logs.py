from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.transvoice import TransvoiceEventLog

logger = logging.getLogger(__name__)
VALID_LOG_LEVELS = frozenset({"info", "warning", "error", "success"})


async def record_event_log(
    db: AsyncSession,
    *,
    level: str,
    event_type: str,
    message: str,
    task_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> TransvoiceEventLog:
    """Append a TransVoice lifecycle event into public.transvoice_event_logs."""
    clean_level = (level or "info").strip().lower()
    if clean_level not in VALID_LOG_LEVELS:
        clean_level = "info"

    entry = TransvoiceEventLog(
        id=uuid.uuid4(),
        task_id=task_id,
        actor_id=actor_id,
        level=clean_level,
        event_type=(event_type or "system").strip(),
        message=(message or "").strip(),
        metadata_json=metadata,
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    await db.flush()
    try:
        from backend.app.shared import sse_hub

        await sse_hub.emit_pg_notify(
            db,
            {
                "event": "log_update",
                "type": "log_update",
                "logId": str(entry.id),
                "userId": str(actor_id) if actor_id is not None else None,
                "taskId": str(task_id) if task_id is not None else None,
                "level": entry.level,
                "eventType": entry.event_type,
                "updatedAt": entry.created_at.isoformat(),
            },
        )
    except Exception:
        pass
    return entry


async def safe_record_event_log(
    db: AsyncSession,
    *,
    level: str,
    event_type: str,
    message: str,
    task_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> TransvoiceEventLog | None:
    """Best-effort event log write; auto-routes to Supabase Cloud when `db` is local SQLite."""
    try:
        from backend.app.core import database as cloud_database, local_db

        if local_db.is_sqlite_session(db):
            async with cloud_database.AsyncSessionLocal() as cloud_db:
                entry = await record_event_log(
                    cloud_db,
                    level=level,
                    event_type=event_type,
                    message=message,
                    task_id=task_id,
                    actor_id=actor_id,
                    metadata=metadata,
                )
                await cloud_db.commit()
                return entry

        begin_nested = getattr(db, "begin_nested", None)
        if callable(begin_nested):
            async with begin_nested():
                return await record_event_log(
                    db,
                    level=level,
                    event_type=event_type,
                    message=message,
                    task_id=task_id,
                    actor_id=actor_id,
                    metadata=metadata,
                )
        return await record_event_log(
            db,
            level=level,
            event_type=event_type,
            message=message,
            task_id=task_id,
            actor_id=actor_id,
            metadata=metadata,
        )
    except Exception as err:
        logger.debug("Skipping TransVoice event log (%s): %s", event_type, err)
        return None
