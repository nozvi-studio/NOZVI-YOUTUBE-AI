"""TransVoice task lifecycle endpoints: cancel, retry, update, delete, batch retry-failed."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.schemas.transvoice import (
    DeleteTaskResponse,
    DeleteVideoFilesRequest,
    DeleteVideoFilesResponse,
    DubTaskResponse,
    RetryFailedBatchResponse,
    UpdateTaskRequest,
    VideoFilesResponse,
)
from backend.app.modules.pipeline import transvoice_service, video_files

router = APIRouter()


@router.post("/tasks/{task_id}/cancel", response_model=DubTaskResponse)
async def cancel_task(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubTaskResponse:
    """Cancel a queued, uploading, or active task."""
    return await transvoice_service.cancel_task(current_profile.id, task_id, db)


@router.post("/tasks/{task_id}/retry", response_model=DubTaskResponse, status_code=202)
async def retry_task(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubTaskResponse:
    """Re-queue a failed or cancelled task while preserving completed chunks and resolved folder."""
    return await transvoice_service.retry_task(current_profile.id, task_id, db)


@router.patch("/tasks/{task_id}", response_model=DubTaskResponse)
async def update_task(
    task_id: UUID,
    payload: UpdateTaskRequest,
    background_tasks: BackgroundTasks,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubTaskResponse:
    """Update task name, pipeline steps (with auto-trigger/pause), and/or target market."""
    return await transvoice_service.update_task(
        current_profile.id,
        task_id,
        payload,
        db,
        background_tasks=background_tasks,
    )


@router.delete("/tasks/{task_id}", response_model=DeleteTaskResponse)
async def delete_task(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DeleteTaskResponse:
    """Delete a non-running task and clean up its local data folder and scratch."""
    return await transvoice_service.delete_task(current_profile.id, task_id, db)


@router.get("/tasks/{task_id}/files", response_model=VideoFilesResponse)
async def list_task_files(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> VideoFilesResponse:
    """List the files in the video's folder."""
    return await video_files.list_task_files(current_profile.id, task_id, db)


@router.post("/tasks/{task_id}/files/delete", response_model=DeleteVideoFilesResponse)
async def delete_task_files(
    task_id: UUID,
    payload: DeleteVideoFilesRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DeleteVideoFilesResponse:
    """Delete some files of a video and take their steps back to "not done"."""
    return await video_files.delete_task_files(current_profile.id, task_id, payload.names, db)


@router.post(
    "/batches/{batch_id}/retry-failed",
    response_model=RetryFailedBatchResponse,
    status_code=202,
)
async def retry_failed_batch(
    batch_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> RetryFailedBatchResponse:
    """Re-queue all failed tasks within a batch atomically."""
    return await transvoice_service.retry_failed_batch(current_profile.id, batch_id, db)
