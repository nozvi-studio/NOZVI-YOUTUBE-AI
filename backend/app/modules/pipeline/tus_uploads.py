import asyncio
from collections import defaultdict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tuspyserver import create_tus_router
from tuspyserver.storage.local import LocalFileStorage

from backend.app.core import config as config_module
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import disk_ledger
from backend.app.shared import media_processor
from backend.app.modules.pipeline import monitoring_service


TUS_CORS_EXPOSE_HEADERS: tuple[str, ...] = (
    "Location",
    "Upload-Offset",
    "Upload-Length",
    "Tus-Resumable",
    "Tus-Version",
    "Tus-Extension",
    "Tus-Max-Size",
    "Upload-Expires",
    "Upload-Metadata",
)


def _tus_staging_dir(*, ensure_exists: bool = True) -> Path:
    path = Path(config_module.settings.MEDIA_WORKSPACE_DIR) / "tus_staging"
    if ensure_exists:
        path.mkdir(parents=True, exist_ok=True)
    return path


class AsyncWorkspaceTusStorage(LocalFileStorage):
    """Dynamic-workspace async TusStorage safe on both POSIX and Windows."""

    def __init__(self) -> None:
        self._pending: dict[str, bytearray] = defaultdict(bytearray)

    @property
    def files_dir(self) -> str:
        return os.path.abspath(str(_tus_staging_dir(ensure_exists=False)))

    @files_dir.setter
    def files_dir(self, _value: str) -> None:
        # Keep files_dir resolved dynamically from active settings
        return None

    _upload_trackers: dict[str, tuple[float, int, float]] = {}

    async def delete(self, uid: str) -> None:
        info = await self.read_info(uid)
        await super().delete(uid)
        metadata = (info or {}).get("metadata") if isinstance(info, dict) else None
        raw_task_id = metadata.get("taskId") if isinstance(metadata, dict) else None
        if raw_task_id:
            self._upload_trackers.pop(str(raw_task_id), None)
            monitoring_service.clear_task_telemetry(str(raw_task_id))
            with suppress(ValueError):
                disk_ledger.shared_disk_ledger.release(UUID(str(raw_task_id)))

    async def write_info(self, uid: str, data: dict[str, Any]) -> None:
        def _do() -> None:
            self._ensure_dir()
            path = self._info_path(uid)
            tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
            try:
                with open(tmp, "w", encoding="utf-8") as handle:
                    handle.write(json.dumps(data, indent=4, default=str))
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, path)
            except Exception:
                with suppress(OSError):
                    if os.path.exists(tmp):
                        os.remove(tmp)
                raise

            metadata = data.get("metadata") if isinstance(data, dict) else None
            raw_task_id = metadata.get("taskId") if isinstance(metadata, dict) else None
            if raw_task_id:
                task_key = str(raw_task_id)
                offset = max(0, int(data.get("offset") or 0))
                size = max(0, int(data.get("size") or 0))
                now_m = time.monotonic()
                prev = self._upload_trackers.get(task_key)
                if prev is None:
                    self._upload_trackers[task_key] = (now_m, offset, 0.0)
                    speed_bps = 0.0
                else:
                    start_m, prev_bytes, prev_speed = prev
                    dt_total = max(0.05, now_m - start_m)
                    avg_speed = offset / dt_total if offset > 0 else 0.0
                    speed_bps = avg_speed if offset >= prev_bytes else prev_speed
                    self._upload_trackers[task_key] = (start_m, offset, speed_bps)
                eta_seconds = (
                    int((size - offset) / speed_bps)
                    if speed_bps > 0 and size > offset
                    else None
                )
                monitoring_service.record_task_telemetry(
                    task_key,
                    phase="uploading",
                    speed_bps=speed_bps,
                    downloaded_bytes=offset,
                    total_bytes=size,
                    eta_seconds=eta_seconds,
                )

        await asyncio.to_thread(_do)


async def verify_tus_upload_ownership(
    upload_id: str,
    current_profile: Profile,
    db: AsyncSession,
) -> DubTask:
    """Verify current_profile owns dub_tasks row linked to upload_id on HEAD/PATCH/DELETE."""
    stmt = select(DubTask).where(DubTask.tus_upload_id == upload_id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy phiên tải file lên hợp lệ.",
        )
    if task.user_id != current_profile.id:
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền truy cập phiên tải file lên này.",
        )
    return task


