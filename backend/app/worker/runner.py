import asyncio
from collections.abc import Callable
from contextlib import suppress
import json
import logging
from pathlib import Path
import signal
from typing import Any
from uuid import UUID, uuid4

import asyncpg
from backend.app.worker.machine import MachineMonitor
from backend.app.models.profile import Profile
from backend.app.models.worker_machine import WorkerMachine
from backend.app.shared import hardware_policy
from backend.app.shared import keep_awake as keep_awake_module
from backend.app.modules.narration import narration
from backend.app.shared import resource_lanes
from backend.app.modules.translation import srt_translator
from backend.app.modules.render import background_audio
from backend.app.modules.render import video_renderer
from sqlalchemy import select

from backend.app.core import config as config_module
from backend.app.core import database, local_db
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import job_tracker
from backend.app.shared import media_processor
from backend.app.shared import sse_hub
from backend.app.modules.pipeline import transvoice_logs
from backend.app.modules.pipeline import tus_uploads
from backend.app.worker.job_queue import (
    _requeue_task_for_graceful_shutdown,
    claim_next_task,
    reclaim_expired_leases,
)
from backend.app.worker.stages import failure_handling
from backend.app.worker.stages.failure_handling import _is_task_cancelled_in_db
from backend.app.worker.stages.srt_stage import run_srt_stage
from backend.app.worker.stages.task_context import (
    TaskRunContext,
    load_owned_task,
    new_task_run_context,
    start_heartbeat,
)
from backend.app.worker.state import (
    ScratchDiskBusyError,
    TaskLeaseLostError,
)

logger = logging.getLogger(__name__)


def _enable_tcp_keepalive(conn: asyncpg.Connection) -> None:
    """Best-effort enable TCP keepalive on asyncpg underlying transport socket."""
    sse_hub.enable_tcp_keepalive(conn)


async def _cancel_listener_loop(
    in_flight_cancel_events: dict[UUID, asyncio.Event],
    stop_event: asyncio.Event,
) -> None:
    """Dedicated asyncpg LISTEN connection signaling instant cooperative cancellation."""
    dsn = sse_hub._normalize_asyncpg_dsn(config_module.settings.DATABASE_URL)
    if not dsn:
        return

    def _on_cancel_notify(
        _connection: Any,
        _pid: int,
        _channel: str,
        payload: str,
    ) -> None:
        try:
            data = json.loads(payload)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict) or data.get("status") != "cancelled":
            return
        raw_task_id = data.get("taskId") or data.get("task_id")
        if not raw_task_id:
            return
        try:
            task_uuid = UUID(str(raw_task_id))
        except ValueError:
            return
        cancel_ev = in_flight_cancel_events.get(task_uuid)
        if cancel_ev is not None:
            logger.info("Instant cancel signal received for in-flight task %s", task_uuid)
            cancel_ev.set()

    if local_db.is_local_sqlite_mode():
        # Local SQLite mode avoids opening an idle Supabase LISTEN connection
        return
    await sse_hub.run_asyncpg_listen_loop(
        dsn=dsn,
        channel=sse_hub.DUB_PROGRESS_CHANNEL,
        on_notify=_on_cancel_notify,
        application_name="nozvi-media-worker-cancel-listener",
        stop_event=stop_event,
        log_label="Worker cancel listener",
    )


