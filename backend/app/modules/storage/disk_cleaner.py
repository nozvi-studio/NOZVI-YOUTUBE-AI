"""Disk cleaner and trash for regenerable intermediate media artifacts.

Never touches deliverables: source videos, original/translated `.srt`, exported `<stem>.<CODE>.mp3`,
rendered `<stem>.<CODE>.mp4`, the internal dubbed track `.narration/<task>/<market>.mp3`, speaker
analysis files, or the local SQLite database.

Categories (all regenerable):
- `tts_cue_cache`      MEDIA_DATA_DIR/.narration/<task>/.cache/<market>/  (FLAC/PCM cue cache + QC sidecars)
- `translation_cache`  MEDIA_DATA_DIR/.translation-cache/<task>/            (batch cache left by paused/failed runs)
- `separation_stems`   <video>/<stem>.instrumental|music|sfx|dialogue.m4a  (manual only: costly to rebuild)
- `inpaint_cache`      <video>/<stem>.inpaint.<key>.mp4                    (manual only: GPU hours to rebuild)
- `workspace_scratch`  MEDIA_WORKSPACE_DIR/tasks/<task>/ and uploads/*     (Step 1 WAV segments / source copies)
- `temp_files`         *.tmp / *.part leftovers under MEDIA_DATA_DIR
- `render_previews`    <system temp>/nozvi_preview_* orphaned by crashes

Items under MEDIA_DATA_DIR are moved into MEDIA_DATA_DIR/.trash/<entry_id>/ (restorable) unless
`use_trash=False`; items outside it (workspace, system temp) are deleted directly.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
from typing import Iterable, Iterator
import uuid

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

TRASH_DIRNAME = ".trash"
POLICY_FILENAME = ".nozvi_disk_policy.json"
ENTRY_MANIFEST = "entry.json"
PAYLOAD_DIRNAME = "payload"
ACTIVE_PROTECT_SECONDS = 3600
TEMP_FILE_MIN_AGE_HOURS = 6.0

CATEGORY_TTS_CUE_CACHE = "tts_cue_cache"
CATEGORY_TRANSLATION_CACHE = "translation_cache"
CATEGORY_SEPARATION_STEMS = "separation_stems"
CATEGORY_WORKSPACE_SCRATCH = "workspace_scratch"
CATEGORY_TEMP_FILES = "temp_files"
CATEGORY_RENDER_PREVIEWS = "render_previews"
CATEGORY_INPAINT_CACHE = "inpaint_cache"

CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_TTS_CUE_CACHE: "Bộ nhớ đệm giọng đọc từng câu",
    CATEGORY_TRANSLATION_CACHE: "Bộ nhớ đệm bản dịch dở dang",
    CATEGORY_SEPARATION_STEMS: "Âm thanh đã tách (nhạc nền, hiệu ứng)",
    CATEGORY_WORKSPACE_SCRATCH: "File tạm khi tách phụ đề",
    CATEGORY_TEMP_FILES: "File tạm chưa hoàn tất",
    CATEGORY_RENDER_PREVIEWS: "Bản xem nhanh cũ",
    CATEGORY_INPAINT_CACHE: "Video đã xóa phụ đề gốc",
}
ALL_CATEGORIES: tuple[str, ...] = tuple(CATEGORY_LABELS)
# Cheap to rebuild, so one click may clear them whatever their age.
CACHE_CATEGORIES: tuple[str, ...] = (
    CATEGORY_TTS_CUE_CACHE,
    CATEGORY_TRANSLATION_CACHE,
    CATEGORY_WORKSPACE_SCRATCH,
    CATEGORY_TEMP_FILES,
    CATEGORY_RENDER_PREVIEWS,
)
DEFAULT_AUTO_CATEGORIES: tuple[str, ...] = CACHE_CATEGORIES
_STEM_SUFFIXES = (".instrumental.m4a", ".music.m4a", ".sfx.m4a", ".dialogue.m4a")
_INPAINT_INFIX = ".inpaint."
_KEEP_IN_CUE_CACHE = {"qc_report.json"}

_fs_lock = threading.Lock()


class DiskCleanerError(RuntimeError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class CleanupPolicy:
    enabled: bool
    retention_hours: float
    trash_retention_hours: float
    max_intermediate_gb: float
    auto_categories: list[str] = field(default_factory=lambda: list(DEFAULT_AUTO_CATEGORIES))

    def to_json(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "retentionHours": self.retention_hours,
            "trashRetentionHours": self.trash_retention_hours,
            "maxIntermediateGb": self.max_intermediate_gb,
            "autoCategories": list(self.auto_categories),
        }


@dataclass(slots=True)
class CleanupCandidate:
    category: str
    path: Path
    root: str  # "data" | "workspace" | "temp"
    size_bytes: int
    newest_mtime: float

    def age_hours(self, now: float) -> float:
        return max(0.0, (now - self.newest_mtime) / 3600.0)


# ---------------------------------------------------------------------------
# Paths & policy
# ---------------------------------------------------------------------------


def data_root() -> Path:
    return Path(settings.MEDIA_DATA_DIR).resolve()


def workspace_root() -> Path:
    return Path(settings.MEDIA_WORKSPACE_DIR).resolve()


def temp_root() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def trash_root() -> Path:
    return data_root() / TRASH_DIRNAME


def _policy_path() -> Path:
    return data_root() / POLICY_FILENAME


def default_policy() -> CleanupPolicy:
    return CleanupPolicy(
        enabled=bool(settings.DISK_CLEANER_ENABLED),
        retention_hours=float(settings.DISK_CLEANER_RETENTION_HOURS),
        trash_retention_hours=float(settings.DISK_CLEANER_TRASH_RETENTION_HOURS),
        max_intermediate_gb=float(settings.DISK_CLEANER_MAX_INTERMEDIATE_GB),
    )


def _sanitize_categories(values: Iterable[object]) -> list[str]:
    out: list[str] = []
    for value in values:
        key = str(value or "").strip()
        if key in CATEGORY_LABELS and key not in out:
            out.append(key)
    return out


def load_policy() -> CleanupPolicy:
    """Machine-local policy (stored next to the data it governs); env settings are the defaults."""
    policy = default_policy()
    try:
        raw = json.loads(_policy_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return policy
    if not isinstance(raw, dict):
        return policy
    return _apply_policy_patch(policy, raw)


def _apply_policy_patch(policy: CleanupPolicy, patch: dict[str, object]) -> CleanupPolicy:
    if isinstance(patch.get("enabled"), bool):
        policy.enabled = bool(patch["enabled"])
    for key, attr, lo, hi in (
        ("retentionHours", "retention_hours", 1.0, 24.0 * 365),
        ("trashRetentionHours", "trash_retention_hours", 1.0, 24.0 * 365),
        ("maxIntermediateGb", "max_intermediate_gb", 0.0, 100_000.0),
    ):
        value = patch.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            setattr(policy, attr, max(lo, min(hi, float(value))))
    if isinstance(patch.get("autoCategories"), list):
        policy.auto_categories = _sanitize_categories(patch["autoCategories"])  # type: ignore[arg-type]
    return policy


def save_policy(patch: dict[str, object]) -> CleanupPolicy:
    policy = _apply_policy_patch(load_policy(), patch)
    path = _policy_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(policy.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return policy


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------


def _measure(path: Path) -> tuple[int, float]:
    """Return (total bytes, newest mtime) for a file or directory tree (symlinks not followed)."""
    try:
        if path.is_symlink():
            return 0, 0.0
        if path.is_file():
            st = path.stat()
            return int(st.st_size), float(st.st_mtime)
    except OSError:
        return 0, 0.0
    total = 0
    newest = 0.0
    try:
        newest = float(path.stat().st_mtime)
    except OSError:
        pass
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        for name in filenames:
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            total += int(st.st_size)
            newest = max(newest, float(st.st_mtime))
        for name in dirnames:
            try:
                newest = max(newest, float(os.lstat(os.path.join(dirpath, name)).st_mtime))
            except OSError:
                continue
    return total, newest


def _children(path: Path) -> list[Path]:
    try:
        return sorted(p for p in path.iterdir())
    except OSError:
        return []


def _candidate(category: str, path: Path, root: str) -> CleanupCandidate | None:
    size, newest = _measure(path)
    if size <= 0 and newest <= 0:
        return None
    return CleanupCandidate(category=category, path=path, root=root, size_bytes=size, newest_mtime=newest)


def _iter_tts_cue_cache(root: Path) -> Iterator[CleanupCandidate]:
    narration_root = root / ".narration"
    for task_dir in _children(narration_root):
        cache_dir = task_dir / ".cache"
        if not task_dir.is_dir() or not cache_dir.is_dir():
            continue
        for market_dir in _children(cache_dir):
            if not market_dir.is_dir():
                continue
            for entry in _children(market_dir):
                if entry.name in _KEEP_IN_CUE_CACHE:
                    continue
                item = _candidate(CATEGORY_TTS_CUE_CACHE, entry, "data")
                if item is not None:
                    yield item


def _iter_translation_cache(root: Path) -> Iterator[CleanupCandidate]:
    for task_dir in _children(root / ".translation-cache"):
        if task_dir.is_dir():
            item = _candidate(CATEGORY_TRANSLATION_CACHE, task_dir, "data")
            if item is not None:
                yield item


def _iter_video_folders(root: Path) -> Iterator[Path]:
    for entry in _children(root):
        if entry.name.startswith(".") or not entry.is_dir() or entry.is_symlink():
            continue
        yield entry


def _iter_separation_stems(root: Path) -> Iterator[CleanupCandidate]:
    for folder in _iter_video_folders(root):
        for entry in _children(folder):
            if entry.is_file() and entry.name.lower().endswith(_STEM_SUFFIXES):
                item = _candidate(CATEGORY_SEPARATION_STEMS, entry, "data")
                if item is not None:
                    yield item


def _iter_inpaint_cache(root: Path) -> Iterator[CleanupCandidate]:
    for folder in _iter_video_folders(root):
        for entry in _children(folder):
            name = entry.name.lower()
            if entry.is_file() and _INPAINT_INFIX in name and name.endswith(".mp4"):
                item = _candidate(CATEGORY_INPAINT_CACHE, entry, "data")
                if item is not None:
                    yield item


def _iter_temp_files(root: Path) -> Iterator[CleanupCandidate]:
    for folder in [root, *_iter_video_folders(root)]:
        for entry in _children(folder):
            name = entry.name.lower()
            if entry.is_file() and (name.endswith(".tmp") or name.endswith(".part")):
                item = _candidate(CATEGORY_TEMP_FILES, entry, "data")
                if item is not None:
                    yield item


def _iter_workspace_scratch(ws: Path) -> Iterator[CleanupCandidate]:
    for task_dir in _children(ws / "tasks"):
        if task_dir.is_dir():
            item = _candidate(CATEGORY_WORKSPACE_SCRATCH, task_dir, "workspace")
            if item is not None:
                yield item
    for upload in _children(ws / "uploads"):
        if upload.is_file():
            item = _candidate(CATEGORY_WORKSPACE_SCRATCH, upload, "workspace")
            if item is not None:
                yield item


def _iter_render_previews(tmp: Path) -> Iterator[CleanupCandidate]:
    for entry in _children(tmp):
        if entry.name.startswith("nozvi_preview_") and entry.is_dir():
            item = _candidate(CATEGORY_RENDER_PREVIEWS, entry, "temp")
            if item is not None:
                yield item


def scan_candidates(categories: Iterable[str] | None = None) -> list[CleanupCandidate]:
    wanted = set(_sanitize_categories(categories)) if categories is not None else set(ALL_CATEGORIES)
    root = data_root()
    found: list[CleanupCandidate] = []
    scanners = (
        (CATEGORY_TTS_CUE_CACHE, lambda: _iter_tts_cue_cache(root)),
        (CATEGORY_TRANSLATION_CACHE, lambda: _iter_translation_cache(root)),
        (CATEGORY_SEPARATION_STEMS, lambda: _iter_separation_stems(root)),
        (CATEGORY_INPAINT_CACHE, lambda: _iter_inpaint_cache(root)),
        (CATEGORY_TEMP_FILES, lambda: _iter_temp_files(root)),
        (CATEGORY_WORKSPACE_SCRATCH, lambda: _iter_workspace_scratch(workspace_root())),
        (CATEGORY_RENDER_PREVIEWS, lambda: _iter_render_previews(temp_root())),
    )
    for category, scanner in scanners:
        if category in wanted:
            found.extend(scanner())
    return found


def _min_age_hours(category: str, policy: CleanupPolicy) -> float:
    if category == CATEGORY_TEMP_FILES:
        return min(policy.retention_hours, TEMP_FILE_MIN_AGE_HOURS) if policy.retention_hours else TEMP_FILE_MIN_AGE_HOURS
    return policy.retention_hours


def select_for_cleanup(
    candidates: list[CleanupCandidate],
    policy: CleanupPolicy,
    *,
    now: float | None = None,
) -> list[CleanupCandidate]:
    """Age-expired items, plus the oldest remaining items while total size exceeds the cap.

    Items touched within the last hour are never selected (they may belong to a running job).
    """
    current = time.time() if now is None else now
    protect_cutoff = current - ACTIVE_PROTECT_SECONDS
    selected: list[CleanupCandidate] = []
    remaining: list[CleanupCandidate] = []
    for item in candidates:
        if item.newest_mtime > protect_cutoff:
            continue
        if item.age_hours(current) >= _min_age_hours(item.category, policy):
            selected.append(item)
        else:
            remaining.append(item)

    cap_bytes = int(policy.max_intermediate_gb * 1024**3)
    if cap_bytes > 0:
        total = sum(c.size_bytes for c in candidates) - sum(c.size_bytes for c in selected)
        for item in sorted(remaining, key=lambda c: c.newest_mtime):
            if total <= cap_bytes:
                break
            selected.append(item)
            total -= item.size_bytes
    return selected


# ---------------------------------------------------------------------------
# Trash
# ---------------------------------------------------------------------------


def _safe_relative(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise DiskCleanerError("Đường dẫn nằm ngoài vùng dữ liệu được phép dọn.", 400)
    rel = resolved.relative_to(root)
    if rel.parts and rel.parts[0] == TRASH_DIRNAME:
        raise DiskCleanerError("Không thể dọn chính thùng rác.", 400)
    return rel


def _move(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dest)
    except OSError:
        shutil.move(str(src), str(dest))


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=False)
    else:
        path.unlink(missing_ok=True)


def _move_to_trash(item: CleanupCandidate, *, reason: str) -> dict[str, object]:
    root = data_root()
    rel = _safe_relative(item.path, root)
    entry_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    entry_dir = trash_root() / entry_id
    _move(item.path, entry_dir / PAYLOAD_DIRNAME / item.path.name)
    manifest = {
        "id": entry_id,
        "category": item.category,
        "originalPath": rel.as_posix(),
        "sizeBytes": item.size_bytes,
        "isDir": (entry_dir / PAYLOAD_DIRNAME / item.path.name).is_dir(),
        "trashedAt": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    }
    (entry_dir / ENTRY_MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return manifest


def _read_entry(entry_dir: Path) -> dict[str, object] | None:
    try:
        data = json.loads((entry_dir / ENTRY_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("id") != entry_dir.name:
        return None
    return data


def _entry_dir(entry_id: str) -> Path:
    if not entry_id or "/" in entry_id or "\\" in entry_id or entry_id.startswith("."):
        raise DiskCleanerError("Mã mục trong thùng rác không hợp lệ.", 400)
    path = trash_root() / entry_id
    if not path.is_dir() or _read_entry(path) is None:
        raise DiskCleanerError("Không tìm thấy mục này trong thùng rác.", 404)
    return path


def list_trash() -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for entry_dir in _children(trash_root()):
        if entry_dir.is_dir():
            data = _read_entry(entry_dir)
            if data is not None:
                entries.append({**data, "label": CATEGORY_LABELS.get(str(data.get("category")), "")})
    entries.sort(key=lambda e: str(e.get("trashedAt", "")), reverse=True)
    return entries


def restore_trash_entry(entry_id: str) -> dict[str, object]:
    with _fs_lock:
        entry_dir = _entry_dir(entry_id)
        data = _read_entry(entry_dir) or {}
        root = data_root()
        dest = (root / str(data.get("originalPath", ""))).resolve()
        if not dest.is_relative_to(root) or dest == root:
            raise DiskCleanerError("Đường dẫn khôi phục không hợp lệ.", 400)
        if dest.exists():
            raise DiskCleanerError("Vị trí cũ đã có dữ liệu mới, không thể khôi phục đè.", 409)
        payload = entry_dir / PAYLOAD_DIRNAME / dest.name
        if not payload.exists():
            raise DiskCleanerError("Dữ liệu trong thùng rác đã bị mất.", 410)
        _move(payload, dest)
        shutil.rmtree(entry_dir, ignore_errors=True)
        return data


def delete_trash_entry(entry_id: str) -> dict[str, object]:
    with _fs_lock:
        entry_dir = _entry_dir(entry_id)
        data = _read_entry(entry_dir) or {}
        shutil.rmtree(entry_dir, ignore_errors=True)
        return data


def purge_trash(*, older_than_hours: float | None = None, now: float | None = None) -> dict[str, int]:
    """Permanently delete trash entries (all, or older than the given age)."""
    current = time.time() if now is None else now
    removed = 0
    freed = 0
    with _fs_lock:
        for entry_dir in _children(trash_root()):
            data = _read_entry(entry_dir) if entry_dir.is_dir() else None
            if data is None:
                continue
            if older_than_hours is not None:
                try:
                    trashed = datetime.fromisoformat(str(data.get("trashedAt"))).timestamp()
                except ValueError:
                    trashed = 0.0
                if (current - trashed) / 3600.0 < older_than_hours:
                    continue
            freed += int(data.get("sizeBytes") or 0)
            shutil.rmtree(entry_dir, ignore_errors=True)
            removed += 1
    return {"removed": removed, "freedBytes": freed}


# ---------------------------------------------------------------------------
# Cleanup & report
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class CleanupResult:
    dry_run: bool
    items: int = 0
    bytes: int = 0
    trashed: int = 0
    deleted: int = 0
    errors: list[str] = field(default_factory=list)
    by_category: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_json(self) -> dict[str, object]:
        data = asdict(self)
        return {
            "dryRun": data["dry_run"],
            "items": data["items"],
            "bytes": data["bytes"],
            "trashed": data["trashed"],
            "deleted": data["deleted"],
            "errors": data["errors"],
            "byCategory": data["by_category"],
        }


def run_cleanup(
    *,
    categories: Iterable[str] | None = None,
    dry_run: bool = False,
    use_trash: bool = True,
    ignore_age: bool = False,
    reason: str = "manual",
    policy: CleanupPolicy | None = None,
    now: float | None = None,
) -> CleanupResult:
    active_policy = policy or load_policy()
    wanted = _sanitize_categories(categories) if categories is not None else list(active_policy.auto_categories)
    candidates = scan_candidates(wanted)
    if ignore_age:
        current = time.time() if now is None else now
        selected = [c for c in candidates if c.newest_mtime <= current - ACTIVE_PROTECT_SECONDS]
    else:
        selected = select_for_cleanup(candidates, active_policy, now=now)

    result = CleanupResult(dry_run=dry_run)
    with _fs_lock:
        for item in selected:
            bucket = result.by_category.setdefault(item.category, {"items": 0, "bytes": 0})
            if not dry_run:
                try:
                    if item.root == "data" and use_trash:
                        _move_to_trash(item, reason=reason)
                        result.trashed += 1
                    else:
                        if item.root == "data":
                            _safe_relative(item.path, data_root())
                        _remove(item.path)
                        result.deleted += 1
                except (OSError, DiskCleanerError) as exc:
                    result.errors.append(f"{item.path.name}: {exc}")
                    continue
            bucket["items"] += 1
            bucket["bytes"] += item.size_bytes
            result.items += 1
            result.bytes += item.size_bytes
    if not dry_run and result.items:
        logger.info(
            "Disk cleaner (%s) freed %d item(s), %.1f MB (trashed=%d deleted=%d errors=%d)",
            reason,
            result.items,
            result.bytes / 1024**2,
            result.trashed,
            result.deleted,
            len(result.errors),
        )
    return result


def storage_report(*, now: float | None = None) -> dict[str, object]:
    policy = load_policy()
    candidates = scan_candidates()
    reclaimable = {id(c) for c in select_for_cleanup(candidates, policy, now=now) if c.category in policy.auto_categories}
    categories: list[dict[str, object]] = []
    for category in ALL_CATEGORIES:
        items = [c for c in candidates if c.category == category]
        categories.append(
            {
                "id": category,
                "label": CATEGORY_LABELS[category],
                "items": len(items),
                "bytes": sum(c.size_bytes for c in items),
                "reclaimableBytes": sum(c.size_bytes for c in items if id(c) in reclaimable),
                "auto": category in policy.auto_categories,
            }
        )
    trash = list_trash()
    disk: dict[str, int] = {}
    try:
        usage = shutil.disk_usage(data_root() if data_root().exists() else data_root().parent)
        disk = {"totalBytes": int(usage.total), "usedBytes": int(usage.used), "freeBytes": int(usage.free)}
    except OSError:
        pass
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "disk": disk,
        "intermediateBytes": sum(c.size_bytes for c in candidates),
        "categories": categories,
        "trash": {
            "entries": len(trash),
            "bytes": sum(int(e.get("sizeBytes") or 0) for e in trash),
        },
        "policy": policy.to_json(),
    }


async def run_scheduled_cleanup_once() -> CleanupResult | None:
    policy = load_policy()
    if not policy.enabled:
        return None
    result = await asyncio.to_thread(run_cleanup, reason="auto", policy=policy)
    await asyncio.to_thread(purge_trash, older_than_hours=policy.trash_retention_hours)
    return result


async def disk_cleaner_loop(stop_event: asyncio.Event) -> None:
    """Background loop: first pass after 2 minutes, then every DISK_CLEANER_INTERVAL_MINUTES."""
    delay = 120.0
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
            return
        except asyncio.TimeoutError:
            pass
        try:
            await run_scheduled_cleanup_once()
        except Exception as exc:  # noqa: BLE001 - never let housekeeping kill the API
            logger.warning("Scheduled disk cleanup failed: %s", exc)
        delay = float(settings.DISK_CLEANER_INTERVAL_MINUTES) * 60.0