async def handle_tus_pre_create(
    metadata: dict[str, str],
    upload_info: dict[str, Any],
    current_profile: Profile,
    db: AsyncSession,
) -> None:
    """Validate taskId ownership, uploading state, file size, and DiskReservationLedger."""
    raw_task_id = (metadata or {}).get("taskId")
    if not raw_task_id:
        raise HTTPException(
            status_code=400,
            detail="Thiếu mã tác vụ khi khởi tạo phiên tải file lên.",
        )
    try:
        task_uuid = UUID(str(raw_task_id))
    except ValueError as err:
        raise HTTPException(
            status_code=400,
            detail="Mã tác vụ tải file lên không hợp lệ.",
        ) from err

    stmt = select(DubTask).where(
        DubTask.id == task_uuid,
        DubTask.user_id == current_profile.id,
    )
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy tác vụ tải file lên thuộc tài khoản của bạn.",
        )
    if task.status != "uploading":
        raise HTTPException(
            status_code=409,
            detail="Tác vụ này không còn ở trạng thái chờ tải file lên.",
        )

    max_size_bytes = config_module.settings.MAX_UPLOAD_FILE_SIZE_GB * (1024**3)
    upload_size = upload_info.get("size")
    declared_size = int(upload_size) if isinstance(upload_size, int) and upload_size > 0 else int(task.file_size or 0)
    if declared_size <= 0 or declared_size > max_size_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Dung lượng file vượt quá giới hạn cho phép ({config_module.settings.MAX_UPLOAD_FILE_SIZE_GB} GB).",
        )

    try:
        disk_ledger.shared_disk_ledger.reserve(task.id, declared_size)
    except OSError as err:
        raise HTTPException(
            status_code=507,
            detail="Máy chủ hiện không đủ dung lượng đĩa dự phòng để nhận file tải lên. Vui lòng thử lại sau.",
        ) from err


async def handle_tus_upload_complete(
    file_location: str,
    metadata: dict[str, str],
    db: AsyncSession,
) -> None:
    """Move completed upload to shared workspace, transition task to queued, and NOTIFY."""
    raw_task_id = (metadata or {}).get("taskId")
    if not raw_task_id:
        raise HTTPException(
            status_code=400,
            detail="Thiếu mã tác vụ khi hoàn tất tải file lên.",
        )
    task_uuid = UUID(str(raw_task_id))

    src_path = Path(file_location)
    if not src_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy file vừa tải lên trên hệ thống lưu trữ tạm.",
        )

    stmt = select(DubTask).where(DubTask.id == task_uuid)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        disk_ledger.shared_disk_ledger.release(task_uuid)
        return

    now = datetime.now(timezone.utc)
    if task.status == "cancelled":
        def _cleanup_cancelled_upload() -> None:
            src_path.unlink(missing_ok=True)
            info_sidecar = Path(f"{file_location}.info")
            if info_sidecar.is_file():
                info_sidecar.unlink(missing_ok=True)

        await asyncio.to_thread(_cleanup_cancelled_upload)
        disk_ledger.shared_disk_ledger.release(task.id)
        return

    data_dir = Path(config_module.settings.MEDIA_DATA_DIR)
    target_path = media_processor.resolve_video_file_path(
        data_dir,
        task.file_name,
    )

    def _move_upload_and_clear_sidecar() -> None:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_path), str(target_path))
        info_sidecar = Path(f"{file_location}.info")
        if info_sidecar.is_file():
            info_sidecar.unlink(missing_ok=True)

    await asyncio.to_thread(_move_upload_and_clear_sidecar)

    # Physical bytes now live in data/<video-name>/<video-name><ext>
    disk_ledger.shared_disk_ledger.release(task.id)
    AsyncWorkspaceTusStorage._upload_trackers.pop(str(task.id), None)
    monitoring_service.clear_task_telemetry(task.id)

    task.resolved_output_folder_id = target_path.parent.name
    task.status = "queued"
    task.progress_pct = max(int(task.progress_pct or 0), 30)
    task.next_run_at = now
    task.updated_at = now

    await batch_state.sync_batch_status_and_notify(db, task.batch_id, task.user_id)
    await batch_state.emit_task_update(db, task)
    await db.commit()


