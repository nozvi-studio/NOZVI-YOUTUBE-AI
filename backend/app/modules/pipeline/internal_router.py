"""Internal loopback-only endpoint allowing the local media-worker to push SSE events."""

from __future__ import annotations

import hmac
from fastapi import APIRouter, HTTPException, Request

from backend.app.core.config import settings
from backend.app.shared.sse_hub import notification_hub

router = APIRouter()

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


@router.post("/sse-push", include_in_schema=False)
async def push_local_sse_event(request: Request) -> dict[str, bool]:
    client_host = (request.client.host if request.client else "").strip().lower()
    if client_host not in _LOOPBACK_HOSTS:
        raise HTTPException(status_code=403, detail="Forbidden")

    expected = settings.LOCAL_SSE_PUSH_TOKEN
    provided = request.headers.get("x-nozvi-internal-token", "")
    if not expected or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")

    raw_bytes = await request.body()
    if raw_bytes:
        notification_hub.dispatch_raw_payload(raw_bytes.decode("utf-8", errors="ignore"))
    return {"ok": True}
