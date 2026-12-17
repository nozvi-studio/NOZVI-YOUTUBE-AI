import asyncio

_drive_download_semaphore_loop: asyncio.AbstractEventLoop | None = None
_drive_download_semaphore_limit: int = 0
_drive_download_semaphore: asyncio.Semaphore | None = None

_whisper_semaphore_loop: asyncio.AbstractEventLoop | None = None
_whisper_semaphore_limit: int = 0
_whisper_semaphore: asyncio.Semaphore | None = None

from backend.app.modules.pipeline.batch_state import derive_batch_status
from backend.app.worker.job_queue import (
    _fenced_update_task,
    _heartbeat_loop,
    _requeue_task_for_graceful_shutdown,
    claim_next_task,
    commit_task_completion,
    reclaim_expired_leases,
    renew_task_lease,
)
from backend.app.worker.runner import (
    _cancel_listener_loop,
    _enable_tcp_keepalive,
    process_task,
    run_worker_loop,
)
from backend.app.worker.stages.download_stage import _call_drive_with_token_refresh
from backend.app.worker.stages.failure_handling import _classify_pipeline_exception
from backend.app.worker.stages.srt_stage import run_srt_stage
from backend.app.worker.state import (
    ACTIVE_TASK_STATUSES,
    ScratchDiskBusyError,
    TaskLeaseLostError,
    TaskStageTimings,
    _get_drive_download_semaphore,
    _get_whisper_semaphore,
    sanitize_sensitive_log_text,
)

_run_task_pipeline = run_srt_stage

__all__ = [
    "ACTIVE_TASK_STATUSES",
    "ScratchDiskBusyError",
    "TaskLeaseLostError",
    "TaskStageTimings",
    "_call_drive_with_token_refresh",
    "_cancel_listener_loop",
    "_classify_pipeline_exception",
    "_drive_download_semaphore",
    "_drive_download_semaphore_limit",
    "_drive_download_semaphore_loop",
    "_enable_tcp_keepalive",
    "_fenced_update_task",
    "_get_drive_download_semaphore",
    "_get_whisper_semaphore",
    "_heartbeat_loop",
    "_requeue_task_for_graceful_shutdown",
    "_run_task_pipeline",
    "_whisper_semaphore",
    "_whisper_semaphore_limit",
    "_whisper_semaphore_loop",
    "claim_next_task",
    "commit_task_completion",
    "derive_batch_status",
    "process_task",
    "reclaim_expired_leases",
    "renew_task_lease",
    "run_srt_stage",
    "run_worker_loop",
    "sanitize_sensitive_log_text",
]
