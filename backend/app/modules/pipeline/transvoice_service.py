from datetime import datetime, timezone
from pathlib import Path
import asyncio
import os
import shutil
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import database as cloud_database
from backend.app.core import local_db
from backend.app.models.film import Film
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask, UserDriveCredential
from backend.app.schemas.transvoice import (
    CreateDriveBatchRequest,
    DeleteTaskResponse,
    DubBatchResponse,
    DubTaskResponse,
    InitUploadBatchRequest,
    InitUploadBatchResponse,
    RetryFailedBatchResponse,
    UpdateTaskRequest,
)
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import disk_ledger
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.pipeline import local_data_scanner
from backend.app.shared import market_access, media_processor, video_activity
from backend.app.modules.pipeline import monitoring_service
from backend.app.modules.speakers import speaker_review
from backend.app.modules.pipeline import transvoice_logs


_STOPPABLE_TRANSLATIONS = ("queued", "translating", "waiting_names")


async def _ensure_films_exist(db: AsyncSession, film_ids: set[UUID | None]) -> None:
    for film_id in film_ids - {None}:
        if await db.get(Film, film_id) is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy phim này.")


async def require_active_drive_connection(
    user_id: UUID,
    db: AsyncSession,
) -> UserDriveCredential:
    """Verify the user has an active Google Drive OAuth connection (always stored in cloud DB)."""
    stmt = select(UserDriveCredential).where(UserDriveCredential.user_id == user_id)
    if local_db.is_sqlite_session(db):
        async with cloud_database.AsyncSessionLocal() as cloud_db:
            cred = (await cloud_db.execute(stmt)).scalar_one_or_none()
    else:
        cred = (await db.execute(stmt)).scalar_one_or_none()
    if cred is None:
        raise HTTPException(
            status_code=409,
            detail="Vui lòng kết nối Google Drive trước khi tạo lô xử lý phụ đề.",
        )
    if cred.status != "active":
        raise HTTPException(
            status_code=409,
            detail="Kết nối Google Drive đã hết hạn hoặc bị thu hồi. Vui lòng kết nối lại Google Drive.",
        )
    return cred


def serialize_task(task: DubTask) -> DubTaskResponse:
    return DubTaskResponse.model_validate(task)


def serialize_batch(batch: DubBatch, tasks: list[DubTask]) -> DubBatchResponse:
    ordered_tasks = sorted(tasks, key=lambda item: item.created_at)
    return DubBatchResponse(
        id=batch.id,
        total_files=batch.total_files,
        output_mode=batch.output_mode,
        default_output_folder_id=batch.default_output_folder_id,
        default_output_folder_name=batch.default_output_folder_name,
        default_output_folder_link=batch.default_output_folder_link,
        status=batch.status,
        created_at=batch.created_at,
        updated_at=batch.updated_at,
        tasks=[serialize_task(t) for t in ordered_tasks],
    )


