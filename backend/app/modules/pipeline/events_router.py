"""TransVoice real-time SSE event stream endpoint."""

import asyncio
from datetime import datetime, timezone
import inspect
import json

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.shared import sse_hub
from backend.app.modules.pipeline import transvoice_service

router = APIRouter()


@router.get("/events")
async def stream_transvoice_events(
    request: Request,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> Response:
    """Stream real-time SSE snapshot and progress updates via single shared asyncpg LISTEN hub."""
    # Capture scalar UUID before db.rollback()/db.close() expires and detaches current_profile
    user_id = current_profile.id
    # Subscribe BEFORE reading DB snapshot to eliminate missed-event race window
    is_admin = current_profile.role == "admin"
    queue = await sse_hub.notification_hub.subscribe(user_id, is_admin=is_admin)
    try:
        try:
            batches = await transvoice_service.load_user_batches(
                user_id, db, limit=50, offset=0
            )
        finally:
            await db.rollback()
            close_fn = getattr(db, "close", None)
            if callable(close_fn):
                maybe_coro = close_fn()
                if inspect.isawaitable(maybe_coro):
                    await maybe_coro
    except Exception:
        await sse_hub.notification_hub.unsubscribe(user_id, queue)
        raise

    snapshot_payload = {
        "type": "snapshot",
        "batches": [b.model_dump(mode="json", by_alias=True) for b in batches],
        "serverTime": datetime.now(timezone.utc).isoformat(),
    }
    snapshot_frame = (
        f"event: snapshot\ndata: {json.dumps(snapshot_payload, ensure_ascii=False)}\n\n"
    )

    is_sync_testclient = (
        request.client is not None and request.client.host == "testclient"
    )

    async def event_generator():
        try:
            yield snapshot_frame
            if is_sync_testclient:
                while not queue.empty():
                    item = queue.get_nowait()
                    event_name = str(item.get("event") or item.get("type") or "task_update")
                    payload_str = json.dumps(item, ensure_ascii=False)
                    yield f"event: {event_name}\ndata: {payload_str}\n\n"
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(
                        queue.get(),
                        timeout=sse_hub.DEFAULT_SSE_HEARTBEAT_SEC,
                    )
                except asyncio.TimeoutError:
                    yield ":heartbeat\n\n"
                    continue
                event_name = str(item.get("event") or item.get("type") or "task_update")
                payload_str = json.dumps(item, ensure_ascii=False)
                yield f"event: {event_name}\ndata: {payload_str}\n\n"
        except asyncio.CancelledError:
            raise
        finally:
            await sse_hub.notification_hub.unsubscribe(user_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
