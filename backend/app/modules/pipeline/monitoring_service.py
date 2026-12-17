from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any
from uuid import UUID

try:
    import psutil
except ImportError:  # pragma: no cover - optional fallback
    psutil = None  # type: ignore[assignment]

from backend.app.core import config as config_module

_RESOURCE_CACHE_TTL_SECONDS = 2.0
_WORKSPACE_SIZE_TTL_SECONDS = 15.0
_TELEMETRY_FRESHNESS_SECONDS = 25.0

_metrics_lock = threading.Lock()
_resource_cache: tuple[float, dict[str, Any]] | None = None
_workspace_size_cache: tuple[float, int] = (0.0, 0)
_cpu_primed = False

ACTIVE_TASK_STATUSES = (
    "uploading",
    "queued",
    "downloading",
    "extracting",
    "transcribing",
    "uploading_output",
)

_STATUS_STAGE_LABELS: dict[str, str] = {
    "uploading": "Đang tải video lên máy chủ...",
    "queued": "Đang chờ trong hàng đợi xử lý...",
    "downloading": "Đang tải video từ Google Drive...",
    "extracting": "Đang tách âm thanh từ video...",
    "transcribing": "Đang nhận diện giọng nói và tạo SRT...",
    "uploading_output": "Đang lưu phụ đề SRT vào thư mục data...",
}


def _telemetry_path(task_id: UUID | str) -> Path:
    workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR).resolve()
    return workspace_dir / ".telemetry" / f"{task_id}.json"


def record_task_telemetry(
    task_id: UUID | str,
    *,
    phase: str,
    speed_bps: float | None = None,
    downloaded_bytes: int | None = None,
    total_bytes: int | None = None,
    completed_chunks: int | None = None,
    total_chunks: int | None = None,
    srt_chunks_per_min: float | None = None,
    srt_avg_sec_per_chunk: float | None = None,
    eta_seconds: int | None = None,
    now_epoch: float | None = None,
) -> None:
    """Persist lightweight live transfer/SRT speed telemetry for cross-process monitoring."""
    path = _telemetry_path(task_id)
    payload: dict[str, Any] = {
        "phase": phase,
        "updatedAt": float(now_epoch if now_epoch is not None else time.time()),
    }
    if speed_bps is not None:
        payload["speedBps"] = round(max(0.0, float(speed_bps)), 1)
    if downloaded_bytes is not None:
        payload["downloadedBytes"] = max(0, int(downloaded_bytes))
    if total_bytes is not None:
        payload["totalBytes"] = max(0, int(total_bytes))
    if completed_chunks is not None:
        payload["completedChunks"] = max(0, int(completed_chunks))
    if total_chunks is not None:
        payload["totalChunks"] = max(0, int(total_chunks))
    if srt_chunks_per_min is not None:
        payload["srtChunksPerMin"] = round(max(0.0, float(srt_chunks_per_min)), 2)
    if srt_avg_sec_per_chunk is not None:
        payload["srtAvgSecPerChunk"] = round(max(0.0, float(srt_avg_sec_per_chunk)), 1)
    if eta_seconds is not None:
        payload["etaSeconds"] = max(0, int(eta_seconds))

    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(str(tmp), str(path))
    except OSError:
        with suppress(OSError):
            if tmp.exists():
                tmp.unlink()


def read_task_telemetry(
    task_id: UUID | str,
    *,
    now_epoch: float | None = None,
) -> dict[str, Any] | None:
    """Read live task telemetry if present and fresh (within 25 seconds)."""
    path = _telemetry_path(task_id)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    updated_at = float(raw.get("updatedAt") or 0.0)
    now = float(now_epoch if now_epoch is not None else time.time())
    if updated_at <= 0 or (now - updated_at) > _TELEMETRY_FRESHNESS_SECONDS:
        return None
    return raw


def clear_task_telemetry(task_id: UUID | str) -> None:
    """Remove per-task live telemetry file when task completes, fails, cancels, or is deleted."""
    with suppress(OSError):
        _telemetry_path(task_id).unlink(missing_ok=True)


def _dir_size_bytes(directory: Path) -> int:
    total = 0
    if not directory.exists():
        return 0
    for root, _dirs, files in os.walk(directory):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                continue
    return total


def _get_workspace_bytes(workspace_dir: Path, data_dir: Path, now: float) -> int:
    global _workspace_size_cache
    cached_ts, cached_bytes = _workspace_size_cache
    if cached_ts > 0 and (now - cached_ts) < _WORKSPACE_SIZE_TTL_SECONDS:
        return cached_bytes

    total = _dir_size_bytes(workspace_dir)
    if data_dir != workspace_dir:
        total += _dir_size_bytes(data_dir)
    _workspace_size_cache = (now, total)
    return total


