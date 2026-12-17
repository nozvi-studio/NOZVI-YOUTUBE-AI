import asyncio
from dataclasses import dataclass
import re
import sys
from typing import Any

from backend.app.core import config as config_module
from backend.app.modules.pipeline import batch_state


ACTIVE_TASK_STATUSES: tuple[str, ...] = batch_state.ACTIVE_TASK_STATUSES


class TaskLeaseLostError(Exception):
    """Raised when an active worker loses ownership or task is cancelled mid-flight."""


class ScratchDiskBusyError(Exception):
    """Raised when scratch disk is temporarily full due to concurrent active jobs."""


def _resolve_worker_package():
    for name in ("backend.app.worker", "app.worker"):
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
    return sys.modules[__name__]


def _get_drive_download_semaphore() -> asyncio.Semaphore:
    pkg = _resolve_worker_package()
    loop = asyncio.get_running_loop()
    limit = max(1, int(config_module.settings.MAX_CONCURRENT_DRIVE_DOWNLOADS))
    sem = getattr(pkg, "_drive_download_semaphore", None)
    sem_loop = getattr(pkg, "_drive_download_semaphore_loop", None)
    sem_limit = getattr(pkg, "_drive_download_semaphore_limit", 0)
    if sem is None or sem_loop is not loop or sem_limit != limit:
        sem = asyncio.Semaphore(limit)
        setattr(pkg, "_drive_download_semaphore", sem)
        setattr(pkg, "_drive_download_semaphore_loop", loop)
        setattr(pkg, "_drive_download_semaphore_limit", limit)
    return sem


def _get_whisper_semaphore() -> asyncio.Semaphore:
    pkg = _resolve_worker_package()
    loop = asyncio.get_running_loop()
    limit = max(1, int(config_module.settings.MAX_CONCURRENT_WHISPER_CALLS))
    sem = getattr(pkg, "_whisper_semaphore", None)
    sem_loop = getattr(pkg, "_whisper_semaphore_loop", None)
    sem_limit = getattr(pkg, "_whisper_semaphore_limit", 0)
    if sem is None or sem_loop is not loop or sem_limit != limit:
        sem = asyncio.Semaphore(limit)
        setattr(pkg, "_whisper_semaphore", sem)
        setattr(pkg, "_whisper_semaphore_loop", loop)
        setattr(pkg, "_whisper_semaphore_limit", limit)
    return sem


@dataclass
class TaskStageTimings:
    """In-memory per-stage timings and metrics for a single worker task execution."""

    queued_wait_s: float = 0.0
    download_s: float = 0.0
    extract_s: float = 0.0
    transcribe_s: float = 0.0
    diarize_wait_s: float = 0.0
    diarize_s: float = 0.0
    upload_output_s: float = 0.0
    download_bytes: int = 0
    throughput_mb_s: float = 0.0
    duration_sec: float = 0.0
    segments_count: int = 0
    reused_segments: bool = False
    chunks_reused: int = 0
    chunks_transcribed: int = 0
    detected_language: str | None = None
    retry_count: int = 0


_LOG_CONTROL_CHARS_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f]+")
_SENSITIVE_PARAM_RE = re.compile(
    r"(?i)([?&;,\s]|^)(upload_id|session_crd|api_key|apikey|access_token|refresh_token|token|key|secret|password|passwd|auth)=([^&\s'\"<>)]+)"
)
_BEARER_TOKEN_RE = re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]+")
_RAW_PROVIDER_TOKEN_RE = re.compile(r"\b(?:gsk_[A-Za-z0-9_-]+|ya29\.[A-Za-z0-9._-]+)")


def sanitize_sensitive_log_text(value: Any, *, max_len: int = 500) -> str:
    """Neutralize control chars (CWE-117) and redact sensitive URL params/tokens (CWE-532)."""
    if value is None:
        return ""
    cleaned = _LOG_CONTROL_CHARS_RE.sub(" ", str(value)).strip()
    if not cleaned:
        return ""
    cleaned = _SENSITIVE_PARAM_RE.sub(r"\1\2=[REDACTED]", cleaned)
    cleaned = _BEARER_TOKEN_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _RAW_PROVIDER_TOKEN_RE.sub("[REDACTED]", cleaned)
    if max_len > 0:
        return cleaned[:max_len]
    return cleaned
