"""Background audio (2-stem) for render: separated ahead of time when the machine is idle.

Lock order is always `_gate`, then the resource lane, then the file lock inside
`vocal_separator`. The early separation lends its lane while it still holds the file lock, so
a render that took the lane first would wait for it forever.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
import hashlib
import json
import logging
from pathlib import Path
import threading
import time
from uuid import UUID

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.render import vocal_separator
from backend.app.modules.render.render_paths import _data_dir
from backend.app.modules.speakers import speaker_review
from backend.app.shared import media_processor
from backend.app.shared import resource_lanes

logger = logging.getLogger(__name__)

# One separation at a time in this process.
_gate = asyncio.Lock()
_renders_waiting = 0
_early_run: tuple[resource_lanes.PriorityLane, int] | None = None

POLL_SEC = 1.0


def _srt_path(task: DubTask) -> Path | None:
    path = media_processor.resolve_srt_file_path(
        _data_dir(), task.file_name, folder_name=task.resolved_output_folder_id
    )
    return path if path.is_file() else None


def _speech_digest(srt_path: Path | None) -> str:
    intervals = vocal_separator.parse_srt_speech_intervals(srt_path)
    return hashlib.sha256(json.dumps(intervals).encode()).hexdigest()


def _marker_path(task: DubTask) -> Path:
    """Speech timing used by an early separation that no render has accepted yet."""
    return speaker_review.folder(task) / "early-separation.txt"


def _is_outdated(task: DubTask, srt_path: Path | None) -> bool:
    """True when the SRT timing changed after the early separation.

    Parts without subtitles keep the original sound, so a cue added later would leave the
    original voice audible.
    """
    try:
        return _marker_path(task).read_text(encoding="ascii") != _speech_digest(srt_path)
    except OSError:
        return False


async def _pick_lane() -> resource_lanes.PriorityLane:
    if await asyncio.to_thread(vocal_separator.uses_gpu_compute):
        return resource_lanes.lanes.gpu_compute
    return resource_lanes.lanes.cpu_heavy


async def ensure_for_render(
    task: DubTask,
    video_path: Path,
    *,
    duration_sec: float | None,
    progress_cb: Callable[[int], None] | None = None,
) -> Path:
    """Return the background track for a render, separating it now if it is not ready."""
    global _renders_waiting
    srt_path = _srt_path(task)
    folder_name = task.resolved_output_folder_id

    def _ready() -> bool:
        return vocal_separator.has_cached_instrumental(
            task.file_name, folder_name
        ) and not _is_outdated(task, srt_path)

    if not _ready():
        _renders_waiting += 1
        if _early_run is not None:
            lane, order = _early_run
            lane.promote(order, resource_lanes.PRIORITY_TTS)
        try:
            await _gate.acquire()
        finally:
            _renders_waiting -= 1
        try:
            if not _ready():
                lane = await _pick_lane()
                async with lane.hold(
                    priority=resource_lanes.PRIORITY_TTS, label=f"separate:{task.id}"
                ):
                    await vocal_separator.ensure_instrumental_track(
                        task_id=task.id,
                        video_path=video_path,
                        file_name=task.file_name,
                        folder_name=folder_name,
                        duration_sec=duration_sec,
                        srt_path=srt_path,
                        progress_cb=progress_cb,
                        force=_is_outdated(task, srt_path),
                    )
        finally:
            _gate.release()
    # Accepted: later renders reuse this track even if the SRT changes, as they always did.
    _marker_path(task).unlink(missing_ok=True)
    return vocal_separator.resolve_instrumental_path(task.file_name, folder_name)


def _wants_early_separation(task: DubTask | None) -> bool:
    if task is None or task.status == "cancelled":
        return False
    steps = {str(s).strip().lower() for s in (task.pipeline_steps or [])}
    # Separate 2 stems early even when the video chooses 3 stems: the 2-stem track is the
    # fallback when the 3-stem service is down or has no AI.
    return bool(steps & {"tts", "render"})


async def _load_task(task_id: UUID) -> DubTask | None:
    async with local_db.LocalAsyncSessionLocal() as db:
        return await db.get(DubTask, task_id)


async def _stop_when_unwanted(task_id: UUID, stop: threading.Event) -> None:
    while not stop.is_set():
        await asyncio.sleep(POLL_SEC)
        with suppress(Exception):
            if not _wants_early_separation(await _load_task(task_id)):
                stop.set()


async def separate_early(task_id: UUID) -> None:
    """Separate a video's background audio before render asks for it, yielding to all other work."""
    global _early_run
    if settings.WORKER_PROCESSES > 1:
        # Lanes are per process: a paused run here would block the file lock of another worker.
        return
    while True:
        task = await _load_task(task_id)
        if not _wants_early_separation(task) or vocal_separator.has_cached_instrumental(
            task.file_name, task.resolved_output_folder_id
        ):
            return
        if not _gate.locked() and not _renders_waiting:
            break
        await asyncio.sleep(POLL_SEC)

    async with _gate:
        video_path = speaker_review.video(task)
        if not video_path.is_file():
            return
        lane = await _pick_lane()
        order = lane.ticket()
        srt_path = _srt_path(task)
        stop = threading.Event()
        loop = asyncio.get_running_loop()
        _early_run = (lane, order)
        watcher = asyncio.create_task(_stop_when_unwanted(task_id, stop))
        started = time.monotonic()
        try:
            marker = _marker_path(task)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(_speech_digest(srt_path), encoding="ascii")
            async with lane.hold(
                priority=(
                    resource_lanes.PRIORITY_TTS
                    if _renders_waiting
                    else resource_lanes.PRIORITY_BACKGROUND
                ),
                order=order,
                label=f"separate-early:{task_id}",
            ) as slot:

                async def _lend() -> None:
                    if not _renders_waiting:
                        await slot.yield_to_others()

                def _checkpoint() -> None:
                    try:
                        resource_lanes.wait_from_thread(_lend(), loop, stopped=stop.is_set)
                    except resource_lanes.LaneCancelledError:
                        raise vocal_separator.VocalSeparationCancelled(
                            "Early separation stopped"
                        ) from None

                await vocal_separator.ensure_instrumental_track(
                    task_id=task_id,
                    video_path=video_path,
                    file_name=task.file_name,
                    folder_name=task.resolved_output_folder_id,
                    duration_sec=float(task.duration or 0.0) or None,
                    srt_path=srt_path,
                    should_cancel=stop.is_set,
                    checkpoint=_checkpoint,
                )
        except vocal_separator.VocalSeparationCancelled:
            logger.info("event=early_separation_stopped task_id=%s", task_id)
            return
        finally:
            stop.set()
            watcher.cancel()
            _early_run = None
    elapsed = time.monotonic() - started
    logger.info(
        "event=stage_completed stage=separate_early task_id=%s elapsed_s=%.3f", task_id, elapsed
    )
    await job_tracker.record_job_run_milestone(
        task_id=task_id,
        user_id=task.user_id,
        video_name=task.file_name,
        stage_timings_update={"separate_early_s": round(elapsed, 2)},
    )
