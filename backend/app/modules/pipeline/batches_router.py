"""TransVoice batch endpoints: create/list/detail batches and local data rescan."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.schemas.transvoice import (
    CreateDriveBatchRequest,
    DubBatchResponse,
    InitUploadBatchRequest,
    InitUploadBatchResponse,
    LocalDataFolderItem,
    LocalDataScanResponse,
)
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.pipeline import transvoice_service
from backend.app.shared import market_access

router = APIRouter()


def _ensure_markets_granted(
    profile: Profile, payload: CreateDriveBatchRequest | InitUploadBatchRequest
) -> None:
    for file in payload.files:
        market_access.ensure_can_use(profile, file.target_market_ids)
        if file.target_market_id is not None:
            market_access.ensure_can_use(profile, [file.target_market_id])


@router.post("/batches/drive", response_model=DubBatchResponse, status_code=202)
async def create_drive_batch(
    payload: CreateDriveBatchRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubBatchResponse:
    """Accept Google Drive Picker batch immediately (202 Accepted) into local queue."""
    _ensure_markets_granted(current_profile, payload)
    return await transvoice_service.create_drive_batch(current_profile.id, payload, db, asr_provider=current_profile.asr_provider)


@router.post("/batches/upload/init", response_model=InitUploadBatchResponse, status_code=201)
async def init_local_upload_batch(
    payload: InitUploadBatchRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> InitUploadBatchResponse:
    """Initialize local TUS upload batch storing into local data/<video-name>/."""
    _ensure_markets_granted(current_profile, payload)
    return await transvoice_service.init_local_upload_batch(current_profile.id, payload, db, asr_provider=current_profile.asr_provider)


@router.get("/batches", response_model=list[DubBatchResponse])
async def list_batches(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> list[DubBatchResponse]:
    """List TransVoice batches present in this machine's local data/ directory."""
    return await transvoice_service.load_user_batches(
        current_profile.id,
        db,
        limit=limit,
        offset=offset,
        status_filter=status,
    )


LOCAL_SCAN_MAX_FOLDERS = 500


@router.post("/local-data/scan", response_model=LocalDataScanResponse)
async def scan_local_data(
    current_profile: Profile = Depends(get_current_profile),
) -> LocalDataScanResponse:
    """Force a rescan of this machine's local data directory and reconcile found video folders."""
    folders = await local_data_scanner.reconcile_local_data_for_user(
        current_profile.id,
        force=True,
    )
    ordered = sorted(folders.values(), key=lambda f: f.mtime, reverse=True)
    items = [
        LocalDataFolderItem(
            folder_name=f.folder_name,
            file_name=f.file_name,
            file_size=int(f.file_size),
            has_source_video=f.source_video is not None,
            has_original_srt=f.original_srt is not None,
            translated_markets=sorted(f.translated_srts.keys()),
            narration_markets=sorted(f.narration_mp3s.keys()),
            rendered_markets=sorted(f.rendered_mp4s.keys()),
            modified_at=(
                datetime.fromtimestamp(f.mtime, tz=timezone.utc) if f.mtime > 0 else None
            ),
        )
        for f in ordered[:LOCAL_SCAN_MAX_FOLDERS]
    ]
    return LocalDataScanResponse(
        scanned_at=datetime.now(timezone.utc),
        total_folders=len(folders),
        folders=items,
    )


@router.get("/batches/{batch_id}", response_model=DubBatchResponse)
async def get_batch_detail(
    batch_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubBatchResponse:
    """Return single batch with tasks."""
    return await transvoice_service.get_batch_detail(current_profile.id, batch_id, db)
