"""List the files of one video and delete some of them.

A deleted file takes its step back to "not done", so the list never offers a file that is gone.
Deleting the whole video stays in `transvoice_service.delete_task`.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from pathlib import Path
import re
from typing import Any, Awaitable, Callable
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import database as cloud_database
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.pipeline import batch_state, local_data_scanner, transvoice_logs, transvoice_service
from backend.app.modules.translation.translation_state import _derive_aggregate_translation_state
from backend.app.schemas.transvoice import DeleteVideoFilesResponse, VideoFile, VideoFilesResponse
from backend.app.shared import market_lookup, media_processor, video_activity

logger = logging.getLogger(__name__)

_KIND_ORDER = ("source", "srt", "translation", "narration", "render", "stem", "other")
_MARKET_KINDS = {".srt": "translation", ".mp3": "narration", ".mp4": "render"}
_STEM_SUFFIXES = (".instrumental.m4a", ".music.m4a", ".sfx.m4a", ".dialogue.m4a")
_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


_Event = tuple[Callable[..., Awaitable[None]], dict[str, Any]]


@dataclass(slots=True)
class _Entry:
    path: Path
    kind: str
    code: str | None
    size: int


async def _load_markets() -> list[Market]:
    async with cloud_database.AsyncSessionLocal() as db:
        return list((await db.execute(select(Market))).scalars().all())


def _internal_dubs(task: DubTask, market_ids: list[str]) -> list[Path]:
    root = Path(config_module.settings.MEDIA_DATA_DIR) / ".narration" / str(task.id)
    return [root / f"{market_id}.mp3" for market_id in market_ids]


def _classify(name: str, stems: set[str]) -> tuple[str, str | None]:
    path, lower = Path(name), name.lower()
    ext = path.suffix.lower()
    if path.stem.lower() in stems:
        if ext in media_processor._ALLOWED_VIDEO_EXTENSIONS:
            return "source", None
        if ext == ".srt":
            return "srt", None
    if lower.endswith(_STEM_SUFFIXES):
        return "stem", None
    base, _, code = path.stem.rpartition(".")
    if ext in _MARKET_KINDS and base.lower() in stems and _CODE_RE.match(code):
        return _MARKET_KINDS[ext], code.upper()
    return "other", None


def _scan(folder: Path, file_name: str) -> list[_Entry]:
    if not folder.is_dir():
        return []
    # Most files use the cleaned-up name, exported narrations the name as uploaded.
    stems = {Path(file_name).stem.lower(), media_processor.sanitize_output_basename(file_name).lower()}
    entries: list[_Entry] = []
    for path in folder.iterdir():
        if local_data_scanner._is_temp_or_hidden(path.name) or path.is_symlink() or not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        kind, code = _classify(path.name, stems)
        entries.append(_Entry(path, kind, code, size))
    entries.sort(key=lambda e: (_KIND_ORDER.index(e.kind), e.path.name.lower()))
    return entries


def _market_ids_by_code(markets: list[Market]) -> dict[str, list[str]]:
    """Every id a code's rows may sit under: the market in use first, then its merged copies."""
    replaced = market_lookup.replaced_market_ids(markets)
    return {
        local_data_scanner._normalize_market_code(code): [
            str(market.id), *(old for old, new in replaced.items() if new == str(market.id))
        ]
        for code, market in market_lookup.canonical_markets(markets).items()
    }


async def list_task_files(user_id: UUID, task_id: UUID, db: AsyncSession) -> VideoFilesResponse:
    task = await transvoice_service._find_owned_task(user_id, task_id, db)
    entries = await asyncio.to_thread(_scan, transvoice_service.video_dir(task), task.file_name)
    ids_by_code: dict[str, list[str]] = {}
    if any(e.kind == "narration" for e in entries):
        try:
            ids_by_code = _market_ids_by_code(await _load_markets())
        except Exception as exc:  # The list is still useful without the internal copies' size.
            logger.debug("Market lookup for the file list skipped: %s", exc)
    files = []
    for entry in entries:
        size = entry.size
        if entry.kind == "narration":
            size += sum(
                p.stat().st_size for p in _internal_dubs(task, ids_by_code.get(entry.code or "", [])) if p.is_file()
            )
        files.append(VideoFile(name=entry.path.name, kind=entry.kind, market_code=entry.code, size_bytes=size))
    return VideoFilesResponse(files=files, total_bytes=sum(f.size_bytes for f in files))


@dataclass(slots=True)
class _SetAside:
    """Files of one entry renamed out of the way: reversible until `finish_delete`."""

    entry: _Entry
    moved: list[tuple[Path, Path]]  # (original, parked)

    def restore(self) -> None:
        for original, parked in self.moved:
            try:
                parked.rename(original)
            except OSError as exc:
                logger.error("event=video_file_restore_failed file=%s error=%s", parked.name, type(exc).__name__)

    def finish_delete(self) -> int:
        freed = 0
        for _original, parked in self.moved:
            try:
                size = parked.stat().st_size
                parked.unlink()
                freed += size
            except OSError as exc:  # The disk cleaner removes leftover .part files.
                logger.warning("event=video_file_delete_failed file=%s error=%s", parked.name, type(exc).__name__)
        return freed