async def load_user_batches(
    user_id: UUID,
    db: AsyncSession,
    *,
    limit: int = 20,
    offset: int = 0,
    status_filter: str | None = None,
) -> list[DubBatchResponse]:
    """Query paginated user batches scoped to videos present on this machine's /data (plus active local jobs)."""
    local_folders = await local_data_scanner.reconcile_local_data_for_user(user_id)
    local_volume = speaker_review.volume_id()
    is_local_sqlite = local_db.is_sqlite_session(db)

    batch_stmt = select(DubBatch)
    if not is_local_sqlite:
        batch_stmt = batch_stmt.where(DubBatch.user_id == user_id)
    if status_filter:
        batch_stmt = batch_stmt.where(DubBatch.status == status_filter)
    batch_stmt = (
        batch_stmt.order_by(DubBatch.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    page_batches = list((await db.execute(batch_stmt)).scalars().all())
    if not page_batches:
        return []

    batch_ids = [b.id for b in page_batches]
    tasks_stmt = select(DubTask).where(DubTask.batch_id.in_(batch_ids))
    if not is_local_sqlite:
        tasks_stmt = tasks_stmt.where(DubTask.user_id == user_id)
    all_tasks = list((await db.execute(tasks_stmt)).scalars().all())
    visible_tasks = [
        task
        for task in all_tasks
        if task.batch_id in batch_ids
        and local_data_scanner.is_task_visible_on_local_machine(
            task,
            local_folders=local_folders,
            local_volume=local_volume,
        )
    ]
    deduped_tasks = local_data_scanner.deduplicate_visible_tasks(
        visible_tasks,
        local_folders=local_folders,
    )
    tasks_by_batch: dict[UUID, list[DubTask]] = {bid: [] for bid in batch_ids}
    for task in deduped_tasks:
        tasks_by_batch[task.batch_id].append(task)

    return [
        serialize_batch(b, tasks_by_batch[b.id])
        for b in page_batches
        if tasks_by_batch.get(b.id)
    ]


async def create_drive_batch(
    user_id: UUID,
    payload: CreateDriveBatchRequest,
    db: AsyncSession,
    *,
    asr_provider: str | None = None,
) -> DubBatchResponse:
    """Create persistent queued batch from Google Drive Picker selection."""
    await require_active_drive_connection(user_id, db)
    await _ensure_films_exist(db, {item.film_id for item in payload.files})

    now = datetime.now(timezone.utc)
    batch = DubBatch(
        user_id=user_id,
        total_files=len(payload.files),
        output_mode="per_video",
        default_output_folder_id=None,
        default_output_folder_name="data",
        default_output_folder_link=None,
        status="queued",
        created_at=now,
        updated_at=now,
    )
    db.add(batch)
    await db.flush()

    tasks: list[DubTask] = []
    for item in payload.files:
        folder_name = media_processor.sanitize_output_basename(item.file_name)
        mids = [str(m) for m in (item.target_market_ids or [])]
        if not mids and item.target_market_id is not None:
            mids = [str(item.target_market_id)]
        primary_mid = UUID(mids[0]) if mids else None
        tasks.append(
            DubTask(
                batch_id=batch.id,
                user_id=user_id,
                file_name=item.file_name,
                file_size=max(1, int(item.file_size)),
                asr_provider=asr_provider or config_module.settings.ASR_PROVIDER,
                source_type="gdrive",
                source_drive_file_id=item.file_id,
                target_output_folder_id=folder_name,
                create_video_subfolder=True,
                pipeline_steps=list(item.pipeline_steps),
                target_market_id=primary_mid,
                target_market_ids=mids,
                film_id=item.film_id,
                ocr_config=(
                    ocr_quality.normalize_ocr_config(item.ocr_config)
                    if item.ocr_config is not None
                    else None
                ),
                status="queued",
                progress_pct=0,
                attempts=0,
                max_attempts=3,
                volume=speaker_review.volume_id(create=True),
                next_run_at=now,
                created_at=now,
                updated_at=now,
            )
        )

    db.add_all(tasks)
    await db.flush()
    for task in tasks:
        await transvoice_logs.safe_record_event_log(
            db,
            level="info",
            event_type="drive_batch_queued",
            message=f"Đã thêm video Google Drive vào hàng đợi tách SRT: {task.file_name}",
            task_id=task.id,
            actor_id=user_id,
            metadata={"batchId": str(batch.id), "sourceType": "gdrive"},
        )
    await batch_state.emit_batch_update(
        db,
        user_id=user_id,
        batch_id=batch.id,
        status=batch.status,
        updated_at=now,
    )
    await db.commit()
    for task in tasks:
        await job_tracker.record_job_run_milestone(
            task_id=task.id,
            user_id=user_id,
            video_name=task.file_name,
            folder_name=task.target_output_folder_id,
            pipeline_steps=list(task.pipeline_steps or ["srt"]),
            current_stage="queued",
            status="running",
            progress_pct=0,
        )
    return serialize_batch(batch, tasks)


async def init_local_upload_batch(
    user_id: UUID,
    payload: InitUploadBatchRequest,
    db: AsyncSession,
    *,
    asr_provider: str | None = None,
) -> InitUploadBatchResponse:
    """Reserve disk ledger and initialize TUS upload batch storing into local data/<video-name>/."""
    total_required_bytes = sum(int(item.file_size) for item in payload.files)
    if not disk_ledger.shared_disk_ledger.can_reserve(total_required_bytes):
        raise HTTPException(
            status_code=507,
            detail=(
                "Máy chủ hiện không đủ dung lượng đĩa dự phòng để nhận file tải lên. "
                "Vui lòng thử lại sau hoặc gửi file trực tiếp qua Google Drive."
            ),
        )

    await _ensure_films_exist(db, {item.film_id for item in payload.files})

    now = datetime.now(timezone.utc)
    batch = DubBatch(
        user_id=user_id,
        total_files=len(payload.files),
        output_mode="per_video",
        default_output_folder_id=None,
        default_output_folder_name="data",
        default_output_folder_link=None,
        status="uploading",
        created_at=now,
        updated_at=now,
    )
    db.add(batch)
    await db.flush()

    tasks: list[DubTask] = []
    reserved_ids: list[UUID] = []
    try:
        for item in payload.files:
            folder_name = media_processor.sanitize_output_basename(item.file_name)
            mids = [str(m) for m in (item.target_market_ids or [])]
            if not mids and item.target_market_id is not None:
                mids = [str(item.target_market_id)]
            primary_mid = UUID(mids[0]) if mids else None
            tasks.append(
                DubTask(
                    batch_id=batch.id,
                    user_id=user_id,
                    file_name=item.file_name,
                    file_size=int(item.file_size),
                    asr_provider=asr_provider or config_module.settings.ASR_PROVIDER,
                    source_type="upload",
                    target_output_folder_id=folder_name,
                    create_video_subfolder=True,
                    pipeline_steps=list(item.pipeline_steps),
                    target_market_id=primary_mid,
                    target_market_ids=mids,
                    film_id=item.film_id,
                    ocr_config=(
                        ocr_quality.normalize_ocr_config(item.ocr_config)
                        if item.ocr_config is not None
                        else None
                    ),
                    status="uploading",
                    progress_pct=0,
                    attempts=0,
                    max_attempts=3,
                    volume=speaker_review.volume_id(create=True),
                    next_run_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        db.add_all(tasks)
        await db.flush()

        for task in tasks:
            disk_ledger.shared_disk_ledger.reserve(task.id, int(task.file_size))
            reserved_ids.append(task.id)
    except OSError as err:
        for tid in reserved_ids:
            disk_ledger.shared_disk_ledger.release(tid)
        await db.rollback()
        raise HTTPException(
            status_code=507,
            detail=(
                "Máy chủ hiện không đủ dung lượng đĩa dự phòng để nhận file tải lên. "
                "Vui lòng thử lại sau."
            ),
        ) from err

    await batch_state.emit_batch_update(
        db,
        user_id=user_id,
        batch_id=batch.id,
        status=batch.status,
        updated_at=now,
    )
    for task in tasks:
        await transvoice_logs.safe_record_event_log(
            db,
            level="info",
            event_type="upload_batch_init",
            message=f"Khởi tạo tải lên video từ máy tính: {task.file_name}",
            task_id=task.id,
            actor_id=user_id,
            metadata={"batchId": str(batch.id), "sourceType": "upload"},
        )
    await db.commit()
    for task in tasks:
        await job_tracker.record_job_run_milestone(
            task_id=task.id,
            user_id=user_id,
            video_name=task.file_name,
            folder_name=task.target_output_folder_id,
            pipeline_steps=list(task.pipeline_steps or ["srt"]),
            current_stage="queued",
            status="running",
            progress_pct=0,
        )
    return InitUploadBatchResponse(
        batch=serialize_batch(batch, tasks),
        tus_endpoint="/api/v1/transvoice/uploads",
    )


async def get_batch_detail(
    user_id: UUID,
    batch_id: UUID,
    db: AsyncSession,
) -> DubBatchResponse:
    """Return single batch (machine-shared in local SQLite mode; user-owned in cloud mode)."""
    is_local_sqlite = local_db.is_sqlite_session(db)
    batch_stmt = select(DubBatch).where(DubBatch.id == batch_id)
    if not is_local_sqlite:
        batch_stmt = batch_stmt.where(DubBatch.user_id == user_id)
    batch = (await db.execute(batch_stmt)).scalar_one_or_none()
    if batch is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy lô xử lý này.",
        )

    tasks_stmt = select(DubTask).where(DubTask.batch_id == batch.id)
    if not is_local_sqlite:
        tasks_stmt = tasks_stmt.where(DubTask.user_id == user_id)
    tasks = list((await db.execute(tasks_stmt)).scalars().all())
    return serialize_batch(batch, tasks)


def has_retryable_local_media(
    workspace_dir: Path,
    task_id: UUID,
    *,
    file_name: str | None = None,
    folder_name: str | None = None,
) -> bool:
    """Return True when a local upload task still has its source video in data/uploads or extracted segments."""
    if file_name:
        data_dir = Path(config_module.settings.MEDIA_DATA_DIR)
        try:
            data_video = media_processor.resolve_video_file_path(
                data_dir, file_name, folder_name=folder_name
            )
            if data_video.is_file():
                return True
        except media_processor.MediaPipelineError:
            pass
    local_src = workspace_dir / "uploads" / f"{task_id}.mp4"
    return local_src.is_file() or media_processor.has_reusable_audio_segments(
        workspace_dir, task_id
    )


async def _find_owned_task(
    user_id: UUID,
    task_id: UUID,
    db: AsyncSession,
) -> DubTask:
    is_local_sqlite = local_db.is_sqlite_session(db)
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not is_local_sqlite:
        stmt = stmt.where(DubTask.user_id == user_id)
    candidates = list((await db.execute(stmt)).scalars().all())
    task = next(
        (
            t
            for t in candidates
            if t.id == task_id and (is_local_sqlite or t.user_id == user_id)
        ),
        None,
    )
    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy tác vụ video này.",
        )
    return task


async def cancel_task(
    user_id: UUID,
    task_id: UUID,
    db: AsyncSession,
) -> DubTaskResponse:
    """Cancel an active/queued/uploading task, clean scratch & disk ledger, and notify worker."""
    task = await _find_owned_task(user_id, task_id, db)
    if task.status == "completed":
        raise HTTPException(
            status_code=409,
            detail="Tác vụ đã hoàn tất tạo phụ đề SRT và không thể hủy.",
        )

    now = datetime.now(timezone.utc)
    if task.status != "cancelled":
        task.status = "cancelled"
        task.locked_by = None
        task.locked_at = None
        task.updated_at = now
        disk_ledger.shared_disk_ledger.release(task.id)
        monitoring_service.clear_task_telemetry(task.id)
        if task.source_type == "upload":
            media_processor.cleanup_task_scratch(
                Path(config_module.settings.MEDIA_WORKSPACE_DIR), task.id
            )
        await batch_state.sync_batch_status_and_notify(
            db, task.batch_id, user_id, scope_to_user=True
        )
        await batch_state.emit_task_update(db, task)
        await transvoice_logs.safe_record_event_log(
            db,
            level="warning",
            event_type="task_cancelled",
            message=f"Đã hủy tác vụ tách SRT: {task.file_name}",
            task_id=task.id,
            actor_id=user_id,
        )
        await db.commit()
        await job_tracker.record_job_run_milestone(
            task_id=task.id,
            user_id=user_id,
            video_name=task.file_name,
            folder_name=task.resolved_output_folder_id or task.target_output_folder_id,
            duration_sec=task.duration,
            pipeline_steps=list(task.pipeline_steps or []),
            current_stage="srt",
            status="cancelled",
        )

    return serialize_task(task)


async def retry_task(
    user_id: UUID,
    task_id: UUID,
    db: AsyncSession,
) -> DubTaskResponse:
    """Re-queue failed/cancelled/completed task (reusing local video in data/ when present)."""
    task = await _find_owned_task(user_id, task_id, db)
    if task.status not in {"failed", "cancelled", "completed"}:
        raise HTTPException(
            status_code=409,
            detail="Chỉ có thể thử lại hoặc tách lại SRT cho các tác vụ đã hoàn thành, lỗi hoặc đã hủy.",
        )
    was_completed = task.status == "completed"
    if task.source_type == "upload":
        workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)
        if not has_retryable_local_media(
            workspace_dir,
            task.id,
            file_name=task.file_name,
            folder_name=task.resolved_output_folder_id or task.target_output_folder_id,
        ):
            raise HTTPException(
                status_code=409,
                detail="File video tải lên từ máy tính đã được dọn dẹp. Vui lòng chọn và tải lên lại file này.",
            )

    now = datetime.now(timezone.utc)
    task.status = "queued"
    if was_completed:
        task.progress_pct = 0
    task.attempts = 0
    task.volume = speaker_review.volume_id(create=True)
    task.locked_by = None
    task.locked_at = None
    task.error_code = None
    task.error_message = None
    task.next_run_at = now
    task.updated_at = now

    await batch_state.sync_batch_status_and_notify(
        db, task.batch_id, user_id, scope_to_user=True
    )
    await batch_state.emit_task_update(db, task)
    await transvoice_logs.safe_record_event_log(
        db,
        level="info",
        event_type="task_reextract" if was_completed else "task_retried",
        message=(
            f"Đã đưa video vào hàng đợi tách lại phụ đề SRT: {task.file_name}"
            if was_completed
            else f"Đã đưa tác vụ vào hàng đợi thử lại: {task.file_name}"
        ),
        task_id=task.id,
        actor_id=user_id,
    )
    await db.commit()
    return serialize_task(task)


async def retry_failed_batch(
    user_id: UUID,
    batch_id: UUID,
    db: AsyncSession,
) -> RetryFailedBatchResponse:
    """Re-queue all retryable failed tasks within a batch atomically."""
    is_local_sqlite = local_db.is_sqlite_session(db)
    batch_stmt = select(DubBatch).where(DubBatch.id == batch_id)
    if not is_local_sqlite:
        batch_stmt = batch_stmt.where(DubBatch.user_id == user_id)
    batch = (await db.execute(batch_stmt)).scalar_one_or_none()
    if batch is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy lô xử lý này.",
        )

    tasks_stmt = select(DubTask).where(DubTask.batch_id == batch.id)
    if not is_local_sqlite:
        tasks_stmt = tasks_stmt.where(DubTask.user_id == user_id)
    batch_tasks = list((await db.execute(tasks_stmt)).scalars().all())
    workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)

    now = datetime.now(timezone.utc)
    retried_tasks: list[DubTask] = []
    for task in batch_tasks:
        if task.status != "failed":
            continue
        if task.source_type == "upload" and not has_retryable_local_media(
            workspace_dir,
            task.id,
            file_name=task.file_name,
            folder_name=task.resolved_output_folder_id or task.target_output_folder_id,
        ):
            continue
        task.status = "queued"
        task.attempts = 0
        task.locked_by = None
        task.locked_at = None
        task.error_code = None
        task.error_message = None
        task.next_run_at = now
        task.updated_at = now
        retried_tasks.append(task)
        await batch_state.emit_task_update(db, task)

    if retried_tasks:
        await batch_state.sync_batch_status_and_notify(
            db, batch.id, user_id, scope_to_user=True
        )
        await db.commit()

    return RetryFailedBatchResponse(
        batch_id=batch.id,
        retried_count=len(retried_tasks),
        tasks=[serialize_task(t) for t in retried_tasks],
    )


