"""Step 2 translation run state: pause/active keys, per-market DB status, DB write retry."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Awaitable, Callable, TypeVar
from uuid import UUID

from sqlalchemy import func, select, update

from backend.app.core import local_db
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import batch_state

logger = logging.getLogger(__name__)


class TranslationPausedError(RuntimeError):
    """Raised cooperatively when translation is paused by the user unticking the step."""


# The episode waits for the character table of its film. Not running: it can be deleted, and a
# restart does not interrupt it.
WAITING_NAMES = "waiting_names"

_ACTIVE_TRANSLATION_KEYS: set[tuple[UUID, UUID]] = set()
_PAUSED_TRANSLATION_KEYS: set[tuple[UUID, UUID]] = set()


def request_pause_translation(task_id: UUID, market_id: UUID | None = None) -> None:
    """Signal an in-flight translation task (one market or all markets) to pause cooperatively."""
    if market_id is not None:
        _PAUSED_TRANSLATION_KEYS.add((task_id, market_id))
        return
    # Pause all currently active markets for this task
    for tid, mid in list(_ACTIVE_TRANSLATION_KEYS):
        if tid == task_id:
            _PAUSED_TRANSLATION_KEYS.add((tid, mid))


def is_translation_active(task_id: UUID, market_id: UUID | None = None) -> bool:
    """Return True if a translation coroutine is currently running in-process for task_id (and optional market_id)."""
    if market_id is not None:
        return (task_id, market_id) in _ACTIVE_TRANSLATION_KEYS
    return any(tid == task_id for tid, _mid in _ACTIVE_TRANSLATION_KEYS)


def _derive_aggregate_translation_state(
    target_market_ids: list[str],
    market_translations: dict,
) -> tuple[str, int, str | None, str | None]:
    """Compute scalar DubTask.translate_* summary fields from per-market translation map."""
    keys = [str(m) for m in target_market_ids if m] or list(market_translations.keys())
    if not keys:
        return "idle", 0, None, None
    entries = [market_translations.get(k) or {} for k in keys]
    statuses = [str(e.get("status") or "idle") for e in entries]
    pcts = [int(e.get("progressPct") or 0) for e in entries]
    avg_pct = round(sum(pcts) / len(pcts)) if pcts else 0
    last_path = next(
        (str(e["translatedSrtPath"]) for e in reversed(entries) if e.get("translatedSrtPath")),
        None,
    )
    first_err = next(
        (str(e["errorMessage"]) for e in entries if e.get("errorMessage")),
        None,
    )
    if any(s == "translating" for s in statuses):
        return "translating", max(5, min(95, avg_pct)), last_path, None
    if any(s == "queued" for s in statuses):
        return "queued", avg_pct, last_path, None
    if any(s == WAITING_NAMES for s in statuses):
        return WAITING_NAMES, avg_pct, last_path, None
    if all(s == "completed" for s in statuses):
        return "completed", 100, last_path, None
    if any(s == "failed" for s in statuses):
        return "failed", avg_pct, last_path, first_err
    return "idle", avg_pct, last_path, first_err


async def _update_task_market_translation(
    task_id: UUID,
    market_id: UUID,
    *,
    status: str,
    progress_pct: int | None = None,
    translated_srt_path: str | None = None,
    error_message: str | None = None,
    clear_error: bool = False,
) -> DubTask | None:
    """Atomically update one market's translation entry on DubTask and emit SSE task_update."""
    async with local_db.LocalAsyncSessionLocal() as db:
        await local_db.begin_write(db)
        stmt = local_db.with_for_update_safe(
            select(DubTask).where(DubTask.id == task_id),
            db,
        )
        task = (await db.execute(stmt)).scalar_one_or_none()
        if task is None:
            return None
        now_iso = datetime.now(timezone.utc).isoformat()
        mt = dict(task.market_translations or {})
        mkey = str(market_id)
        prev = dict(mt.get(mkey) or {})
        prev["status"] = status
        if progress_pct is not None:
            prev["progressPct"] = int(progress_pct)
        if translated_srt_path is not None:
            prev["translatedSrtPath"] = translated_srt_path
        if clear_error:
            prev["errorMessage"] = None
        elif error_message is not None:
            prev["errorMessage"] = error_message[:500]
        prev["updatedAt"] = now_iso
        mt[mkey] = prev
        task.market_translations = mt

        target_ids = list(task.target_market_ids or [])
        if not target_ids and task.target_market_id is not None:
            target_ids = [str(task.target_market_id)]
        agg_status, agg_pct, agg_path, agg_err = _derive_aggregate_translation_state(
            target_ids, mt
        )
        task.translate_status = agg_status
        task.translate_progress_pct = agg_pct
        if agg_path is not None:
            task.translated_srt_path = agg_path
        task.translate_error_message = agg_err
        task.updated_at = datetime.now(timezone.utc)
        await batch_state.emit_task_update(db, task)
        await db.commit()
        return task


