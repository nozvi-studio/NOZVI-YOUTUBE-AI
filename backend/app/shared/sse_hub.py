import asyncio
from collections.abc import Callable
from contextlib import suppress
import json
import logging
import os
import socket
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

import asyncpg
import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db

logger = logging.getLogger(__name__)

DUB_PROGRESS_CHANNEL = "dub_task_progress"
DEFAULT_SSE_QUEUE_MAXSIZE = 100
DEFAULT_SSE_HEARTBEAT_SEC = 15.0
_MAX_PG_NOTIFY_BYTES = 7500


def _normalize_asyncpg_dsn(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    if cleaned.startswith("postgresql+asyncpg://"):
        cleaned = "postgresql://" + cleaned[len("postgresql+asyncpg://") :]
    elif cleaned.startswith("postgres+asyncpg://"):
        cleaned = "postgresql://" + cleaned[len("postgres+asyncpg://") :]
    elif cleaned.startswith("postgres://"):
        cleaned = "postgresql://" + cleaned[len("postgres://") :]

    parts = urlsplit(cleaned)
    if not parts.query:
        return cleaned

    pairs = parse_qsl(parts.query, keep_blank_values=True)
    has_sslmode = any(k == "sslmode" for k, _ in pairs)
    normalized_pairs: list[tuple[str, str]] = []
    for key, val in pairs:
        if key == "ssl":
            if has_sslmode:
                continue
            val_lower = val.strip().lower()
            if val_lower in {"false", "0", "disable"}:
                mapped = "disable"
            elif val_lower in {"true", "1", "require"}:
                mapped = "require"
            else:
                mapped = val
            normalized_pairs.append(("sslmode", mapped))
            has_sslmode = True
        else:
            normalized_pairs.append((key, val))

    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(normalized_pairs),
            parts.fragment,
        )
    )


def enable_tcp_keepalive(conn: Any) -> None:
    """Best-effort enable TCP keepalive on asyncpg underlying transport socket."""
    with suppress(Exception):
        transport = getattr(conn, "_transport", None)
        sock = transport.get_extra_info("socket") if transport is not None else None
        if sock is None:
            return
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)


def _is_test_runtime() -> bool:
    """Delegate to config.is_test_runtime while keeping sse_hub._is_test_runtime patchable."""
    return config_module.is_test_runtime()


async def run_asyncpg_listen_loop(
    *,
    dsn: str,
    channel: str,
    on_notify: Callable[[Any, int, str, str], None],
    application_name: str,
    stop_event: asyncio.Event | None = None,
    is_stopped: Callable[[], bool] | None = None,
    log_label: str = "LISTEN",
) -> None:
    """Maintain a dedicated asyncpg LISTEN connection with TCP keepalive and backoff."""
    def _should_stop() -> bool:
        if stop_event is not None and stop_event.is_set():
            return True
        if is_stopped is not None and is_stopped():
            return True
        return False

    backoff_sec = 1.0
    while not _should_stop():
        conn: asyncpg.Connection | None = None
        try:
            conn = await asyncpg.connect(
                dsn,
                timeout=15.0,
                command_timeout=10.0,
                server_settings={"application_name": application_name},
            )
            enable_tcp_keepalive(conn)
            await conn.add_listener(channel, on_notify)
            backoff_sec = 1.0
            while not _should_stop():
                if stop_event is not None:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=30.0)
                        break
                    except asyncio.TimeoutError:
                        pass
                else:
                    await asyncio.sleep(30.0)
                    if _should_stop():
                        break
                await conn.execute("SELECT 1", timeout=5.0)
        except asyncio.CancelledError:
            break
        except Exception as err:
            logger.warning(
                "%s connection interrupted (%s); retrying in %.1fs",
                log_label,
                type(err).__name__,
                backoff_sec,
            )
            if stop_event is not None:
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff_sec)
            else:
                await asyncio.sleep(backoff_sec)
            backoff_sec = min(backoff_sec * 2.0, 30.0)
        finally:
            if conn is not None and not conn.is_closed():
                with suppress(Exception):
                    await asyncio.wait_for(
                        conn.remove_listener(channel, on_notify),
                        timeout=2.0,
                    )
                with suppress(Exception):
                    await asyncio.wait_for(conn.close(), timeout=3.0)