def _set_aside(
    entries: list[_Entry], tasks: list[DubTask], ids_by_code: dict[str, list[str]]
) -> tuple[list[_SetAside], list[str]]:
    done: list[_SetAside] = []
    failed: list[str] = []
    for entry in entries:
        paths = [entry.path]
        if entry.kind == "srt":
            paths.append(ocr_quality.score_path(entry.path))
        elif entry.kind == "narration":
            for task in tasks:
                paths.extend(_internal_dubs(task, ids_by_code.get(entry.code or "", [])))
        aside = _SetAside(entry, [])
        try:
            for path in paths:
                if path != entry.path and not path.is_file():
                    continue
                parked = path.with_name(f"{path.name}.{uuid4().hex[:8]}.part")
                path.rename(parked)
                aside.moved.append((path, parked))
        except OSError as exc:  # Windows refuses while another program has the file open.
            logger.warning("event=video_file_in_use file=%s error=%s", entry.path.name, type(exc).__name__)
            aside.restore()
            failed.append(entry.path.name)
        else:
            done.append(aside)
    return done, failed


async def _reset_step(
    db: AsyncSession, task: DubTask, entry: _Entry, market_ids: list[str], events: list[_Event]
) -> None:
    if entry.kind == "srt":
        task.status = "cancelled"
        task.progress_pct = 0
        task.srt_quality = None
    elif entry.kind == "translation":
        left = {k: v for k, v in (task.market_translations or {}).items() if k not in market_ids}
        targets = list(task.target_market_ids or [])
        if not targets and task.target_market_id is not None:
            targets = [str(task.target_market_id)]
        task.market_translations = left
        (
            task.translate_status,
            task.translate_progress_pct,
            task.translated_srt_path,
            task.translate_error_message,
        ) = _derive_aggregate_translation_state(targets, left)
    elif entry.kind in {"narration", "render"}:
        for market_id in market_ids:
            row = await db.get(Narration if entry.kind == "narration" else RenderJob, (task.id, UUID(market_id)))
            if row is None:
                continue
            keeps_lines = entry.kind == "narration" and bool((row.draft or {}).get("lines"))
            if keeps_lines:
                row.state = "review"  # Lines edited by hand survive their audio.
                row.message = None
            else:
                await db.delete(row)
            target = {"user_id": task.user_id, "task_id": task.id, "market_id": row.market_id}
            if entry.kind == "render":
                events.append((batch_state.emit_render_update, {**target, "state": "deleted"}))
            else:
                state = "review" if keeps_lines else "new"
                events.append(
                    (batch_state.emit_narration_update, {**target, "state": state, "version": row.version})
                )


async def delete_task_files(
    user_id: UUID, task_id: UUID, names: list[str], db: AsyncSession
) -> DeleteVideoFilesResponse:
    task = await transvoice_service._find_owned_task(user_id, task_id, db)

    # Slow network work comes first; nothing below waits on it.
    markets: list[Market] | None
    try:
        markets = await _load_markets()
    except Exception as exc:
        logger.warning("event=video_file_delete_no_markets error=%s", type(exc).__name__)
        markets = None

    events: list[_Event] = []
    async with local_data_scanner.files_lock:
        await db.refresh(task)
        folder = transvoice_service.video_dir(task)
        tasks = await transvoice_service.tasks_in_same_folder(db, task, folder)

        # Names are only ever looked up in the folder listing, never joined into a path.
        found = {e.path.name: e for e in await asyncio.to_thread(_scan, folder, task.file_name)}
        if any(name not in found for name in names):
            raise HTTPException(409, "Danh sách file đã thay đổi. Vui lòng tải lại danh sách rồi chọn lại.")
        wanted = [found[name] for name in dict.fromkeys(names)]
        if markets is None and any(e.code for e in wanted):
            raise HTTPException(503, "Chưa tải được danh sách thị trường. Vui lòng kiểm tra mạng rồi thử lại.")
        ids_by_code = _market_ids_by_code(markets or [])

        if await video_activity.busy_task_ids(db) & {t.id for t in tasks}:
            raise HTTPException(409, "Video đang được xử lý. Vui lòng chờ xong hoặc bấm Hủy trước khi xóa file.")

        # Rename, save the new state, then delete: a failure in between puts the files back.
        aside, failed = _set_aside(wanted, tasks, ids_by_code)
        try:
            for item in aside:
                for each in tasks:
                    await _reset_step(db, each, item.entry, ids_by_code.get(item.entry.code or "", []), events)
            for each in tasks:
                each.updated_at = datetime.now(timezone.utc)
            await db.commit()
        except BaseException:
            for item in aside:
                item.restore()
            raise
        freed = await asyncio.to_thread(lambda: sum(item.finish_delete() for item in aside))
        local_data_scanner.clear_scan_cache()

    for emit, values in events:
        await emit(db, **values)
    for each in tasks:
        await batch_state.emit_task_update(db, each)
    await db.commit()

    deleted = [item.entry.path.name for item in aside]
    if deleted:
        await transvoice_logs.safe_record_event_log(
            db,
            level="warning",
            event_type="task_files_deleted",
            message=f"Đã xóa {len(deleted)} file của video {task.file_name}: {', '.join(deleted)}",
            actor_id=user_id,
            metadata={"taskId": str(task.id), "files": deleted, "freedBytes": freed},
        )
    return DeleteVideoFilesResponse(
        deleted=deleted,
        failed=failed,
        freed_bytes=freed,
        task=transvoice_service.serialize_task(task),
    )