async def cleanup_abandoned_tus_uploads(
    workspace_dir: Path,
    db: AsyncSession,
    ttl_hours: int = 6,
) -> int:
    """Remove abandoned TUS upload artifacts older than ttl_hours and release disk ledger."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, ttl_hours))
    cutoff_ts = cutoff.timestamp()
    removed_count = 0

    tus_dir = workspace_dir / "tus_staging"
    stale_upload_ids: set[str] = set()
    if tus_dir.is_dir():
        ws_resolved = workspace_dir.resolve()
        for entry in tus_dir.iterdir():
            if not entry.is_file():
                continue
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff_ts:
                resolved = entry.resolve()
                if resolved.is_relative_to(ws_resolved):
                    upload_id = entry.name[:-5] if entry.name.endswith(".info") else entry.name
                    stale_upload_ids.add(upload_id)
                    entry.unlink(missing_ok=True)
                    removed_count += 1

    if stale_upload_ids:
        now = datetime.now(timezone.utc)
        for upload_id in stale_upload_ids:
            stmt = select(DubTask).where(DubTask.tus_upload_id == upload_id)
            task = (await db.execute(stmt)).scalar_one_or_none()
            if task is not None and task.status == "uploading":
                task.status = "cancelled"
                task.error_code = "upload_expired"
                task.error_message = "Phiên tải file lên đã quá thời hạn chờ và bị hủy tự động."
                task.updated_at = now
                disk_ledger.shared_disk_ledger.release(task.id)
        await db.commit()

    return removed_count


def create_phase3_tus_router() -> APIRouter:
    """Create authenticated TUS v1.0.0 router via tuspyserver with ownership enforcement."""

    async def _pre_create_dep(
        current_profile: Profile = Depends(get_current_profile),
        db: AsyncSession = Depends(get_local_db),
    ):
        async def _hook(metadata: dict[str, str], upload_info: dict[str, Any]) -> None:
            await handle_tus_pre_create(metadata, upload_info, current_profile, db)

        return _hook

    async def _file_dep(
        request: Request,
        current_profile: Profile = Depends(get_current_profile),
        db: AsyncSession = Depends(get_local_db),
    ):
        async def _resolver(metadata: dict[str, str]) -> dict[str, Any]:
            staging_dir = str(_tus_staging_dir())
            upload_uuid = request.path_params.get("uuid")
            if upload_uuid:
                await verify_tus_upload_ownership(
                    upload_id=str(upload_uuid),
                    current_profile=current_profile,
                    db=db,
                )
                return {"files_dir": staging_dir}

            # Creation POST: mint deterministic UID and bind tus_upload_id atomically
            raw_task_id = (metadata or {}).get("taskId")
            custom_uid = uuid4().hex
            if raw_task_id:
                task_uuid = UUID(str(raw_task_id))
                stmt = select(DubTask).where(
                    DubTask.id == task_uuid,
                    DubTask.user_id == current_profile.id,
                )
                task = (await db.execute(stmt)).scalar_one_or_none()
                if task is not None:
                    task.tus_upload_id = custom_uid
                    task.updated_at = datetime.now(timezone.utc)
                    await db.commit()
            return {"files_dir": staging_dir, "uid": custom_uid}

        return _resolver

    async def _upload_complete_dep(
        db: AsyncSession = Depends(get_local_db),
    ):
        async def _on_complete(file_location: str, metadata: dict[str, str]) -> None:
            await handle_tus_upload_complete(file_location, metadata, db)

        return _on_complete

    async def _guard_tus_uuid_ownership(
        request: Request,
        current_profile: Profile = Depends(get_current_profile),
        db: AsyncSession = Depends(get_local_db),
    ) -> None:
        upload_uuid = request.path_params.get("uuid")
        if upload_uuid:
            await verify_tus_upload_ownership(
                upload_id=str(upload_uuid),
                current_profile=current_profile,
                db=db,
            )

    raw_tus_router = create_tus_router(
        prefix="/uploads",
        files_dir=str(_tus_staging_dir(ensure_exists=False)),
        max_size=config_module.settings.MAX_UPLOAD_FILE_SIZE_GB * (1024**3),
        auth=get_current_profile,
        days_to_keep=1,
        pre_create_dep=_pre_create_dep,
        file_dep=_file_dep,
        upload_complete_dep=_upload_complete_dep,
        storage=AsyncWorkspaceTusStorage(),
        tags=["TransVoice TUS Uploads"],
    )

    # Wrap with router-level auth + UUID ownership guard so unauthenticated or
    # unauthorized HEAD/PATCH/DELETE fail BEFORE tuspyserver writes any bytes.
    protected_router = APIRouter()
    protected_router.include_router(
        raw_tus_router,
        dependencies=[
            Depends(get_current_profile),
            Depends(_guard_tus_uuid_ownership),
        ],
    )
    return protected_router