class NotificationHub:
    """Single shared asyncpg LISTEN connection fanning out progress events by user_id."""

    def __init__(
        self,
        dsn: str | None = None,
        channel: str = DUB_PROGRESS_CHANNEL,
    ) -> None:
        self.dsn = dsn
        self.channel = channel
        self._subscribers: dict[UUID, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._admin_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._listen_task: asyncio.Task[None] | None = None
        self._stopped = False

    async def start(self) -> None:
        if self._listen_task is not None and not self._listen_task.done():
            return
        if self.dsn is None and _is_test_runtime():
            return
        # In local SQLite mode, SSE events arrive via direct in-process dispatch or
        # the worker's loopback HTTP push, avoiding an idle Supabase LISTEN connection.
        if self.dsn is None and local_db.is_local_sqlite_mode():
            self._stopped = False
            logger.info("NotificationHub running in local SSE bridge mode (0 cloud LISTEN connections)")
            return
        resolved_dsn = _normalize_asyncpg_dsn(
            self.dsn or config_module.settings.DATABASE_URL
        )
        if not resolved_dsn:
            return
        self._stopped = False
        self._listen_task = asyncio.create_task(self._listen_loop(resolved_dsn))

    async def stop(self) -> None:
        self._stopped = True
        task = self._listen_task
        self._listen_task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def _on_pg_notify(
        self,
        _connection: Any,
        _pid: int,
        _channel: str,
        payload: str,
    ) -> None:
        self.dispatch_raw_payload(payload)

    async def _listen_loop(self, dsn: str) -> None:
        await run_asyncpg_listen_loop(
            dsn=dsn,
            channel=self.channel,
            on_notify=self._on_pg_notify,
            application_name="nozvi-web-api-sse-hub",
            is_stopped=lambda: self._stopped,
            log_label="NotificationHub LISTEN",
        )

    async def subscribe(
        self,
        user_id: UUID,
        maxsize: int = DEFAULT_SSE_QUEUE_MAXSIZE,
        *,
        is_admin: bool = False,
    ) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        self._subscribers.setdefault(user_id, set()).add(queue)
        if is_admin:
            self._admin_subscribers.add(queue)
        return queue

    async def unsubscribe(
        self,
        user_id: UUID,
        queue: asyncio.Queue[dict[str, Any]],
    ) -> None:
        self._admin_subscribers.discard(queue)
        bucket = self._subscribers.get(user_id)
        if not bucket:
            return
        bucket.discard(queue)
        if not bucket:
            self._subscribers.pop(user_id, None)

    def dispatch_raw_payload(self, raw_payload: str) -> None:
        try:
            data = json.loads(raw_payload)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return

        target_queues: set[asyncio.Queue[dict[str, Any]]] = set()
        raw_user_id = data.get("userId") or data.get("user_id")
        if raw_user_id:
            try:
                user_uuid = UUID(str(raw_user_id))
                target_queues.update(self._subscribers.get(user_uuid, ()))
            except ValueError:
                pass
        # Admins receive live events across all users for multi-user monitoring & logs.
        # In local SQLite data-first mode, all users signed into this machine share local /data
        # and receive live progress updates for tasks running on this machine.
        event_name = str(data.get("event") or data.get("type") or "")
        if event_name in {
            "log_update",
            "task_update",
            "batch_update",
            "narration_update",
            "render_update",
            "srt_job_update",
        }:
            target_queues.update(self._admin_subscribers)
            if local_db.is_local_sqlite_mode() and event_name != "log_update":
                for qset in self._subscribers.values():
                    target_queues.update(qset)

        for queue in target_queues:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                with suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
                resync_signal = {
                    "event": "resync_required",
                    "type": "resync_required",
                    "reason": "queue_overflow",
                }
                with suppress(asyncio.QueueFull):
                    queue.put_nowait(resync_signal)


_local_sse_client: httpx.AsyncClient | None = None


async def _push_local_sse_bridge(compact_json: str) -> None:
    """Deliver a local SSE payload from in-process API or out-of-process worker."""
    notification_hub.dispatch_raw_payload(compact_json)
    if _is_test_runtime():
        return
    # Only push over loopback HTTP when running inside the separate worker process
    # (or when no local subscribers exist in this process).
    if os.getenv("NOZVI_PROCESS_ROLE", "").strip().lower() != "worker":
        return
    push_url = getattr(config_module.settings, "LOCAL_SSE_PUSH_URL", "")
    push_token = getattr(config_module.settings, "LOCAL_SSE_PUSH_TOKEN", "")
    if not push_url:
        return
    global _local_sse_client
    try:
        if _local_sse_client is None or _local_sse_client.is_closed:
            _local_sse_client = httpx.AsyncClient(timeout=httpx.Timeout(1.5, connect=0.5))
        await _local_sse_client.post(
            push_url,
            content=compact_json.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Nozvi-Internal-Token": push_token,
            },
        )
    except Exception:
        # Best-effort: UI still polls/reconciles cleanly even if API is restarting
        pass


async def emit_pg_notify(
    db: AsyncSession,
    payload: dict[str, Any],
    channel: str = DUB_PROGRESS_CHANNEL,
) -> None:
    """Publish lightweight JSON progress payload via local SSE bridge (SQLite) or pg_notify (Postgres)."""
    compact = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if len(compact.encode("utf-8")) > _MAX_PG_NOTIFY_BYTES:
        minimal = {
            "event": payload.get("event") or payload.get("type") or "resync_required",
            "type": payload.get("type") or payload.get("event") or "resync_required",
            "userId": payload.get("userId") or payload.get("user_id"),
            "batchId": payload.get("batchId"),
            "taskId": payload.get("taskId"),
            "status": payload.get("status"),
            "progressPct": payload.get("progressPct"),
            "updatedAt": payload.get("updatedAt"),
        }
        compact = json.dumps(minimal, separators=(",", ":"), ensure_ascii=False)

    if local_db.is_sqlite_session(db) or local_db.is_local_sqlite_mode():
        await _push_local_sse_bridge(compact)
        return

    await db.execute(
        sa.text("SELECT pg_notify(:channel, :payload)"),
        {"channel": channel, "payload": compact},
    )


notification_hub = NotificationHub()