_ACTIVE_PROCESSING_STATUSES = frozenset(
    {"uploading", "downloading", "extracting", "transcribing", "uploading_output"}
)


def _chosen_markets(profile: Profile, payload: UpdateTaskRequest, current: list[str]) -> list[str] | None:
    """The markets the video ends up with, or None when the request does not touch them.

    A member can neither add a market they were not granted nor take one off: those already on
    the video stay, after the chosen ones.
    """
    if "target_market_ids" in payload.model_fields_set and payload.target_market_ids is not None:
        chosen = [str(market_id) for market_id in payload.target_market_ids]
    elif "target_market_id" in payload.model_fields_set:
        chosen = [str(payload.target_market_id)] if payload.target_market_id is not None else []
    else:
        return None
    market_access.ensure_can_use(profile, [mid for mid in chosen if mid not in current])
    kept = [mid for mid in current if mid not in chosen and not market_access.can_use(profile, mid)]
    return [*chosen, *kept]


async def update_task(
    profile: Profile,
    task_id: UUID,
    payload: UpdateTaskRequest,
    db: AsyncSession,
    *,
    background_tasks: Any = None,
) -> DubTaskResponse:
    """Update task name (when non-active), pipeline_steps (auto-trigger/pause), and/or target_market_id."""
    user_id = profile.id
    if payload.model_fields_set - {"file_name"}:
        # Not for a rename: it may wait for the network, and leaves the translations alone.
        await local_db.begin_write(db)
    task = await _find_owned_task(user_id, task_id, db)
    old_steps = list(task.pipeline_steps or ["srt"])
    old_markets = list(task.target_market_ids or (
        [str(task.target_market_id)] if task.target_market_id else []
    ))
    chosen_markets = _chosen_markets(profile, payload, old_markets)
    film_changed = "film_id" in payload.model_fields_set and payload.film_id != task.film_id
    if film_changed:
        await _ensure_films_exist(db, {payload.film_id})
        entries = [e for e in (task.market_translations or {}).values() if isinstance(e, dict)]
        if any(entry.get("status") in video_activity.ACTIVE_TRANSLATION_STATES for entry in entries):
            raise HTTPException(
                status_code=409,
                detail="Video đang được dịch. Vui lòng chờ xong hoặc dừng dịch trước khi đổi phim.",
            )

    if payload.file_name is not None:
        if task.status in _ACTIVE_PROCESSING_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="Không thể đổi tên video khi tác vụ đang xử lý. Vui lòng chờ hoàn tất hoặc hủy trước.",
            )

        raw_new_name = payload.file_name.strip()
        if not raw_new_name:
            raise HTTPException(status_code=400, detail="Tên video không được để trống.")

        old_file_name = task.file_name
        old_ext = media_processor.sanitize_video_extension(old_file_name)
        new_basename = media_processor.sanitize_output_basename(raw_new_name)
        new_ext = (
            Path(raw_new_name).suffix.lower()
            if Path(raw_new_name).suffix
            else old_ext
        )
        if new_ext not in media_processor._ALLOWED_VIDEO_EXTENSIONS:
            new_ext = old_ext
        normalized_new_name = f"{new_basename}{new_ext}"

        data_root = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
        old_dir = media_processor.resolve_video_data_dir(data_root, old_file_name)
        new_dir = media_processor.resolve_video_data_dir(data_root, normalized_new_name)
        old_basename = media_processor.sanitize_output_basename(old_file_name)

        if old_dir != new_dir and old_dir.is_dir():
            if new_dir.exists():
                raise HTTPException(
                    status_code=409,
                    detail="Đã tồn tại folder dữ liệu trùng tên video này. Vui lòng chọn tên khác.",
                )
            try:
                old_dir.rename(new_dir)
            except PermissionError as exc:
                raise HTTPException(
                    status_code=409,
                    detail="Không đổi được tên vì một file của video đang mở. Hãy đóng file rồi thử lại.",
                ) from exc
            old_video_in_new = new_dir / f"{old_basename}{old_ext}"
            new_video_in_new = new_dir / f"{new_basename}{new_ext}"
            if old_video_in_new.is_file() and old_video_in_new != new_video_in_new:
                old_video_in_new.rename(new_video_in_new)
            old_srt_in_new = new_dir / f"{old_basename}.srt"
            new_srt_in_new = new_dir / f"{new_basename}.srt"
            if old_srt_in_new.is_file() and old_srt_in_new != new_srt_in_new:
                old_srt_in_new.rename(new_srt_in_new)
            from backend.app.modules.translation import film_files

            film_files.rename_copies(new_dir, old_basename, new_basename)

        task.file_name = normalized_new_name
        task.target_output_folder_id = new_basename
        task.resolved_output_folder_id = new_basename
        if task.status == "completed":
            task.output_srt_drive_file_id = f"{new_basename}/{new_basename}.srt"
        await transvoice_logs.safe_record_event_log(
            db,
            level="info",
            event_type="task_renamed",
            message=f"Đã đổi tên video: {old_file_name} -> {normalized_new_name}",
            task_id=task.id,
            actor_id=user_id,
        )

    if payload.pipeline_steps is not None:
        task.pipeline_steps = list(payload.pipeline_steps)

    if chosen_markets is not None:
        task.target_market_ids = chosen_markets
        task.target_market_id = UUID(chosen_markets[0]) if chosen_markets else None

    new_steps = list(task.pipeline_steps or ["srt"])
    new_markets = list(task.target_market_ids or (
        [str(task.target_market_id)] if task.target_market_id else []
    ))
    removed_steps = set(old_steps) - set(new_steps)
    added_steps = set(new_steps) - set(old_steps)
    removed_markets = set(old_markets) - set(new_markets)
    added_markets = set(new_markets) - set(old_markets)

    # Pause running/queued pipeline stages when user unticks a step or unticks a specific market
    if removed_steps or removed_markets:
        from backend.app.models.narration import Narration
        from backend.app.modules.narration import narration as narration_service
        from backend.app.modules.translation import srt_translator

        if "translate" in removed_steps:
            srt_translator.request_pause_translation(task.id)
            mt = dict(task.market_translations or {})
            for mkey, entry in list(mt.items()):
                if isinstance(entry, dict) and entry.get("status") in _STOPPABLE_TRANSLATIONS:
                    mt[mkey] = {
                        **entry,
                        "status": "idle",
                        "errorMessage": "Đã tạm dừng dịch theo yêu cầu người dùng.",
                    }
            task.market_translations = mt
            if task.translate_status in _STOPPABLE_TRANSLATIONS:
                task.translate_status = "idle"
                task.translate_error_message = "Đã tạm dừng dịch theo yêu cầu người dùng."
        elif removed_markets:
            mt = dict(task.market_translations or {})
            for mstr in removed_markets:
                mid_uuid = UUID(mstr)
                srt_translator.request_pause_translation(task.id, mid_uuid)
                entry = mt.get(mstr)
                if isinstance(entry, dict) and entry.get("status") in _STOPPABLE_TRANSLATIONS:
                    mt[mstr] = {
                        **entry,
                        "status": "idle",
                        "errorMessage": "Đã tạm dừng dịch theo yêu cầu người dùng.",
                    }
            task.market_translations = mt
            agg_status, agg_pct, agg_path, agg_err = srt_translator._derive_aggregate_translation_state(
                new_markets, mt
            )
            task.translate_status = agg_status
            task.translate_progress_pct = agg_pct
            if agg_path is not None:
                task.translated_srt_path = agg_path
            task.translate_error_message = agg_err

        pause_all_narrations = "translate" in removed_steps or "tts" in removed_steps
        if pause_all_narrations or removed_markets:
            narration_stmt = select(Narration).where(
                Narration.task_id == task.id,
                Narration.state.in_(["preparing", "queued", "running"]),
            )
            if not pause_all_narrations and removed_markets:
                narration_stmt = narration_stmt.where(
                    Narration.market_id.in_([UUID(m) for m in removed_markets])
                )
            narration_rows = list((await db.scalars(narration_stmt)).all())
            for nrow in narration_rows:
                nrow.state = "review"
                nrow.message = "Đã tạm dừng theo yêu cầu người dùng."
                nrow.version += 1
                await narration_service._safe_emit_narration_update(
                    db,
                    user_id=task.user_id,
                    task_id=task.id,
                    market_id=nrow.market_id,
                    state="review",
                    version=nrow.version,
                    message=nrow.message,
                    progress=(nrow.draft or {}).get("progress") if isinstance(nrow.draft, dict) else None,
                )

    markets_to_translate: list[UUID] = []
    if film_changed:
        task.film_id = payload.film_id
        # What waited for the old table starts over: with the new film, or without one.
        mt = dict(task.market_translations or {})
        for mkey, entry in mt.items():
            if isinstance(entry, dict) and entry.get("status") == "waiting_names":
                markets_to_translate.append(UUID(mkey))
                mt[mkey] = {**entry, "status": "queued", "progressPct": 0}
        if markets_to_translate:
            task.market_translations = mt
            task.translate_status = "queued"

    # Auto-trigger newly ticked steps or newly ticked markets on already-completed tasks
    if (
        (added_steps or added_markets)
        and task.status == "completed"
        and new_markets
    ):
        mt = dict(task.market_translations or {})
        now_iso = datetime.now(timezone.utc).isoformat()
        candidate_markets = (
            new_markets if added_steps else [m for m in new_markets if m in added_markets]
        )
        if (
            "translate" in new_steps
            and background_tasks is not None
            and config_module.settings.ANTHROPIC_API_KEY
        ):
            for mstr in candidate_markets:
                entry = mt.get(mstr) or {}
                m_status = str(entry.get("status") or "idle")
                if m_status in ("idle", "failed"):
                    markets_to_translate.append(UUID(mstr))
                    mt[mstr] = {
                        **entry,
                        "status": "queued",
                        "progressPct": 0,
                        "errorMessage": None,
                        "updatedAt": now_iso,
                    }
            if markets_to_translate:
                task.market_translations = mt
                task.translate_status = "queued"
                task.translate_error_message = None

        if "tts" in new_steps:
            from backend.app.models.narration import Narration
            from backend.app.modules.narration import narration as narration_service
            from backend.app.modules.speakers import speaker_review

            for mstr in candidate_markets:
                entry = mt.get(mstr) or {}
                if str(entry.get("status") or "") != "completed":
                    continue
                mid_uuid = UUID(mstr)
                existing_narration = await db.get(Narration, (task.id, mid_uuid))
                if existing_narration is None:
                    db.add(
                        Narration(
                            task_id=task.id,
                            market_id=mid_uuid,
                            volume=speaker_review.volume_id(create=True),
                            state="preparing",
                            version=1,
                            draft={},
                        )
                    )
                    next_ver = 1
                    await narration_service._safe_emit_narration_update(
                        db,
                        user_id=task.user_id,
                        task_id=task.id,
                        market_id=mid_uuid,
                        state="preparing",
                        version=next_ver,
                        message=None,
                    )
                elif existing_narration.state not in ("preparing", "queued", "running", "ready"):
                    existing_narration.state = "preparing"
                    existing_narration.message = None
                    existing_narration.version += 1
                    next_ver = existing_narration.version
                    await narration_service._safe_emit_narration_update(
                        db,
                        user_id=task.user_id,
                        task_id=task.id,
                        market_id=mid_uuid,
                        state="preparing",
                        version=next_ver,
                        message=None,
                    )

        if "render" in new_steps:
            from backend.app.models.market import Market
            from backend.app.models.narration import Narration
            from backend.app.modules.render import video_renderer

            for mstr in candidate_markets:
                mid_uuid = UUID(mstr)
                existing_narration = await db.get(Narration, (task.id, mid_uuid))
                if existing_narration is None or existing_narration.state != "ready":
                    continue
                market_row = await db.get(Market, mid_uuid)
                if market_row is None:
                    continue
                await video_renderer.enqueue_render_job(
                    db,
                    task=task,
                    market=market_row,
                    force=False,
                )

    task.updated_at = datetime.now(timezone.utc)
    await batch_state.emit_task_update(db, task)
    await db.commit()
    if markets_to_translate and background_tasks is not None:
        from backend.app.modules.translation import srt_translator

        background_tasks.add_task(
            srt_translator.run_task_translations_for_markets,
            task.id,
            markets_to_translate,
            actor_user_id=user_id,
        )
    if task.film_id is not None and (film_changed or added_markets) and background_tasks is not None:
        from backend.app.modules.translation import film_files

        for mstr in new_markets:
            background_tasks.add_task(film_files.write_film_copies, task.film_id, UUID(mstr))
    return serialize_task(task)