async def process_task(
    task_id: UUID,
    worker_id: UUID,
    *,
    cancel_event: asyncio.Event | None = None,
    worker_stop_event: asyncio.Event | None = None,
    on_download_finished: Callable[[], None] | None = None,
    on_schedule_translate: Callable[[UUID, list[UUID], UUID], None] | None = None,
    on_srt_completed: Callable[[UUID], None] | None = None,
) -> None:
    """Execute end-to-end download/extract/delete-source/transcribe/upload/cleanup pipeline."""
    ctx = new_task_run_context(
        task_id,
        worker_id,
        cancel_event=cancel_event,
        worker_stop_event=worker_stop_event,
        on_download_finished=on_download_finished,
    )
    try:
        async with local_db.LocalAsyncSessionLocal() as db:
            # 1. Load the claimed task and verify this worker still owns the lease.
            task = await load_owned_task(db, ctx)
            if task is None:
                return
            # 2. Keep the lease alive while the pipeline runs.
            heartbeat_stop_event = start_heartbeat(ctx, task)
            # 3. Run the Step 1 SRT pipeline, racing it against cancel / lease loss.
            await _run_srt_pipeline_until_done_or_cancelled(
                db, task, ctx, heartbeat_stop_event, on_schedule_translate
            )
    except ScratchDiskBusyError:
        await failure_handling.handle_scratch_disk_busy(ctx)
    except (TaskLeaseLostError, asyncio.CancelledError):
        await failure_handling.handle_stop_or_lease_loss(ctx)
    except Exception as err:
        await failure_handling.handle_pipeline_failure(ctx, err)
    finally:
        await failure_handling.finalize_task_run(ctx)
    if ctx.final_status == "completed" and on_srt_completed is not None:
        on_srt_completed(task_id)