def _market_status(market_id: UUID):
    return func.json_extract(DubTask.market_translations, f'$."{market_id}".status')


async def has_market_status(task_id: UUID, market_id: UUID, status: str) -> bool:
    async with local_db.LocalAsyncSessionLocal() as db:
        found = await db.execute(
            select(DubTask.id).where(DubTask.id == task_id, _market_status(market_id) == status)
        )
        return found.first() is not None


async def move_market_status(task_id: UUID, market_id: UUID, old: str, new: str) -> bool:
    """Change one market's status only while it is still `old`.

    One statement, so that of two processes only one wins, and a stopped video stays stopped.
    """
    async with local_db.LocalAsyncSessionLocal() as db:
        moved = await db.execute(
            update(DubTask)
            .where(DubTask.id == task_id, _market_status(market_id) == old)
            .values(
                market_translations=func.json_set(
                    DubTask.market_translations,
                    f'$."{market_id}".status', new,
                    f'$."{market_id}".progressPct', 0,
                    f'$."{market_id}".updatedAt', datetime.now(timezone.utc).isoformat(),
                )
            )
            .execution_options(synchronize_session=False)
        )
        if moved.rowcount != 1:
            await db.rollback()
            return False
        task = (await db.execute(select(DubTask).where(DubTask.id == task_id))).scalar_one()
        targets = list(task.target_market_ids or []) or [str(task.target_market_id or market_id)]
        task.translate_status, task.translate_progress_pct, _path, task.translate_error_message = (
            _derive_aggregate_translation_state(targets, task.market_translations)
        )
        task.updated_at = datetime.now(timezone.utc)
        await batch_state.emit_task_update(db, task)
        await db.commit()
        return True


async def recover_orphaned_translations() -> int:
    """Mark any stale queued/translating tasks as failed on backend startup so they never stay stuck.

    Episodes of a film that only stood in line wait again; `resume_all_waiting` starts them.
    """
    async with local_db.LocalAsyncSessionLocal() as db:
        await local_db.begin_write(db)
        stmt = select(DubTask).where(
            DubTask.translate_status.in_(("queued", "translating"))
        )
        rows = list((await db.execute(stmt)).scalars().all())
        recovered = 0
        now = datetime.now(timezone.utc)
        for task in rows:
            if is_translation_active(task.id):
                continue
            mt = dict(task.market_translations or {})
            for mkey, entry in list(mt.items()):
                if task.film_id is not None and isinstance(entry, dict) and entry.get("status") == "queued":
                    mt[mkey] = {**entry, "status": WAITING_NAMES, "updatedAt": now.isoformat()}
                elif isinstance(entry, dict) and entry.get("status") in ("queued", "translating"):
                    mt[mkey] = {
                        **entry,
                        "status": "failed",
                        "errorMessage": "Tiến trình dịch bị gián đoạn do máy chủ khởi động lại. Vui lòng bấm Dịch lại.",
                        "updatedAt": now.isoformat(),
                    }
            task.market_translations = mt
            task.translate_status = "failed"
            task.translate_error_message = (
                "Tiến trình dịch bị gián đoạn do máy chủ khởi động lại. Vui lòng bấm Dịch lại."
            )
            targets = list(task.target_market_ids or []) or [str(task.target_market_id)]
            if _derive_aggregate_translation_state(targets, mt)[0] == WAITING_NAMES:
                task.translate_status, task.translate_error_message = WAITING_NAMES, None
            task.updated_at = now
            await batch_state.emit_task_update(db, task)
            recovered += 1
        if recovered > 0:
            await db.commit()
            logger.info(
                "Recovered %d orphaned Step 2 translation task(s) on startup.",
                recovered,
            )
        return recovered


_DB_WRITE_RETRY_ATTEMPTS = 3
_DB_WRITE_RETRY_BASE_SEC = 0.75
_T = TypeVar("_T")


async def _retry_db_write(
    label: str,
    op: Callable[[], Awaitable[_T]],
    *,
    attempts: int = _DB_WRITE_RETRY_ATTEMPTS,
) -> _T:
    """Retry short-lived DB writes against transient pool exhaustion/timeouts."""
    last_exc: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            return await op()
        except Exception as exc:
            last_exc = exc
            if attempt >= attempts:
                raise
            logger.warning(
                "Transient DB error during %s (attempt %d/%d): %s",
                label,
                attempt,
                attempts,
                exc,
            )
            await asyncio.sleep(_DB_WRITE_RETRY_BASE_SEC * attempt)
    assert last_exc is not None
    raise last_exc