def video_dir(task: DubTask) -> Path:
    """The folder holding this video, which may be named differently from the file inside."""
    root = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
    for name in (task.resolved_output_folder_id, task.target_output_folder_id):
        # Exact name first: cleaning it up would turn "Tap 1.5" into "Tap 1", another video.
        if name and not name.startswith(".") and Path(name).name == name and (root / name).is_dir():
            return root / name
    return media_processor.resolve_video_data_dir(root, task.file_name)


async def tasks_in_same_folder(db: AsyncSession, task: DubTask, folder: Path) -> list[DubTask]:
    """Every row showing this folder; the list may hide duplicates."""
    stmt = select(DubTask).where(DubTask.id != task.id)
    if not local_db.is_sqlite_session(db):
        stmt = stmt.where(DubTask.user_id == task.user_id)
    others = (await db.execute(stmt.execution_options(populate_existing=True))).scalars().all()
    key = os.path.normcase(folder)
    return [task, *(t for t in others if os.path.normcase(video_dir(t)) == key)]


async def delete_task(
    user_id: UUID,
    task_id: UUID,
    db: AsyncSession,
) -> DeleteTaskResponse:
    """Delete an idle video: its rows, scratch files, data folder and empty parent batches."""
    task = await _find_owned_task(user_id, task_id, db)
    async with local_data_scanner.files_lock:
        await db.refresh(task)
        folder = video_dir(task)
        same_folder = await tasks_in_same_folder(db, task, folder)
        others = {t.id for t in same_folder if t.id != task.id}
        # A video still waiting or uploading can be dropped, without the finished one it would replace.
        is_waiting = task.status in {"queued", "uploading"}
        keep_folder = is_waiting and bool(others)
        busy = await video_activity.busy_task_ids(db, task.id, later_steps_only=is_waiting)
        if not keep_folder:
            busy |= await video_activity.busy_task_ids(db) & others
        if busy:
            raise HTTPException(
                status_code=409,
                detail="Video đang được xử lý. Vui lòng chờ xong hoặc bấm Hủy trước khi xóa.",
            )

        doomed = [task] if keep_folder else same_folder
        doomed_ids = [t.id for t in doomed]
        batch_id = task.batch_id
        batch_ids = {t.batch_id for t in doomed}
        deleted_file_name = task.file_name
        for each in doomed:
            await db.delete(each)
        await db.flush()

        deleted_batches: set[UUID] = set()
        for bid in batch_ids:
            batch = await db.get(DubBatch, bid)
            if batch is None:
                continue
            remaining = (await db.execute(select(DubTask.id).where(DubTask.batch_id == bid))).scalars().all()
            if not remaining:
                await db.delete(batch)
                deleted_batches.add(bid)
            else:
                batch.total_files = len(remaining)
                batch.updated_at = datetime.now(timezone.utc)
                await batch_state.sync_batch_status_and_notify(
                    db, batch.id, batch.user_id, scope_to_user=True
                )
        # Files go only after the rows are gone for good; the lock keeps a scan from adding them back.
        await db.commit()

        data_root = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
        workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)
        for each_id in doomed_ids:
            disk_ledger.shared_disk_ledger.release(each_id)
            media_processor.cleanup_task_scratch(workspace_dir, each_id)
        if not keep_folder and folder.is_dir():
            # Windows keeps files that early separation is reading; it stops once the row is gone.
            for attempt in range(11):
                if attempt:
                    await asyncio.sleep(0.5)
                await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
                if not folder.exists():
                    break
        for each_id in doomed_ids:
            narration_dir = data_root / ".narration" / str(each_id)
            if narration_dir.is_dir() and narration_dir.resolve() == narration_dir:
                shutil.rmtree(narration_dir, ignore_errors=True)
        local_data_scanner.clear_scan_cache()

    await transvoice_logs.safe_record_event_log(
        db,
        level="warning",
        event_type="task_deleted",
        message=f"Đã xóa video khỏi danh sách: {deleted_file_name}",
        task_id=None,
        actor_id=user_id,
        metadata={"deletedTaskId": str(task_id), "fileName": deleted_file_name},
    )
    await db.commit()
    return DeleteTaskResponse(
        deleted=True,
        task_id=task_id,
        batch_id=batch_id,
        batch_deleted=batch_id in deleted_batches,
    )