def collect_system_resources(*, force_refresh: bool = False) -> dict[str, Any]:
    """Collect host CPU, RAM, Disk, and workspace storage metrics safely across threads."""
    global _cpu_primed, _resource_cache
    with _metrics_lock:
        now = time.monotonic()
        if (
            not force_refresh
            and _resource_cache is not None
            and (now - _resource_cache[0]) < _RESOURCE_CACHE_TTL_SECONDS
        ):
            return dict(_resource_cache[1])

        workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR).resolve()
        data_dir = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
        disk_target = workspace_dir if workspace_dir.exists() else workspace_dir.parent
        if not disk_target.exists():
            disk_target = Path.cwd()

        cpu_cores = os.cpu_count() or 1
        cpu_percent = 0.0
        ram_used = 0
        ram_total = 0
        ram_percent = 0.0

        if psutil is not None:
            if not _cpu_primed:
                psutil.cpu_percent(interval=None)
                _cpu_primed = True
            cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
            vm = psutil.virtual_memory()
            ram_used = int(vm.used)
            ram_total = int(vm.total)
            ram_percent = round(float(vm.percent), 1)

        try:
            du = shutil.disk_usage(disk_target)
            disk_total = int(du.total)
            disk_used = int(du.used)
            disk_free = int(du.free)
            disk_percent = (
                round((disk_used / disk_total) * 100.0, 1) if disk_total > 0 else 0.0
            )
        except OSError:
            disk_total = disk_used = disk_free = 0
            disk_percent = 0.0

        workspace_bytes = _get_workspace_bytes(workspace_dir, data_dir, now)

        payload = {
            "cpuPercent": cpu_percent,
            "cpuCores": cpu_cores,
            "ramUsedBytes": ram_used,
            "ramTotalBytes": ram_total,
            "ramPercent": ram_percent,
            "diskUsedBytes": disk_used,
            "diskTotalBytes": disk_total,
            "diskFreeBytes": disk_free,
            "diskPercent": disk_percent,
            "workspaceBytes": workspace_bytes,
        }
        _resource_cache = (now, payload)
        return dict(payload)


def extract_active_job_metrics(
    task: Any,
    *,
    completed_chunks: int = 0,
    total_chunks: int = 0,
    telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build monitoring payload for one active Phase 3 DubTask row with live telemetry."""
    status = str(getattr(task, "status", "queued") or "queued")
    progress_pct = max(0, min(100, int(getattr(task, "progress_pct", 0) or 0)))

    if status == "uploading":
        phase = "uploading"
    elif status == "downloading":
        phase = "downloading"
    elif status in {"extracting", "transcribing", "uploading_output"}:
        phase = "extracting"
    else:
        phase = "queued"

    live = telemetry if telemetry is not None else read_task_telemetry(task.id)
    live_matches_phase = isinstance(live, dict) and live.get("phase") == phase

    eff_completed_chunks = int(completed_chunks)
    eff_total_chunks = int(total_chunks)
    if live_matches_phase:
        eff_completed_chunks = max(
            eff_completed_chunks, int(live.get("completedChunks") or 0)
        )
        eff_total_chunks = max(eff_total_chunks, int(live.get("totalChunks") or 0))

    stage_label = _STATUS_STAGE_LABELS.get(status, "Đang xử lý...")
    if status == "transcribing" and eff_total_chunks > 0:
        stage_label = f"Đang tách SRT ({eff_completed_chunks}/{eff_total_chunks} đoạn)..."

    file_size = int(getattr(task, "file_size", 0) or 0)
    speed_bps = float(live.get("speedBps") or 0.0) if live_matches_phase else 0.0
    downloaded_bytes = (
        int(live.get("downloadedBytes") or 0) if live_matches_phase else 0
    )
    total_bytes = (
        int(live.get("totalBytes") or 0) if live_matches_phase else 0
    ) or file_size
    srt_chunks_per_min = (
        float(live.get("srtChunksPerMin") or 0.0) if live_matches_phase else 0.0
    )
    srt_avg_sec_per_chunk = (
        float(live.get("srtAvgSecPerChunk") or 0.0) if live_matches_phase else 0.0
    )
    eta_raw = live.get("etaSeconds") if live_matches_phase else None
    eta_seconds = int(eta_raw) if isinstance(eta_raw, (int, float)) else None

    if phase == "uploading" and total_bytes > 0 and downloaded_bytes > 0:
        upload_pct = min(30, int((downloaded_bytes / total_bytes) * 30))
        progress_pct = max(progress_pct, upload_pct)

    return {
        "id": str(task.id),
        "title": str(getattr(task, "file_name", "") or "Video"),
        "sourceType": str(getattr(task, "source_type", "gdrive") or "gdrive"),
        "phase": phase,
        "uploadStatus": status if status in {"uploading", "downloading"} else "ready",
        "srtStatus": status,
        "srtProgress": progress_pct,
        "srtStageLabel": stage_label,
        "speedBps": round(speed_bps, 1),
        "downloadedBytes": downloaded_bytes,
        "totalBytes": total_bytes,
        "completedChunks": eff_completed_chunks,
        "totalChunks": eff_total_chunks,
        "srtChunksPerMin": round(srt_chunks_per_min, 2),
        "srtAvgSecPerChunk": round(srt_avg_sec_per_chunk, 1),
        "etaSeconds": eta_seconds,
    }
