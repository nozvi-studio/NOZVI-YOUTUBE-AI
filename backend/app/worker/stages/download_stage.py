"""Step 1 media acquisition: resolve local uploads or download the Drive source video."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
import inspect
import logging
import os
from pathlib import Path
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import database, local_db
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import disk_ledger
from backend.app.modules.drive import drive_client
from backend.app.modules.drive import drive_provider
from backend.app.shared import media_processor
from backend.app.modules.pipeline import monitoring_service
from backend.app.worker.job_queue import _fenced_update_task
from backend.app.worker.state import (
    ScratchDiskBusyError,
    TaskLeaseLostError,
    TaskStageTimings,
    _get_drive_download_semaphore,
    sanitize_sensitive_log_text,
)

# Logger name kept from the pre-split srt_stage module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.stages.srt_stage")


async def _call_drive_with_token_refresh(
    *,
    provider: drive_provider.PersonalOAuthDriveProvider,
    user_id: UUID,
    token_holder: dict[str, str],
    call: Callable[[str], Awaitable[Any]],
) -> Any:
    """Invoke a Drive REST helper, refreshing the short-lived access token once on 401."""
    try:
        return await call(token_holder["token"])
    except drive_client.DriveAccessTokenExpiredError:
        async with database.AsyncSessionLocal() as refresh_db:
            fresh_token = await provider.get_access_token(user_id, refresh_db)
            await refresh_db.commit()
        token_holder["token"] = fresh_token
        return await call(fresh_token)


async def _acquire_media_source(
    *,
    db: AsyncSession,
    task: DubTask,
    worker_id: UUID,
    attempts: int,
    workspace_dir: Path,
    task_dir: Path,
    lost_lease_event: asyncio.Event,
    reserved_state: dict[str, bool],
    provider: drive_provider.PersonalOAuthDriveProvider,
    on_download_finished: Callable[[], None] | None = None,
    timings: TaskStageTimings | None = None,
) -> Path:
    data_dir = Path(config_module.settings.MEDIA_DATA_DIR)
    video_path = media_processor.resolve_video_file_path(
        data_dir,
        task.file_name,
    )

    if task.source_type != "gdrive":
        if video_path.is_file():
            return video_path
        legacy_path = workspace_dir / "uploads" / f"{task.id}.mp4"
        if legacy_path.is_file():
            video_path.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(os.replace, str(legacy_path), str(video_path))
            return video_path
        raise media_processor.MediaPipelineError(
            "corrupt_media",
            "Không tìm thấy file video tải lên từ máy tính để xử lý.",
        )

    if not task.source_drive_file_id:
        if on_download_finished is not None:
            on_download_finished()
        raise media_processor.MediaPipelineError(
            "corrupt_media",
            "Thiếu mã file video nguồn trên Google Drive.",
        )

    video_path.parent.mkdir(parents=True, exist_ok=True)
    if video_path.is_file() and video_path.stat().st_size > 0:
        if on_download_finished is not None:
            on_download_finished()
        return video_path

    source_path = video_path

    try:
        async with _get_drive_download_semaphore():
            if local_db.is_sqlite_session(db):
                async with database.AsyncSessionLocal() as cloud_drive_db:
                    access_token = await provider.get_access_token(task.user_id, cloud_drive_db)
                    await cloud_drive_db.commit()
            else:
                access_token = await provider.get_access_token(task.user_id, db)
                await db.commit()
            token_holder = {"token": access_token}

            expected_size = int(task.file_size or 0)
            if expected_size <= 1:
                raw_size = 0
                try:
                    meta = await _call_drive_with_token_refresh(
                        provider=provider,
                        user_id=task.user_id,
                        token_holder=token_holder,
                        call=lambda tok: drive_client.fetch_drive_file_metadata(
                            tok, task.source_drive_file_id
                        ),
                    )
                    raw_size = int(meta.get("size") or 0)
                except (
                    drive_client.DriveTokenRevokedError,
                    drive_client.DriveQuotaExceededError,
                    FileNotFoundError,
                ):
                    raise
                except Exception as meta_err:
                    logger.warning(
                        "Failed to fetch Drive metadata fallback for task %s (%s): %s",
                        task.id,
                        type(meta_err).__name__,
                        sanitize_sensitive_log_text(meta_err),
                    )
                    raw_size = 0
                if raw_size > 0:
                    expected_size = raw_size
                    await _fenced_update_task(
                        db,
                        task,
                        worker_id=worker_id,
                        attempts=attempts,
                        lost_lease_event=lost_lease_event,
                        values={"file_size": raw_size},
                        emit_sse=False,
                    )

            if expected_size > 0:
                if disk_ledger.shared_disk_ledger.can_reserve(expected_size):
                    try:
                        disk_ledger.shared_disk_ledger.reserve(task.id, expected_size)
                        reserved_state["reserved"] = True
                    except OSError as err:
                        if disk_ledger.shared_disk_ledger.exceeds_physical_capacity(expected_size):
                            raise media_processor.MediaPipelineError(
                                "disk_capacity_exceeded",
                                "Dung lượng video vượt quá không gian trống vật lý của máy chủ xử lý.",
                            ) from err
                        raise ScratchDiskBusyError(
                            "Ổ đĩa xử lý tạm thời đang bận bởi các tác vụ khác."
                        ) from err
                elif config_module.settings.APP_ENV == "production":
                    if disk_ledger.shared_disk_ledger.exceeds_physical_capacity(expected_size):
                        raise media_processor.MediaPipelineError(
                            "disk_capacity_exceeded",
                            "Dung lượng video vượt quá không gian trống vật lý của máy chủ xử lý.",
                        )
                    raise ScratchDiskBusyError(
                        "Ổ đĩa xử lý tạm thời đang bận bởi các tác vụ khác."
                    )

            await _fenced_update_task(
                db,
                task,
                worker_id=worker_id,
                attempts=attempts,
                lost_lease_event=lost_lease_event,
                values={"status": "downloading"},
                emit_sse=(task.status != "downloading"),
            )

            download_db_lock = asyncio.Lock()
            dl_telemetry_started = time.monotonic()
            dl_telemetry_last_ts = 0.0
            dl_telemetry_last_bytes = 0

            async def _on_download_progress(done_bytes: int, total_bytes: int) -> None:
                nonlocal dl_telemetry_last_ts, dl_telemetry_last_bytes
                if lost_lease_event.is_set():
                    raise TaskLeaseLostError(f"Task {task.id} cancelled during download")
                now_m = time.monotonic()
                if (
                    dl_telemetry_last_ts == 0.0
                    or (now_m - dl_telemetry_last_ts) >= 0.5
                    or (total_bytes > 0 and done_bytes >= total_bytes)
                ):
                    dt_window = now_m - dl_telemetry_last_ts if dl_telemetry_last_ts > 0 else 0.0
                    if dt_window >= 0.25 and done_bytes >= dl_telemetry_last_bytes:
                        speed_bps = (done_bytes - dl_telemetry_last_bytes) / dt_window
                    else:
                        speed_bps = done_bytes / max(0.05, now_m - dl_telemetry_started)
                    eta_sec = (
                        int((total_bytes - done_bytes) / speed_bps)
                        if speed_bps > 0 and total_bytes > done_bytes
                        else None
                    )
                    monitoring_service.record_task_telemetry(
                        task.id,
                        phase="downloading",
                        speed_bps=speed_bps,
                        downloaded_bytes=done_bytes,
                        total_bytes=total_bytes or expected_size,
                        eta_seconds=eta_sec,
                    )
                    dl_telemetry_last_ts = now_m
                    dl_telemetry_last_bytes = done_bytes

                pct = min(30, int((done_bytes / total_bytes) * 30)) if total_bytes > 0 else 15
                if pct > (task.progress_pct or 0):
                    async with download_db_lock:
                        if lost_lease_event.is_set():
                            raise TaskLeaseLostError(
                                f"Task {task.id} cancelled during download"
                            )
                        if pct > (task.progress_pct or 0):
                            await _fenced_update_task(
                                db,
                                task,
                                worker_id=worker_id,
                                attempts=attempts,
                                lost_lease_event=lost_lease_event,
                                values={"progress_pct": pct},
                                emit_sse=True,
                            )

            async def _refresh_drive_token() -> str:
                async with database.AsyncSessionLocal() as token_db:
                    fresh = await provider.get_access_token(task.user_id, token_db)
                    await token_db.commit()
                token_holder["token"] = fresh
                return fresh

            dl_fn = drive_client.download_drive_file_resumable
            dl_kwargs: dict[str, Any] = {"on_progress": _on_download_progress}
            if "refresh_access_token" in inspect.signature(dl_fn).parameters:
                dl_kwargs["refresh_access_token"] = _refresh_drive_token

            dl_started = time.monotonic()
            dl_elapsed_s: float | None = None
            try:
                await dl_fn(
                    token_holder["token"],
                    task.source_drive_file_id,
                    source_path,
                    expected_size,
                    **dl_kwargs,
                )
                dl_elapsed_s = max(0.0, time.monotonic() - dl_started)
            finally:
                if timings is not None:
                    timings.download_s = (
                        dl_elapsed_s
                        if dl_elapsed_s is not None
                        else max(0.0, time.monotonic() - dl_started)
                    )

            actual_bytes = max(0, expected_size)
            if source_path.is_file():
                with suppress(OSError):
                    file_bytes = int(source_path.stat().st_size)
                    if file_bytes > 0:
                        actual_bytes = file_bytes
            throughput_mb_s = (
                (actual_bytes / (1024 * 1024)) / dl_elapsed_s
                if dl_elapsed_s > 0 and actual_bytes > 0
                else 0.0
            )
            if timings is not None:
                timings.download_bytes = actual_bytes
                timings.throughput_mb_s = throughput_mb_s
            logger.info(
                "event=stage_completed stage=download task_id=%s batch_id=%s source_type=gdrive "
                "file_size_bytes=%d elapsed_s=%.3f throughput_mb_s=%.2f",
                task.id,
                task.batch_id,
                actual_bytes,
                dl_elapsed_s,
                throughput_mb_s,
            )
    finally:
        if on_download_finished is not None:
            on_download_finished()
    return source_path
