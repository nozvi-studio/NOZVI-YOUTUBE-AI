"""Admin endpoints for the disk cleaner / trash of intermediate media artifacts."""

import asyncio
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.local_db import get_local_db
from backend.app.core.security import require_admin
from backend.app.models.profile import Profile
from backend.app.modules.storage import disk_cleaner
from backend.app.modules.storage import runtime_status
from backend.app.shared import video_activity

router = APIRouter()


def _raise(exc: disk_cleaner.DiskCleanerError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/storage/report")
async def storage_report(_admin: Profile = Depends(require_admin)) -> dict[str, Any]:
    """Size of regenerable intermediates per category, trash usage and the active policy."""
    return await asyncio.to_thread(disk_cleaner.storage_report)


@router.get("/storage/runtime")
async def storage_runtime_status(
    refresh: bool = Query(default=False),
    _admin: Profile = Depends(require_admin),
) -> dict[str, Any]:
    """Live runtime environment status (Python, bootstrap, FFmpeg, GPU, sidecars, fonts)."""
    return await runtime_status.collect_runtime_status(force_refresh=refresh)


@router.get("/storage/policy")
async def get_storage_policy(_admin: Profile = Depends(require_admin)) -> dict[str, Any]:
    return disk_cleaner.load_policy().to_json()


@router.put("/storage/policy")
async def update_storage_policy(
    patch: dict[str, Any] = Body(...),
    _admin: Profile = Depends(require_admin),
) -> dict[str, Any]:
    policy = await asyncio.to_thread(disk_cleaner.save_policy, patch)
    return policy.to_json()


@router.post("/storage/cleanup")
async def run_storage_cleanup(
    payload: dict[str, Any] = Body(default_factory=dict),
    _admin: Profile = Depends(require_admin),
) -> dict[str, Any]:
    """Run a cleanup now. Body: {categories?, dryRun?, useTrash?, ignoreAge?}."""
    categories = payload.get("categories")
    if categories is not None and not isinstance(categories, list):
        raise HTTPException(status_code=422, detail="Danh sách nhóm dữ liệu cần dọn không hợp lệ.")
    result = await asyncio.to_thread(
        disk_cleaner.run_cleanup,
        categories=categories,
        dry_run=bool(payload.get("dryRun", False)),
        use_trash=bool(payload.get("useTrash", True)),
        ignore_age=bool(payload.get("ignoreAge", False)),
        reason="manual",
    )
    return result.to_json()


@router.post("/storage/cache/clear")
async def clear_storage_cache(
    _admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """Delete every cache and temporary file for good, whatever its age."""
    if await video_activity.busy_task_ids(db):
        raise HTTPException(409, "Đang có video xử lý hoặc tải lên. Vui lòng chờ xong rồi dọn cache.")
    result = await asyncio.to_thread(
        disk_cleaner.run_cleanup,
        categories=disk_cleaner.CACHE_CATEGORIES,
        use_trash=False,
        ignore_age=True,
        reason="cache",
    )
    return result.to_json()


@router.get("/storage/trash")
async def list_storage_trash(_admin: Profile = Depends(require_admin)) -> list[dict[str, Any]]:
    return await asyncio.to_thread(disk_cleaner.list_trash)


@router.post("/storage/trash/{entry_id}/restore")
async def restore_storage_trash(entry_id: str, _admin: Profile = Depends(require_admin)) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(disk_cleaner.restore_trash_entry, entry_id)
    except disk_cleaner.DiskCleanerError as exc:
        _raise(exc)
        raise


@router.delete("/storage/trash/{entry_id}")
async def delete_storage_trash(entry_id: str, _admin: Profile = Depends(require_admin)) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(disk_cleaner.delete_trash_entry, entry_id)
    except disk_cleaner.DiskCleanerError as exc:
        _raise(exc)
        raise


@router.post("/storage/trash/purge")
async def purge_storage_trash(
    payload: dict[str, Any] = Body(default_factory=dict),
    _admin: Profile = Depends(require_admin),
) -> dict[str, int]:
    """Permanently delete trash entries; `olderThanHours` limits it to old entries."""
    older = payload.get("olderThanHours")
    if older is not None and (not isinstance(older, (int, float)) or isinstance(older, bool) or older < 0):
        raise HTTPException(status_code=422, detail="Số giờ lưu trong thùng rác không hợp lệ.")
    return await asyncio.to_thread(disk_cleaner.purge_trash, older_than_hours=older)