async def _run_srt_pipeline_until_done_or_cancelled(
    db: Any,
    task: DubTask,
    ctx: TaskRunContext,
    heartbeat_stop_event: asyncio.Event,
    on_schedule_translate: Callable[[UUID, list[UUID], UUID], None] | None,
) -> None:
    """Run run_srt_stage; on cancel/lease loss stop it and record requeue/cancel outcome.

    ``run_srt_stage`` is looked up in this module at call time (tests patch
    ``runner.run_srt_stage``).
    """
    task_id = ctx.task_id
    worker_id = ctx.worker_id
    attempts = ctx.attempts
    workspace_dir = ctx.workspace_dir
    lost_lease_event = ctx.lost_lease_event
    worker_stop_event = ctx.worker_stop_event
    pipeline_task = asyncio.create_task(
        run_srt_stage(
            db=db,
            task=task,
            worker_id=worker_id,
            attempts=attempts,
            workspace_dir=workspace_dir,
            task_dir=ctx.task_dir,
            lost_lease_event=lost_lease_event,
            reserved_state=ctx.reserved_state,
            heartbeat_stop_event=heartbeat_stop_event,
            on_download_finished=ctx.on_download_finished,
            on_schedule_translate=on_schedule_translate,
            timings=ctx.timings,
        )
    )
    cancel_waiter = asyncio.create_task(lost_lease_event.wait())
    try:
        done, _pending = await asyncio.wait(
            {pipeline_task, cancel_waiter},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if cancel_waiter in done and not pipeline_task.done():
            pipeline_task.cancel()
            with suppress(asyncio.CancelledError, TaskLeaseLostError):
                await pipeline_task
            if worker_stop_event is not None and worker_stop_event.is_set():
                ctx.requeued_cleanly = await _requeue_task_for_graceful_shutdown(
                    task_id, worker_id, attempts
                )
                ctx.preserve_retry_segments = media_processor.has_reusable_audio_segments(
                    workspace_dir, task_id
                )
                if ctx.requeued_cleanly:
                    ctx.final_status = "requeued"
            elif await _is_task_cancelled_in_db(task_id):
                ctx.final_status = "cancelled"
            return
        if not cancel_waiter.done():
            cancel_waiter.cancel()
            with suppress(asyncio.CancelledError):
                await cancel_waiter
        await pipeline_task
        ctx.final_status = "completed"
        await transvoice_logs.safe_record_event_log(
            db,
            level="success",
            event_type="task_completed",
            message=f"Hoàn tất tách phụ đề SRT và lưu vào thư mục data: {task.file_name}",
            task_id=task.id,
            actor_id=task.user_id,
        )
        await db.commit()
    finally:
        if not cancel_waiter.done():
            cancel_waiter.cancel()
            with suppress(asyncio.CancelledError):
                await cancel_waiter
        if not pipeline_task.done():
            pipeline_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await pipeline_task


async def run_worker_loop(*, stop_event: asyncio.Event | None = None) -> None:
    """Entrypoint loop for media-worker container (`python -m backend.app.worker`)."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [media-worker] %(message)s",
    )
    config_module.validate_phase3_runtime_settings()
    httpx_log_level = getattr(
        logging, config_module.settings.WORKER_HTTPX_LOG_LEVEL, logging.WARNING
    )
    logging.getLogger("httpx").setLevel(httpx_log_level)
    logging.getLogger("httpcore").setLevel(httpx_log_level)

    worker_id = uuid4()
    workspace_dir = Path(config_module.settings.MEDIA_WORKSPACE_DIR)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    machine = MachineMonitor(workspace_dir, worker_id)
    narration_jobs: set[asyncio.Task[None]] = set()
    next_narration_poll = 0.0
    render_jobs: set[asyncio.Task[bool]] = set()
    next_render_poll = 0.0

    stop_event = stop_event if stop_event is not None else asyncio.Event()
    max_downloads = max(1, config_module.settings.MAX_CONCURRENT_DRIVE_DOWNLOADS)
    in_flight_cancel_events: dict[UUID, asyncio.Event] = {}
    in_flight_runners: dict[UUID, asyncio.Task[None]] = {}
    translate_jobs: set[asyncio.Task[None]] = set()
    separation_jobs: set[asyncio.Task[None]] = set()
    active_gdrive_downloads: dict[UUID, object] = {}
    wake_poll_event = asyncio.Event()
    last_janitor_run = 0.0
    last_hardware_sync = 0.0

    async def _sync_hardware_policy() -> hardware_policy.HardwareLimits:
        try:
            async with database.AsyncSessionLocal() as hw_db:
                mode_row = (
                    await hw_db.execute(
                        select(Profile.hardware_mode)
                        .join(WorkerMachine, WorkerMachine.user_id == Profile.id)
                        .where(WorkerMachine.machine_id == machine.identity)
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if mode_row is None:
                    mode_row = (
                        await hw_db.execute(
                            select(Profile.hardware_mode)
                            .where(Profile.is_active.is_(True))
                            .order_by(Profile.updated_at.desc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()
            limits = hardware_policy.set_active_hardware_mode(
                mode_row, apply_priority=True
            )
        except Exception as err:
            logger.debug("Hardware mode sync skipped: %s", type(err).__name__)
            limits = hardware_policy.get_active_hardware_limits()
        resource_lanes.lanes.configure_from_limits(limits)
        return limits

    active_limits = await _sync_hardware_policy()
    max_jobs = max(1, active_limits.max_concurrent_media_jobs)
    max_render_jobs = max(1, active_limits.max_concurrent_render_jobs)

    def _schedule_background_translate(
        tid: UUID,
        market_ids: list[UUID],
        actor_user_id: UUID,
    ) -> None:
        async def _run_bg_translate() -> None:
            try:
                async with resource_lanes.lanes.network.hold(
                    label=f"translate:{tid}",
                    cancel_event=stop_event,
                ):
                    await srt_translator.run_task_translations_for_markets(
                        tid,
                        market_ids,
                        actor_user_id=actor_user_id,
                    )
            except resource_lanes.LaneCancelledError:
                pass
            except Exception as err:
                logger.warning(
                    "event=auto_chain_translate_error task_id=%s error=%s",
                    tid,
                    err,
                )

        t_task = asyncio.create_task(_run_bg_translate())
        t_task.add_done_callback(lambda _t: wake_poll_event.set())
        translate_jobs.add(t_task)

    def _schedule_early_separation(tid: UUID) -> None:
        async def _run() -> None:
            try:
                await background_audio.separate_early(tid)
            except Exception as err:
                # Render separates the audio itself when this did not finish.
                logger.warning("event=early_separation_error task_id=%s error=%s", tid, err)

        s_task = asyncio.create_task(_run())
        s_task.add_done_callback(separation_jobs.discard)
        separation_jobs.add(s_task)

    def _release_gdrive_download_slot(tid: UUID, slot_token: object | None) -> None:
        if slot_token is None:
            return
        if active_gdrive_downloads.get(tid) is slot_token:
            active_gdrive_downloads.pop(tid, None)
            wake_poll_event.set()

    def _request_graceful_shutdown() -> None:
        stop_event.set()
        for ev in list(in_flight_cancel_events.values()):
            ev.set()

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with suppress(NotImplementedError):
                loop.add_signal_handler(sig, _request_graceful_shutdown)

    cancel_listener_task: asyncio.Task[None] | None = None
    if config_module.settings.WORKER_PROCESSES <= 1:
        cancel_listener_task = asyncio.create_task(
            _cancel_listener_loop(in_flight_cancel_events, stop_event)
        )

    logger.info(
        "media-worker started (worker_id=%s, max_concurrent_jobs=%d, max_concurrent_render=%d, max_concurrent_downloads=%d, lanes=gpu:%d/cpu:%d/nvenc:%d/net:%d, workspace=%s)",
        worker_id,
        max_jobs,
        max_render_jobs,
        max_downloads,
        active_limits.gpu_compute_slots,
        active_limits.cpu_heavy_slots,
        active_limits.nvenc_render_slots,
        active_limits.network_slots,
        workspace_dir,
    )
    try:
        reclaimed_narrations = await narration.reclaim_expired_leases()
        if reclaimed_narrations:
            logger.info("Reclaimed %d expired narration lease(s)", reclaimed_narrations)
    except Exception as err:
        logger.warning("Narration startup lease recovery error: %s", type(err).__name__)
    try:
        reclaimed_renders = await video_renderer.reclaim_expired_leases()
        if reclaimed_renders:
            logger.info("Reclaimed %d expired render lease(s)", reclaimed_renders)
    except Exception as err:
        logger.warning("Render startup lease recovery error: %s", type(err).__name__)

    async def _run_managed_task(
        target_task_id: UUID,
        previous_runner: asyncio.Task[None] | None,
        task_cancel_event: asyncio.Event,
        download_slot_token: object | None,
    ) -> None:
        current = asyncio.current_task()
        try:
            if previous_runner is not None and not previous_runner.done():
                with suppress(Exception):
                    await previous_runner
            await process_task(
                task_id=target_task_id,
                worker_id=worker_id,
                cancel_event=task_cancel_event,
                worker_stop_event=stop_event,
                on_download_finished=lambda: _release_gdrive_download_slot(
                    target_task_id, download_slot_token
                ),
                on_schedule_translate=_schedule_background_translate,
                on_srt_completed=_schedule_early_separation,
            )
        finally:
            _release_gdrive_download_slot(target_task_id, download_slot_token)
            if in_flight_cancel_events.get(target_task_id) is task_cancel_event:
                in_flight_cancel_events.pop(target_task_id, None)
            if in_flight_runners.get(target_task_id) is current:
                in_flight_runners.pop(target_task_id, None)
            wake_poll_event.set()

    try:
        while not stop_event.is_set():
            wake_poll_event.clear()
            now_monotonic = loop.time()
            if now_monotonic - last_hardware_sync >= 5.0:
                last_hardware_sync = now_monotonic
                active_limits = await _sync_hardware_policy()
                max_jobs = max(1, active_limits.max_concurrent_media_jobs)
                max_render_jobs = max(1, active_limits.max_concurrent_render_jobs)
            if now_monotonic - last_janitor_run >= 30.0:
                last_janitor_run = now_monotonic
                try:
                    async with local_db.LocalAsyncSessionLocal() as janitor_db:
                        reclaimed = await reclaim_expired_leases(
                            janitor_db,
                            workspace_dir,
                            in_flight_task_ids=set(in_flight_runners.keys()),
                        )
                        cleaned_tus = await tus_uploads.cleanup_abandoned_tus_uploads(
                            workspace_dir=workspace_dir,
                            db=janitor_db,
                            ttl_hours=config_module.settings.TUS_UPLOAD_TTL_HOURS,
                        )
                    reclaimed_narr = await narration.reclaim_expired_leases()
                    reclaimed_rend = await video_renderer.reclaim_expired_leases()
                    if reclaimed or cleaned_tus or reclaimed_narr or reclaimed_rend:
                        logger.info(
                            "Janitor sweep completed: task_leases=%d, narration_leases=%d, render_leases=%d, cleaned_tus=%d",
                            reclaimed,
                            reclaimed_narr,
                            reclaimed_rend,
                            cleaned_tus,
                        )
                except Exception as err:
                    logger.warning("Janitor sweep error: %s", type(err).__name__)

            for tid, runner in list(in_flight_runners.items()):
                if runner.done():
                    in_flight_runners.pop(tid, None)
                    in_flight_cancel_events.pop(tid, None)
                    active_gdrive_downloads.pop(tid, None)

            claimed_any = False
            for tj in list(translate_jobs):
                if tj.done():
                    translate_jobs.discard(tj)
                    try:
                        tj.result()
                    except Exception as err:
                        logger.warning("Background translate task: %s", type(err).__name__)
            for nj in list(narration_jobs):
                if nj.done():
                    narration_jobs.discard(nj)
                    try:
                        nj.result()
                    except Exception as err:
                        logger.warning("Narration queue: %s", type(err).__name__)
            for rj in list(render_jobs):
                if rj.done():
                    render_jobs.discard(rj)
                    try:
                        rj.result()
                    except Exception as err:
                        logger.warning("Render queue: %s", type(err).__name__)
            async def _claim_one_step1_task() -> bool:
                nonlocal claimed_any
                allow_gdrive = len(active_gdrive_downloads) < max_downloads
                try:
                    async with local_db.LocalAsyncSessionLocal() as poll_db:
                        claimed = await claim_next_task(
                            db=poll_db,
                            worker_id=worker_id,
                            lease_timeout_sec=config_module.settings.WORKER_LEASE_TIMEOUT_SEC,
                            allow_gdrive=allow_gdrive,
                        )
                except Exception as err:
                    logger.warning("Queue poll error: %s", type(err).__name__)
                    return False

                if claimed is None:
                    return False

                claimed_any = True
                logger.info("Claimed task %s (attempt=%d)", claimed.id, claimed.attempts)
                download_slot_token: object | None = None
                if claimed.source_type == "gdrive" and claimed.status == "downloading":
                    download_slot_token = object()
                    active_gdrive_downloads[claimed.id] = download_slot_token
                prev_runner = in_flight_runners.get(claimed.id)
                cancel_ev = asyncio.Event()
                in_flight_cancel_events[claimed.id] = cancel_ev
                runner = asyncio.create_task(
                    _run_managed_task(
                        claimed.id,
                        prev_runner,
                        cancel_ev,
                        download_slot_token,
                    )
                )
                in_flight_runners[claimed.id] = runner
                return True

            active_total = (
                len(in_flight_runners)
                + len(narration_jobs)
                + len(render_jobs)
                + len(translate_jobs)
                + len(separation_jobs)
            )
            benchmark_pending = await machine.poll(idle=active_total == 0)

            step1_limit = max(2, max_jobs)
            render_lane_limit = max(
                1,
                min(
                    max_render_jobs,
                    active_limits.cpu_heavy_slots + active_limits.nvenc_render_slots,
                ),
            )
            narration_lane_limit = max(
                1,
                active_limits.gpu_compute_slots + active_limits.network_slots,
            )

            # Guarantee Step 1 (Drive/Upload SRT) is never starved by render/narration lanes
            if (
                not benchmark_pending
                and len(in_flight_runners) < step1_limit
                and not stop_event.is_set()
            ):
                await _claim_one_step1_task()

            # Step 4 Render lane: 1 CPU vocal separation + 1..2 NVENC renders in parallel
            if (
                not benchmark_pending
                and len(render_jobs) < render_lane_limit
                and now_monotonic >= next_render_poll
                and not stop_event.is_set()
            ):
                render_slots = render_lane_limit - len(render_jobs)
                for _ in range(render_slots):
                    rj_task = asyncio.create_task(
                        video_renderer.process_next(
                            worker_id=worker_id,
                            preferred_encoder=machine.render_encoder,
                        )
                    )
                    rj_task.add_done_callback(lambda _t: wake_poll_event.set())
                    render_jobs.add(rj_task)
                next_render_poll = now_monotonic + 5

            # Step 3 Narration lane: one local-GPU OmniVoice job plus one that fills its GPU gaps;
            # preparing and cloud/remote TTS jobs still run concurrently on network lane.
            if (
                not benchmark_pending
                and len(narration_jobs) < narration_lane_limit
                and now_monotonic >= next_narration_poll
                and not stop_event.is_set()
            ):
                local_omni_busy = (
                    narration.active_local_omnivoice_jobs() > active_limits.gpu_compute_slots
                )
                if not local_omni_busy:
                    nj_task = asyncio.create_task(
                        narration.process_next(
                            worker_id=worker_id,
                            allow_local_omnivoice=True,
                        )
                    )
                    nj_task.add_done_callback(lambda _t: wake_poll_event.set())
                    narration_jobs.add(nj_task)
                elif len(narration_jobs) < active_limits.network_slots:
                    nj_task = asyncio.create_task(
                        narration.process_next(
                            worker_id=worker_id,
                            allow_local_omnivoice=False,
                        )
                    )
                    nj_task.add_done_callback(lambda _t: wake_poll_event.set())
                    narration_jobs.add(nj_task)
                next_narration_poll = now_monotonic + 5

            while (
                not benchmark_pending
                and len(in_flight_runners) < step1_limit
                and not stop_event.is_set()
            ):
                if not await _claim_one_step1_task():
                    break

            has_active_work = bool(
                in_flight_runners
                or render_jobs
                or narration_jobs
                or translate_jobs
                or separation_jobs
            )
            keep_awake_module.keep_awake.set_active(has_active_work)

            if not claimed_any and not wake_poll_event.is_set():
                stop_waiter = asyncio.create_task(stop_event.wait())
                wake_waiter = asyncio.create_task(wake_poll_event.wait())
                try:
                    await asyncio.wait(
                        {stop_waiter, wake_waiter},
                        timeout=2.0,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    for waiter in (stop_waiter, wake_waiter):
                        if not waiter.done():
                            waiter.cancel()
                            with suppress(asyncio.CancelledError):
                                await waiter
    finally:
        keep_awake_module.keep_awake.set_active(False)
        _request_graceful_shutdown()
        await machine.close()
        if separation_jobs:
            for sj in list(separation_jobs):
                sj.cancel()
            await asyncio.gather(*separation_jobs, return_exceptions=True)
        if translate_jobs:
            for tj in list(translate_jobs):
                tj.cancel()
            await asyncio.gather(*translate_jobs, return_exceptions=True)
        if narration_jobs:
            for tj in list(translate_jobs):
                if tj.done():
                    translate_jobs.discard(tj)
                    try:
                        tj.result()
                    except Exception as err:
                        logger.warning("Background translate task: %s", type(err).__name__)
            for nj in list(narration_jobs):
                nj.cancel()
            await asyncio.gather(*narration_jobs, return_exceptions=True)
        if render_jobs:
            for rj in list(render_jobs):
                rj.cancel()
            await asyncio.gather(*render_jobs, return_exceptions=True)
        with suppress(Exception):
            await narration.requeue_owned_jobs(worker_id)
        with suppress(Exception):
            await video_renderer.requeue_owned_jobs(worker_id)
        if cancel_listener_task is not None:
            cancel_listener_task.cancel()
            with suppress(asyncio.CancelledError):
                await cancel_listener_task
        remaining = list(in_flight_runners.values())
        logger.info("media-worker shutting down; waiting for %d active job(s)", len(remaining))
        if remaining:
            await asyncio.gather(*remaining, return_exceptions=True)
        logger.info("media-worker stopped cleanly")
