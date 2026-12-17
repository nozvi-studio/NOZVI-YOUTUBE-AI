"""process_task terminal handling: exception classification, retry/fail/requeue, scratch cleanup."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import logging
import shutil
import time
from uuid import UUID

from sqlalchemy import select

from backend.app.core import database, local_db
from backend.app.models.transvoice import DubTask
from backend.app.modules.drive import drive_client
from backend.app.modules.drive import drive_provider
from backend.app.modules.pipeline import batch_state
from backend.app.modules.pipeline import disk_ledger
from backend.app.modules.pipeline import monitoring_service
from backend.app.modules.pipeline import transvoice_logs
from backend.app.shared import media_processor
from backend.app.worker.job_queue import _requeue_task_for_graceful_shutdown
from backend.app.worker.stages.task_context import TaskRunContext
from backend.app.worker.state import sanitize_sensitive_log_text

# Logger name kept from the pre-split runner module so log records are unchanged.
logger = logging.getLogger("backend.app.worker.runner")


async def _is_task_cancelled_in_db(task_id: UUID) -> bool:
    with suppress(Exception):
        async with local_db.LocalAsyncSessionLocal() as check_db:
            stmt = select(DubTask).where(DubTask.id == task_id)
            row = (await check_db.execute(stmt)).scalar_one_or_none()
            await check_db.commit()
            return row is not None and row.status == "cancelled"
    return False


def _classify_pipeline_exception(err: Exception) -> tuple[str, str, bool]:
    if isinstance(err, drive_client.DriveTokenRevokedError):
        return (
            "drive_revoked",
            "Kết nối Google Drive đã bị thu hồi hoặc hết hạn. Vui lòng kết nối lại Google Drive rồi thử lại.",
            False,
        )
    if isinstance(err, drive_client.DriveAccessTokenExpiredError):
        return (
            "drive_token_expired",
            "Phiên truy cập tạm thời Google Drive gặp sự cố. Hệ thống sẽ tự động thử lại.",
            True,
        )
    if isinstance(err, drive_client.DriveQuotaExceededError):
        return (
            "drive_quota_exceeded",
            "Google Drive đã hết dung lượng hoặc vượt hạn mức truy cập. Vui lòng kiểm tra dung lượng Google Drive.",
            False,
        )
    if isinstance(err, media_processor.MediaPipelineError):
        non_retryable_codes = {
            "no_audio_track",
            "corrupt_media",
            "disk_capacity_exceeded",
        }
        return (err.code, err.message, err.code not in non_retryable_codes)
    if isinstance(err, FileNotFoundError):
        return (
            "source_not_found",
            "Không tìm thấy file video nguồn trên Google Drive hoặc file đã bị xóa.",
            False,
        )
    return (
        "processing_failed",
        "Quá trình xử lý video gặp sự cố tạm thời. Vui lòng thử lại sau.",
        True,
    )


async def handle_scratch_disk_busy(ctx: TaskRunContext) -> None:
    """ScratchDiskBusyError: defer the task by 30s without consuming an attempt."""
    task_id = ctx.task_id
    worker_id = ctx.worker_id
    attempts = ctx.attempts
    logger.info(
        "Task %s deferred cleanly (+30s) because scratch disk is temporarily busy",
        task_id,
    )
    with suppress(Exception):
        async with local_db.LocalAsyncSessionLocal() as defer_db:
            stmt = select(DubTask).where(DubTask.id == task_id)
            deferred_task = (await defer_db.execute(stmt)).scalar_one_or_none()
            if (
                deferred_task is not None
                and deferred_task.status not in {"completed", "cancelled"}
                and deferred_task.locked_by == worker_id
                and int(deferred_task.attempts or 0) == attempts
            ):
                now_ts = datetime.now(timezone.utc)
                deferred_task.status = "queued"
                deferred_task.locked_by = None
                deferred_task.locked_at = None
                deferred_task.attempts = max(0, int(deferred_task.attempts or 1) - 1)
                deferred_task.error_code = None
                deferred_task.error_message = None
                deferred_task.next_run_at = now_ts + timedelta(seconds=30)
                deferred_task.updated_at = now_ts
                await batch_state.sync_batch_status_and_notify(
                    defer_db, deferred_task.batch_id, deferred_task.user_id
                )
                await batch_state.emit_task_update(defer_db, deferred_task)
                await defer_db.commit()
                ctx.requeued_cleanly = True
                ctx.final_status = "requeued"
                ctx.preserve_retry_segments = media_processor.has_reusable_audio_segments(
                    ctx.workspace_dir, task_id
                )


async def handle_stop_or_lease_loss(ctx: TaskRunContext) -> None:
    """TaskLeaseLostError / CancelledError: requeue on worker shutdown, else record cancellation."""
    task_id = ctx.task_id
    worker_stop_event = ctx.worker_stop_event
    if worker_stop_event is not None and worker_stop_event.is_set():
        with suppress(Exception):
            ctx.requeued_cleanly = await _requeue_task_for_graceful_shutdown(
                task_id, ctx.worker_id, ctx.attempts
            )
        ctx.preserve_retry_segments = media_processor.has_reusable_audio_segments(
            ctx.workspace_dir, task_id
        )
        if ctx.requeued_cleanly:
            ctx.final_status = "requeued"
        logger.info("Task %s requeued cleanly on worker shutdown", task_id)
    else:
        if await _is_task_cancelled_in_db(task_id):
            ctx.final_status = "cancelled"
        logger.info("Task %s stopped cleanly due to cancellation or lease loss", task_id)


async def handle_pipeline_failure(ctx: TaskRunContext, err: Exception) -> None:
    """Any other exception: classify, then requeue with backoff or mark failed."""
    task_id = ctx.task_id
    worker_id = ctx.worker_id
    attempts = ctx.attempts
    error_code, error_message, retryable = _classify_pipeline_exception(err)
    logger.warning(
        "Task %s failed with code=%s retryable=%s (%s): %s",
        task_id,
        error_code,
        retryable,
        type(err).__name__,
        sanitize_sensitive_log_text(err),
    )
    with suppress(Exception):
        async with local_db.LocalAsyncSessionLocal() as err_db:
            stmt = select(DubTask).where(DubTask.id == task_id)
            failed_task = (await err_db.execute(stmt)).scalar_one_or_none()
            if (
                failed_task is not None
                and failed_task.status not in {"completed", "cancelled"}
                and failed_task.locked_by == worker_id
                and int(failed_task.attempts or 0) == attempts
            ):
                now_ts = datetime.now(timezone.utc)
                failed_task.locked_by = None
                failed_task.locked_at = None
                failed_task.updated_at = now_ts
                if error_code == "drive_revoked":
                    async with database.AsyncSessionLocal() as cloud_revoke_db:
                        await drive_provider.PersonalOAuthDriveProvider().mark_revoked(
                            failed_task.user_id, cloud_revoke_db
                        )
                        await cloud_revoke_db.commit()
                if retryable and int(failed_task.attempts or 0) < int(
                    failed_task.max_attempts or 3
                ):
                    backoff = min(
                        30 * (2 ** max(0, int(failed_task.attempts or 1) - 1)),
                        300,
                    )
                    failed_task.status = "queued"
                    failed_task.next_run_at = now_ts + timedelta(seconds=backoff)
                    failed_task.error_code = error_code
                    failed_task.error_message = error_message
                    ctx.preserve_retry_segments = True
                    ctx.final_status = "requeued"
                else:
                    failed_task.status = "failed"
                    failed_task.error_code = error_code
                    failed_task.error_message = error_message
                    ctx.final_status = "failed"
                final_status = ctx.final_status
                await batch_state.sync_batch_status_and_notify(
                    err_db, failed_task.batch_id, failed_task.user_id
                )
                await batch_state.emit_task_update(err_db, failed_task)
                await transvoice_logs.safe_record_event_log(
                    err_db,
                    level="warning" if final_status == "requeued" else "error",
                    event_type="task_requeued" if final_status == "requeued" else "task_failed",
                    message=(
                        f"Tác vụ gặp lỗi tạm thời, sẽ tự thử lại: {failed_task.file_name} ({error_message})"
                        if final_status == "requeued"
                        else f"Tách phụ đề SRT thất bại: {failed_task.file_name} ({error_message})"
                    ),
                    task_id=failed_task.id,
                    actor_id=failed_task.user_id,
                    metadata={"errorCode": error_code},
                )
                await err_db.commit()
                if final_status == "failed":
                    from backend.app.modules.pipeline import job_tracker

                    await job_tracker.record_job_run_milestone(
                        task_id=failed_task.id,
                        user_id=failed_task.user_id,
                        video_name=failed_task.file_name,
                        folder_name=failed_task.resolved_output_folder_id or failed_task.target_output_folder_id,
                        duration_sec=failed_task.duration,
                        pipeline_steps=list(failed_task.pipeline_steps or []),
                        current_stage="srt",
                        status="failed",
                        error_message=error_message,
                    )


async def finalize_task_run(ctx: TaskRunContext) -> None:
    """Always-run teardown: release download slot, stop heartbeat, clean scratch, log task_finished."""
    task_id = ctx.task_id
    workspace_dir = ctx.workspace_dir
    if ctx.on_download_finished is not None:
        ctx.on_download_finished()
    ctx.lost_lease_event.set()
    heartbeat_task = ctx.heartbeat_task
    if heartbeat_task is not None and not heartbeat_task.done():
        heartbeat_task.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat_task
    if ctx.preserve_retry_segments:
        media_processor.cleanup_source_only(workspace_dir, task_id)
    elif ctx.requeued_cleanly:
        ws_resolved = workspace_dir.resolve()
        resolved_task_dir = ctx.task_dir.resolve()
        if resolved_task_dir.is_relative_to(ws_resolved) and resolved_task_dir.exists():
            shutil.rmtree(resolved_task_dir, ignore_errors=True)
    else:
        media_processor.cleanup_task_scratch(workspace_dir, task_id)
    if ctx.reserved_state["reserved"]:
        disk_ledger.shared_disk_ledger.release(task_id)
    monitoring_service.clear_task_telemetry(task_id)
    final_status = ctx.final_status
    if final_status is not None and ctx.batch_id is not None and ctx.source_type is not None:
        timings = ctx.timings
        worker_total_s = max(0.0, time.monotonic() - ctx.task_started)
        logger.info(
            "event=task_finished task_id=%s batch_id=%s source_type=%s status=%s attempt=%d "
            "queued_wait_s=%.3f download_s=%.3f extract_s=%.3f transcribe_s=%.3f "
            "diarize_wait_s=%.3f diarize_s=%.3f upload_output_s=%.3f worker_total_s=%.3f",
            task_id,
            ctx.batch_id,
            ctx.source_type,
            final_status,
            ctx.attempts,
            timings.queued_wait_s,
            timings.download_s,
            timings.extract_s,
            timings.transcribe_s,
            timings.diarize_wait_s,
            timings.diarize_s,
            timings.upload_output_s,
            worker_total_s,
        )
