"""Local MEDIA_DATA_DIR (/data) scanner and idempotent reconciler.

Treats the active machine's local MEDIA_DATA_DIR as the source of truth for
which video folders exist on this machine:
- Discovers video folders copied or created under MEDIA_DATA_DIR using os.scandir().
- Detects existing Step 1 (.srt), Step 2 (.<MARKET>.srt), Step 3 (.<MARKET>.mp3),
  and Step 4 (.<MARKET>.mp4) artifacts inside each video folder.
- Idempotently reconciles discovered local folders into PostgreSQL for the active
  user so Steps 1-4 can continue immediately without re-processing completed work.
- Provides local visibility predicates so tasks belonging only to other machines
  are hidden on the current machine without deleting remote DB records.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal
from backend.app.core import local_db
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.shared import market_lookup, media_processor
from backend.app.shared.video_activity import (
    ACTIVE_NARRATION_STATES,
    ACTIVE_RENDER_STATES,
    ACTIVE_TASK_STATUSES,
    ACTIVE_TRANSLATION_STATES,
)
from backend.app.modules.speakers import speaker_review

logger = logging.getLogger(__name__)

_MARKET_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,32}$")

# A subtitle file on the disk does not finish these: it is from an earlier translation.
_UNFINISHED_TRANSLATIONS = ACTIVE_TRANSLATION_STATES | {"waiting_names"}
SCAN_TTL_SECONDS = 3.0
# Held while files and their rows change together, so a scan never writes back a file being deleted.
files_lock = asyncio.Lock()
_last_reconcile_cache: dict[tuple[UUID, str], tuple[float, dict[str, "LocalVideoFolder"]]] = {}


def clear_scan_cache() -> None:
    _last_reconcile_cache.clear()


@dataclass
class LocalVideoFolder:
    folder_name: str
    folder_path: Path
    source_video: Path | None
    file_name: str
    file_size: int
    original_srt: Path | None = None
    translated_srts: dict[str, Path] = field(default_factory=dict)
    narration_mp3s: dict[str, Path] = field(default_factory=dict)
    rendered_mp4s: dict[str, Path] = field(default_factory=dict)
    mtime: float = 0.0
    # Nothing but files such as separated audio is left. A known video keeps its row and
    # edited lines; an unknown folder is not adopted.
    leftovers_only: bool = False


def _normalize_folder_key(name: str) -> str:
    sanitized = media_processor.sanitize_output_basename(name)
    return sanitized.lower() if os.name == "nt" else sanitized


def _normalize_market_code(code: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", (code or "").strip().upper()).strip("_")


def _extract_market_suffix(filename: str, base_stem: str, expected_ext: str) -> str | None:
    lower_name = filename.lower()
    lower_prefix = f"{base_stem.lower()}."
    lower_ext = expected_ext.lower()
    if not lower_name.startswith(lower_prefix) or not lower_name.endswith(lower_ext):
        return None
    middle = filename[len(base_stem) + 1 : -len(expected_ext)].strip().upper()
    if not middle or not _MARKET_CODE_RE.match(middle):
        return None
    return middle


def _market_file_stem(path: Path, folder_stems: set[str], known_codes: set[str]) -> str | None:
    """`<stem>` of a finished `<stem>.<CODE>.<ext>` file, or None for any other file."""
    stem, dot, code = path.stem.rpartition(".")
    if not dot or not stem:
        return None
    if known_codes:
        return stem if code.upper() in known_codes else None
    # Without the market list, trust only names built from the folder's own name.
    return stem if stem.lower() in folder_stems and _MARKET_CODE_RE.match(code.upper()) else None


def _is_temp_or_hidden(name: str) -> bool:
    if name.startswith("."):
        return True
    lower = name.lower()
    return ".tmp" in lower or lower.endswith(".part")


def scan_local_data_folders(
    data_dir: Path,
    *,
    known_market_codes: set[str] | None = None,
) -> dict[str, LocalVideoFolder]:
    """Scan MEDIA_DATA_DIR for per-video subfolders using os.scandir()."""
    if not data_dir.is_dir():
        return {}

    normalized_codes = {
        _normalize_market_code(c) for c in (known_market_codes or set()) if c
    }
    folders: dict[str, LocalVideoFolder] = {}

    try:
        top_entries = list(os.scandir(data_dir))
    except OSError:
        return {}

    for entry in top_entries:
        if entry.name.startswith(".") or entry.name.upper() == media_processor.STANDALONE_SRT_FOLDER:
            continue
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue

        folder_path = Path(entry.path)
        folder_name = entry.name
        sanitized_folder = media_processor.sanitize_output_basename(folder_name)

        try:
            child_entries = list(os.scandir(folder_path))
        except OSError:
            continue

        files: list[tuple[str, Path, os.stat_result]] = []
        for child in child_entries:
            if _is_temp_or_hidden(child.name):
                continue
            try:
                if not child.is_file(follow_symlinks=False):
                    continue
                st = child.stat(follow_symlinks=False)
            except OSError:
                continue
            files.append((child.name, Path(child.path), st))

        if not files:
            continue

        video_candidates: list[tuple[str, Path, os.stat_result]] = []
        srt_files: list[tuple[str, Path, os.stat_result]] = []
        mp3_files: list[tuple[str, Path, os.stat_result]] = []

        for fname, fpath, st in files:
            ext = fpath.suffix.lower()
            if ext in media_processor._ALLOWED_VIDEO_EXTENSIONS:
                video_candidates.append((fname, fpath, st))
            elif ext == ".srt":
                srt_files.append((fname, fpath, st))
            elif ext == ".mp3":
                mp3_files.append((fname, fpath, st))

        # 1. Identify source video (prefer exact match with folder name, avoid rendered <stem>.<MARKET>.mp4)
        source_video: Path | None = None
        source_stat: os.stat_result | None = None

        target_stems = {folder_name.lower(), sanitized_folder.lower()}
        for fname, fpath, st in video_candidates:
            if fpath.stem.lower() in target_stems:
                source_video = fpath
                source_stat = st
                break

        market_stems = {
            fpath: stem
            for _fname, fpath, _st in (*video_candidates, *srt_files, *mp3_files)
            if (stem := _market_file_stem(fpath, target_stems, normalized_codes)) is not None
        }
        if source_video is None:
            # A finished <stem>.<CODE>.mp4 is never the source, even when it is the only video left.
            others = [
                item
                for item in video_candidates
                if item[1] not in market_stems and ".inpaint." not in item[0].lower()
            ]
            if others:
                others.sort(key=lambda item: len(item[1].stem))
                _, source_video, source_stat = others[0]

        if source_video is not None:
            base_stem = source_video.stem
        else:
            base_stem = next(iter(market_stems.values()), sanitized_folder)

        # 2. Detect original SRT (<base_stem>.srt) and translated SRTs (<base_stem>.<CODE>.srt)
        original_srt: Path | None = None
        translated_srts: dict[str, Path] = {}
        for fname, fpath, _st in srt_files:
            if fpath.stem.lower() == base_stem.lower():
                original_srt = fpath
            else:
                code = _extract_market_suffix(fname, base_stem, ".srt")
                if code:
                    translated_srts[code] = fpath

        # If no source video and no exact <sanitized_folder>.srt, pick shortest non-market SRT as original
        if source_video is None and original_srt is None and srt_files:
            others = [item for item in srt_files if item[1] not in market_stems]
            if others:
                others.sort(key=lambda item: len(item[1].stem))
                original_srt = others[0][1]
                base_stem = original_srt.stem
                translated_srts = {}
                for fname, fpath, _st in srt_files:
                    if fpath == original_srt:
                        continue
                    code = _extract_market_suffix(fname, base_stem, ".srt")
                    if code:
                        translated_srts[code] = fpath

        # 3. Detect Step 3 exported narration MP3s (<base_stem>.<CODE>.mp3)
        narration_mp3s: dict[str, Path] = {}
        for fname, fpath, _st in mp3_files:
            code = _extract_market_suffix(fname, base_stem, ".mp3")
            if code:
                narration_mp3s[code] = fpath

        # 4. Detect Step 4 rendered videos (<base_stem>.<CODE>.mp4)
        rendered_mp4s: dict[str, Path] = {}
        for fname, fpath, _st in video_candidates:
            if source_video is not None and fpath == source_video:
                continue
            code = _extract_market_suffix(fname, base_stem, ".mp4")
            if code:
                rendered_mp4s[code] = fpath

        file_name = source_video.name if source_video is not None else f"{base_stem}.mp4"
        if source_stat is not None:
            file_size = max(1, int(source_stat.st_size))
            mtime = float(source_stat.st_mtime)
        else:
            try:
                srt_stat = original_srt.stat() if original_srt else None
                file_size = max(1, int(srt_stat.st_size)) if srt_stat else 1
                mtime = float(srt_stat.st_mtime) if srt_stat else 0.0
            except OSError:
                file_size = 1
                mtime = 0.0

        key = _normalize_folder_key(folder_name)
        folders[key] = LocalVideoFolder(
            folder_name=folder_name,
            folder_path=folder_path,
            source_video=source_video,
            file_name=file_name,
            file_size=file_size,
            original_srt=original_srt,
            translated_srts=translated_srts,
            narration_mp3s=narration_mp3s,
            rendered_mp4s=rendered_mp4s,
            mtime=mtime,
            leftovers_only=source_video is None and original_srt is None and not market_stems,
        )

    return folders


def task_folder_keys(task: Any) -> tuple[str, ...]:
    keys: list[str] = []
    for raw in (
        getattr(task, "resolved_output_folder_id", None),
        getattr(task, "target_output_folder_id", None),
        getattr(task, "file_name", None),
    ):
        if raw:
            key = _normalize_folder_key(str(raw))
            if key not in keys:
                keys.append(key)
    return tuple(keys)


def is_task_visible_on_local_machine(
    task: Any,
    *,
    local_folders: dict[str, LocalVideoFolder],
    local_volume: str | None,
) -> bool:
    """Return True if task exists in local /data or is an active job on this machine."""
    for key in task_folder_keys(task):
        if key in local_folders:
            return True

    status = str(getattr(task, "status", "") or "")
    if status in ACTIVE_TASK_STATUSES:
        task_volume = getattr(task, "volume", None)
        if not task_volume or not local_volume or task_volume == local_volume:
            return True

    return False


_TASK_DEDUP_STATUS_RANK: dict[str, int] = {
    "transcribing": 60,
    "extracting": 55,
    "downloading": 50,
    "uploading_output": 50,
    "queued": 45,
    "uploading": 40,
    "completed": 30,
    "failed": 20,
    "cancelled": 10,
}


def deduplicate_visible_tasks(
    tasks: list[Any],
    *,
    local_folders: dict[str, LocalVideoFolder],
) -> list[Any]:
    """Keep one canonical task per local /data folder so cancelled/superseded uploads never duplicate rows."""
    best_by_folder: dict[str, tuple[tuple[int, float, float], Any]] = {}
    passthrough: list[Any] = []

    for task in tasks:
        matched_key = next((k for k in task_folder_keys(task) if k in local_folders), None)
        if matched_key is None:
            passthrough.append(task)
            continue

        status = str(getattr(task, "status", "") or "").strip().lower()
        rank = _TASK_DEDUP_STATUS_RANK.get(status, 0)
        updated_at = getattr(task, "updated_at", None)
        created_at = getattr(task, "created_at", None)
        updated_ts = updated_at.timestamp() if hasattr(updated_at, "timestamp") else 0.0
        created_ts = created_at.timestamp() if hasattr(created_at, "timestamp") else 0.0
        score = (rank, updated_ts, created_ts)

        prev = best_by_folder.get(matched_key)
        if prev is None or score > prev[0]:
            best_by_folder[matched_key] = (score, task)

    winners = {id(entry[1]) for entry in best_by_folder.values()}
    passthrough_ids = {id(task) for task in passthrough}
    return [task for task in tasks if id(task) in winners or id(task) in passthrough_ids]


def _has_lines(row: Narration) -> bool:
    return isinstance(row.draft, dict) and bool(row.draft.get("lines"))


def _move_narration_files(task: DubTask, old_id: UUID, new_id: UUID, *, exported: bool) -> None:
    """Rename the per-market audio, cue cache and QC report along with their narration.

    Raises OSError when a file is in use; the caller then retries on a later scan.
    """
    root = speaker_review.folder(task)
    old_mp3, new_mp3 = root / f"{old_id}.mp3", root / f"{new_id}.mp3"
    if old_mp3.is_file():
        os.replace(old_mp3, new_mp3)
    elif exported:
        # Left by an earlier run of the other copy; the exported MP3 is the current one.
        new_mp3.unlink(missing_ok=True)
    old_cache, new_cache = root / ".cache" / str(old_id), root / ".cache" / str(new_id)
    if old_cache.is_dir():
        new_cache.mkdir(parents=True, exist_ok=True)
        for path in old_cache.iterdir():
            os.replace(path, new_cache / path.name)
        old_cache.rmdir()


async def _adopt_canonical_markets(
    db: AsyncSession,
    task: DubTask,
    markets: list[Market],
    exported_codes: set[str],
) -> tuple[set[str], bool]:
    """Move the narration and render of replaced market copies to the canonical market.

    A narration and its render always move together, and nothing of a code moves while any
    of its work is in progress: the worker finds its rows by market id.
    Returns the ids of every copy of the codes that must wait, and whether a row changed.
    """
    canonical = {
        _normalize_market_code(code): m
        for code, m in market_lookup.canonical_markets(markets).items()
    }
    copies: dict[str, set[UUID]] = {}
    for market in markets:
        ids = {market.id, *(UUID(old_id) for old_id in market.previous_ids or ())}
        copies.setdefault(_normalize_market_code(market.code), set()).update(ids)

    narrations = list(
        (await db.execute(select(Narration).where(Narration.task_id == task.id))).scalars().all()
    )
    renders = list(
        (await db.execute(select(RenderJob).where(RenderJob.task_id == task.id))).scalars().all()
    )
    translations = task.market_translations if isinstance(task.market_translations, dict) else {}
    used = {str(mid) for mid in (*(task.target_market_ids or []), *translations, task.target_market_id) if mid}
    used |= {str(row.market_id) for row in (*narrations, *renders)}
    busy = {
        mid
        for mid, entry in translations.items()
        if isinstance(entry, dict) and entry.get("status") in ACTIVE_TRANSLATION_STATES
    }
    busy |= {str(row.market_id) for row in narrations if row.state in ACTIVE_NARRATION_STATES}
    busy |= {str(row.market_id) for row in renders if row.state in ACTIVE_RENDER_STATES}

    waiting: set[str] = set()
    changed = False
    for code, market_ids in copies.items():
        keeper = canonical.get(code)
        ids = {str(mid) for mid in market_ids}
        if keeper is None or not (ids - {str(keeper.id)}) & used:
            continue
        if task.status in ACTIVE_TASK_STATUSES or ids & busy:
            waiting |= ids
            continue

        # An edited draft beats an empty row created from an MP3 found on disk.
        own_narrations = [row for row in narrations if row.market_id in market_ids]
        best = max(
            own_narrations,
            key=lambda row: (_has_lines(row), row.market_id == keeper.id, row.version or 0),
            default=None,
        )
        source_id = best.market_id if best is not None else keeper.id
        if best is not None and best.market_id != keeper.id:
            try:
                _move_narration_files(task, best.market_id, keeper.id, exported=code in exported_codes)
            except OSError as exc:
                logger.info("Narration files of task %s are in use, moving later: %s", task.id, exc)
                waiting |= ids
                continue
        best_render = max(
            (row for row in renders if row.market_id in market_ids),
            key=lambda row: (row.market_id == source_id, row.market_id == keeper.id, row.updated_at),
            default=None,
        )
        for rows, winner in ((own_narrations, best), (renders, best_render)):
            if winner is None or winner.market_id == keeper.id:
                continue
            for row in rows:
                if row.market_id == keeper.id:
                    await db.delete(row)
                    await db.flush()
            winner.market_id = keeper.id
            await db.flush()
            changed = True
    return waiting, changed


async def reconcile_local_data_for_user(
    user_id: UUID,
    *,
    data_dir: Path | None = None,
    force: bool = False,
    session_factory: Any = None,
    cloud_session_factory: Any = None,
) -> dict[str, LocalVideoFolder]:
    """Scan local MEDIA_DATA_DIR and idempotently reconcile discovered folders into local state.

    In `sqlite` local mode:
    - Reads Market definitions from Supabase Cloud (`cloud_session_factory`).
    - Reads/writes/prunes `DubBatch`, `DubTask`, `Narration`, `RenderJob` strictly in
      `<MEDIA_DATA_DIR>/.nozvi_local.db` (0 video rows synced to Supabase).
    - Removes stale inactive tasks whose folders were deleted from `data/`.
    """
    resolved_dir = (data_dir if data_dir is not None else Path(settings.MEDIA_DATA_DIR)).resolve()
    cache_key = (user_id, str(resolved_dir))
    now_mono = time.monotonic()

    if not force:
        cached = _last_reconcile_cache.get(cache_key)
        if cached is not None and (now_mono - cached[0]) < SCAN_TTL_SECONDS:
            return cached[1]

    initial_folders = scan_local_data_folders(resolved_dir)
    sqlite_mode = session_factory is None and local_db.is_local_sqlite_mode()
    if not initial_folders and not sqlite_mode:
        _last_reconcile_cache[cache_key] = (now_mono, {})
        return {}

    local_factory = (
        session_factory
        if session_factory is not None
        else local_db.LocalAsyncSessionLocal
    )
    market_factory = (
        cloud_session_factory
        if cloud_session_factory is not None
        else (session_factory if session_factory is not None else AsyncSessionLocal)
    )
    try:
        markets: list[Market] = []
        try:
            async with market_factory() as mdb:
                markets = list(
                    (
                        await mdb.execute(select(Market))
                    )
                    .scalars()
                    .all()
                )
        except Exception as m_exc:
            logger.debug("Market lookup during local reconcile skipped: %s", m_exc)

        # Videos made with a merged copy follow the market that replaced it.
        market_by_code: dict[str, Market] = {
            _normalize_market_code(code): m
            for code, m in market_lookup.canonical_markets(markets).items()
        }
        replaced_ids = market_lookup.replaced_market_ids(markets)
        valid_market_ids: set[str] = {str(m.id) for m in market_by_code.values()}

        async with files_lock, local_factory() as db:
            local_folders = scan_local_data_folders(
                resolved_dir,
                known_market_codes=set(market_by_code.keys()),
            )
            if local_db.is_sqlite_session(db):
                existing_tasks = list(
                    (await db.execute(select(DubTask))).scalars().all()
                )
            else:
                existing_tasks = list(
                    (
                        await db.execute(
                            select(DubTask).where(DubTask.user_id == user_id)
                        )
                    )
                    .scalars()
                    .all()
                )
            task_by_folder: dict[str, DubTask] = {}
            changed = False

            # Data-first pruning in local SQLite mode: remove inactive tasks whose
            # video folder was deleted from MEDIA_DATA_DIR so the UI mirrors /data 1:1.
            if local_db.is_sqlite_session(db):
                stale_batch_ids: set[UUID] = set()
                for t in list(existing_tasks):
                    keys = task_folder_keys(t)
                    matched = any(k in local_folders for k in keys)
                    if not matched and str(t.status or "") not in ACTIVE_TASK_STATUSES:
                        stale_batch_ids.add(t.batch_id)
                        await db.delete(t)
                        existing_tasks.remove(t)
                        changed = True
                if stale_batch_ids:
                    await db.flush()
                    for bid in stale_batch_ids:
                        rem = (
                            await db.execute(
                                select(DubTask.id).where(DubTask.batch_id == bid).limit(1)
                            )
                        ).scalar_one_or_none()
                        if rem is None:
                            batch_row = await db.get(DubBatch, bid)
                            if batch_row is not None:
                                await db.delete(batch_row)

            for t in existing_tasks:
                for key in task_folder_keys(t):
                    task_by_folder.setdefault(key, t)

            local_volume = speaker_review.volume_id(create=True)
            now_utc = datetime.now(timezone.utc)

            for folder_key, local in local_folders.items():
                matched_market_ids: list[str] = []
                detected_translations: dict[str, dict[str, Any]] = {}
                first_translated_rel: str | None = None
                first_market_uuid: UUID | None = None

                for code, srt_path in local.translated_srts.items():
                    market = market_by_code.get(_normalize_market_code(code))
                    if market is None:
                        continue
                    mid_str = str(market.id)
                    if mid_str not in matched_market_ids:
                        matched_market_ids.append(mid_str)
                    rel_path = f"{local.folder_name}/{srt_path.name}"
                    if first_translated_rel is None:
                        first_translated_rel = rel_path
                        first_market_uuid = market.id
                    detected_translations[mid_str] = {
                        "market_code": market.code,
                        "status": "completed",
                        "progress_pct": 100,
                        "srt_path": rel_path,
                        "error_message": None,
                    }

                for code in (*local.narration_mp3s.keys(), *local.rendered_mp4s.keys()):
                    market = market_by_code.get(_normalize_market_code(code))
                    if market is not None and str(market.id) not in matched_market_ids:
                        matched_market_ids.append(str(market.id))

                pipeline_steps = ["srt"]
                if local.translated_srts:
                    pipeline_steps.append("translate")
                if local.narration_mp3s:
                    pipeline_steps.append("tts")
                if local.rendered_mp4s:
                    pipeline_steps.append("render")

                task = task_by_folder.get(folder_key)
                if task is None and local.leftovers_only:
                    continue
                waiting_ids: set[str] = set()
                if task is not None and replaced_ids and local_db.is_sqlite_session(db):
                    waiting_ids, rows_moved = await _adopt_canonical_markets(
                        db,
                        task,
                        markets,
                        {_normalize_market_code(code) for code in local.narration_mp3s},
                    )
                    changed = changed or rows_moved
                    # Leave waiting codes exactly as they are until their work is done.
                    matched_market_ids = [m for m in matched_market_ids if m not in waiting_ids]
                    detected_translations = {
                        k: v for k, v in detected_translations.items() if k not in waiting_ids
                    }
                kept_market_ids = valid_market_ids | waiting_ids
                if task is None:
                    has_srt = local.original_srt is not None
                    batch = DubBatch(
                        user_id=user_id,
                        total_files=1,
                        output_mode="per_video",
                        default_output_folder_name="data",
                        status="completed" if has_srt else "cancelled",
                    )
                    db.add(batch)
                    await db.flush()

                    task = DubTask(
                        batch_id=batch.id,
                        user_id=user_id,
                        file_name=local.file_name,
                        file_size=local.file_size,
                        source_type="upload",
                        target_output_folder_id=local.folder_name,
                        resolved_output_folder_id=local.folder_name,
                        create_video_subfolder=True,
                        pipeline_steps=pipeline_steps,
                        target_market_id=first_market_uuid,
                        target_market_ids=matched_market_ids,
                        market_translations=detected_translations,
                        translate_status="completed" if detected_translations else "idle",
                        translate_progress_pct=100 if detected_translations else 0,
                        translated_srt_path=first_translated_rel,
                        status="completed" if has_srt else "cancelled",
                        progress_pct=100 if has_srt else 0,
                        volume=local_volume,
                    )
                    db.add(task)
                    await db.flush()
                    task_by_folder[folder_key] = task
                    changed = True
                else:
                    # Non-destructive reconciliation for existing task
                    if task.status not in ACTIVE_TASK_STATUSES:
                        if local.original_srt is not None and task.status != "completed":
                            task.status = "completed"
                            task.progress_pct = 100
                            task.error_code = None
                            task.error_message = None
                            changed = True
                        if local_volume and task.volume != local_volume:
                            task.volume = local_volume
                            changed = True
                        if not task.resolved_output_folder_id:
                            task.resolved_output_folder_id = local.folder_name
                            changed = True

                    existing_mtrans = dict(task.market_translations or {})
                    existing_mids = list(task.target_market_ids or [])
                    mtrans_updated = False

                    if local_db.is_sqlite_session(db) and replaced_ids:
                        ready_ids = {k: v for k, v in replaced_ids.items() if k not in waiting_ids}
                        moved_mids = [ready_ids.get(m, m) for m in existing_mids]
                        if moved_mids != existing_mids:
                            existing_mids = moved_mids
                            mtrans_updated = True
                        for old_id in [k for k in existing_mtrans if k in ready_ids]:
                            existing_mtrans.setdefault(ready_ids[old_id], existing_mtrans[old_id])
                            del existing_mtrans[old_id]
                            mtrans_updated = True
                        target_id = str(task.target_market_id or "")
                        if target_id in ready_ids:
                            task.target_market_id = UUID(ready_ids[target_id])
                            changed = True

                    # In SQLite mode (shared /data across accounts/sessions), prune stale
                    # or foreign market_ids that no longer belong to the current user's markets
                    # so duplicate "?" rows cannot accumulate alongside newly mapped UUIDs.
                    if local_db.is_sqlite_session(db) and valid_market_ids:
                        pruned_mtrans = {
                            k: v
                            for k, v in existing_mtrans.items()
                            if k in kept_market_ids
                            or (
                                isinstance(v, dict)
                                and v.get("status") in _UNFINISHED_TRANSLATIONS
                            )
                        }
                        if len(pruned_mtrans) != len(existing_mtrans):
                            existing_mtrans = pruned_mtrans
                            mtrans_updated = True

                        seen_mids: set[str] = set()
                        pruned_mids: list[str] = []
                        for mid_str in existing_mids:
                            if mid_str in kept_market_ids and mid_str not in seen_mids:
                                seen_mids.add(mid_str)
                                pruned_mids.append(mid_str)
                        if pruned_mids != existing_mids:
                            existing_mids = pruned_mids
                            mtrans_updated = True

                    for mid_str, entry in detected_translations.items():
                        cur = existing_mtrans.get(mid_str)
                        if isinstance(cur, dict) and cur.get("status") in _UNFINISHED_TRANSLATIONS:
                            continue
                        if not isinstance(cur, dict) or cur.get("status") != "completed":
                            existing_mtrans[mid_str] = entry
                            mtrans_updated = True
                        if mid_str not in existing_mids:
                            existing_mids.append(mid_str)
                            mtrans_updated = True
                    for mid_str in matched_market_ids:
                        if mid_str not in existing_mids:
                            existing_mids.append(mid_str)
                            mtrans_updated = True

                    if (
                        local_db.is_sqlite_session(db)
                        and valid_market_ids
                        and task.target_market_id is not None
                        and str(task.target_market_id) not in kept_market_ids
                    ):
                        task.target_market_id = (
                            UUID(existing_mids[0]) if existing_mids else None
                        )
                        changed = True

                    if mtrans_updated:
                        task.market_translations = existing_mtrans
                        task.target_market_ids = existing_mids
                        if task.translate_status not in _UNFINISHED_TRANSLATIONS and detected_translations:
                            task.translate_status = "completed"
                            task.translate_progress_pct = 100
                            if not task.translated_srt_path and first_translated_rel:
                                task.translated_srt_path = first_translated_rel
                        changed = True

                # Prune stale/foreign Narration & RenderJob rows in shared SQLite mode
                if local_db.is_sqlite_session(db) and valid_market_ids:
                    stale_narrs = (
                        (
                            await db.execute(
                                select(Narration).where(Narration.task_id == task.id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for sn in stale_narrs:
                        if (
                            str(sn.market_id) not in kept_market_ids
                            and sn.state not in ACTIVE_NARRATION_STATES
                            # A second edited draft of the same code is kept, never dropped.
                            and not (str(sn.market_id) in replaced_ids and _has_lines(sn))
                        ):
                            await db.delete(sn)
                            changed = True

                    stale_rjobs = (
                        (
                            await db.execute(
                                select(RenderJob).where(RenderJob.task_id == task.id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for sr in stale_rjobs:
                        if (
                            str(sr.market_id) not in kept_market_ids
                            and sr.state not in ACTIVE_RENDER_STATES
                        ):
                            await db.delete(sr)
                            changed = True

                # Reconcile Step 3 Narration MP3s
                for code, _mp3_path in local.narration_mp3s.items():
                    market = market_by_code.get(_normalize_market_code(code))
                    if market is None or str(market.id) in waiting_ids:
                        continue
                    narr = await db.get(Narration, (task.id, market.id))
                    if narr is None:
                        db.add(
                            Narration(
                                task_id=task.id,
                                market_id=market.id,
                                state="ready",
                                volume=local_volume or "local",
                                version=1,
                                draft={},
                                message=None,
                            )
                        )
                        changed = True
                    elif narr.state not in ACTIVE_NARRATION_STATES and (
                        narr.state != "ready" or (local_volume and narr.volume != local_volume)
                    ):
                        narr.state = "ready"
                        if local_volume:
                            narr.volume = local_volume
                        narr.message = None
                        changed = True

                # Reconcile Step 4 Rendered MP4s
                for code, mp4_path in local.rendered_mp4s.items():
                    market = market_by_code.get(_normalize_market_code(code))
                    if market is None or str(market.id) in waiting_ids:
                        continue
                    try:
                        mp4_size = int(mp4_path.stat().st_size)
                    except OSError:
                        mp4_size = None
                    rjob = await db.get(RenderJob, (task.id, market.id))
                    if rjob is None:
                        db.add(
                            RenderJob(
                                task_id=task.id,
                                market_id=market.id,
                                state="ready",
                                progress_pct=100,
                                stage="done",
                                output_path=str(mp4_path),
                                file_size=mp4_size,
                                message=None,
                                volume=local_volume,
                                created_at=now_utc,
                                updated_at=now_utc,
                            )
                        )
                        changed = True
                    elif rjob.state not in ACTIVE_RENDER_STATES and (
                        rjob.state != "ready"
                        or rjob.output_path != str(mp4_path)
                        or (local_volume and rjob.volume != local_volume)
                    ):
                        rjob.state = "ready"
                        rjob.progress_pct = 100
                        rjob.stage = "done"
                        rjob.output_path = str(mp4_path)
                        rjob.file_size = mp4_size
                        if local_volume:
                            rjob.volume = local_volume
                        rjob.updated_at = now_utc
                        changed = True

            if changed:
                await db.commit()
            local_folders = {
                key: local
                for key, local in local_folders.items()
                if not local.leftovers_only or key in task_by_folder
            }
    except Exception as exc:
        logger.debug("Local data reconciliation skipped: %s", exc)
        local_folders = initial_folders

    _last_reconcile_cache[cache_key] = (now_mono, local_folders)
    return local_folders
