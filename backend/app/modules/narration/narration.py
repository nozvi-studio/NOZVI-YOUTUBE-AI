"""Narration job queue: claims pending narration jobs and drives draft preparation and rendering.

Also the public entry point of the narration module; implementations live in:
- ``narration_errors``: error types
- ``narration_draft``: SRT inputs, review drafts, edits, provider config, output paths
- ``narration_cache``: per-cue synthesis cache and QC report
- ``narration_render``: TTS synthesis and audio mixdown
- ``narration_leases``: job lease reclaim/requeue/renew/heartbeat
"""

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import logging
import time
from uuid import UUID, uuid4

from sqlalchemy import select, update

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market, MarketGlobalConfig
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.modules.narration.narration_cache import (
    attach_qc_to_lines,
    cue_cache_dir,
    load_qc_report,
)
from backend.app.modules.narration.narration_draft import (
    Edits,
    Line,
    _has_speakable_text,
    attach_provider_config,
    auto_assign_unresolved_speakers,
    auto_split_long_lines,
    edit,
    export_path,
    fingerprint,
    inputs,
    is_empty_gap_line,
    output_path,
    prepare,
    upgrade_review,
    verify_media_owner,
)
from backend.app.modules.narration.narration_errors import (
    LineTooLong,
    NarrationPausedError,
    ReviewError,
)
from backend.app.modules.narration.narration_leases import (
    _narration_heartbeat_loop,
    reclaim_expired_leases,
    reclaim_interrupted_jobs,
    requeue_owned_jobs,
)
from backend.app.modules.narration.narration_render import render
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.speakers import speaker_review as speakers
from backend.app.modules.speakers import voice_roles
from backend.app.modules.tts import tts_gemini
from backend.app.shared import resource_lanes

__all__ = [
    "Edits",
    "Line",
    "LineTooLong",
    "NarrationPausedError",
    "ReviewError",
    "active_local_omnivoice_jobs",
    "attach_provider_config",
    "attach_qc_to_lines",
    "auto_assign_unresolved_speakers",
    "auto_split_long_lines",
    "cue_cache_dir",
    "edit",
    "export_path",
    "fingerprint",
    "inputs",
    "is_empty_gap_line",
    "load_qc_report",
    "output_path",
    "prepare",
    "process_next",
    "reclaim_expired_leases",
    "reclaim_interrupted_jobs",
    "render",
    "requeue_owned_jobs",
    "upgrade_review",
    "verify_media_owner",
]

logger = logging.getLogger(__name__)


_active_local_omnivoice_jobs = 0


def active_local_omnivoice_jobs() -> int:
    """Return the number of local-GPU OmniVoice synthesis jobs active in this process."""
    return _active_local_omnivoice_jobs


async def _safe_emit_narration_update(
    db,
    *,
    user_id,
    task_id,
    market_id,
    state: str,
    version: int,
    message: str | None = None,
    progress: dict | None = None,
    provider: str | None = None,
) -> None:
    if user_id is None:
        return
    try:
        from backend.app.modules.pipeline import batch_state
        await batch_state.emit_narration_update(
            db,
            user_id=user_id,
            task_id=task_id,
            market_id=market_id,
            state=state,
            version=version,
            message=message,
            progress=progress,
            provider=provider,
        )
    except Exception:
        pass


async def process_next(
    worker_id: UUID | None = None,
    *,
    allow_local_omnivoice: bool = True,
):
    """Claim one pending narration job, release DB lock during synthesis, then commit result."""
    global _active_local_omnivoice_jobs
    volume = speakers.volume_id()
    if not volume:
        return
    active_worker_id = worker_id or uuid4()
    claimed_local_omnivoice = False

    async with AsyncSessionLocal() as cloud_cfg_db:
        global_cfg = await cloud_cfg_db.get(MarketGlobalConfig, 1)
    omnivoice_api_url = (getattr(global_cfg, "omnivoice_api_url", "") or "").strip() if global_cfg else ""
    effective_omni_url = omnivoice_api_url or settings.OMNIVOICE_API_URL
    local_omni = resource_lanes.is_local_omnivoice_url(effective_omni_url)

    async with local_db.LocalAsyncSessionLocal() as db:
        stmt = local_db.with_for_update_safe(
            select(Narration)
            .where(Narration.volume == volume, Narration.state.in_(["preparing", "queued"]))
            .limit(1 if allow_local_omnivoice else 10),
            db,
            skip_locked=True,
        )
        candidates = list((await db.scalars(stmt)).all())
        job = None
        for cand in candidates:
            cand_draft = cand.draft if isinstance(cand.draft, dict) else {}
            is_local_omni_synth = (
                cand.state == "queued"
                and cand_draft.get("provider") == "omnivoice"
                and local_omni
            )
            if not allow_local_omnivoice and is_local_omni_synth:
                continue
            job = cand
            claimed_local_omnivoice = is_local_omni_synth
            break
        if not job:
            return
        task = await db.get(DubTask, job.task_id)
        initial_state = job.state
        prev_version = int(job.version or 0)
        draft_snapshot = dict(job.draft or {})
        task_id = job.task_id
        market_id = job.market_id
        async with AsyncSessionLocal() as cloud_mkt_db:
            market = await cloud_mkt_db.get(Market, market_id)
        omnivoice_api_key = (getattr(global_cfg, "omnivoice_api_key", "") or "").strip() if global_cfg else ""
        gemini_api_key = ""
        gemini_tts_model = settings.GEMINI_TTS_MODEL
        if global_cfg is not None:
            from backend.app.modules.markets import market_service
            gemini_api_key = market_service.resolve_gemini_api_key(global_cfg)
            gemini_tts_model = (getattr(global_cfg, "gemini_tts_model", "") or "").strip() or settings.GEMINI_TTS_MODEL
        else:
            gemini_api_key = settings.GEMINI_API_KEY
        total_spoken = sum(1 for l in draft_snapshot.get("lines", []) if _has_speakable_text(l.get("text")))
        task_user_id = getattr(task, "user_id", None)
        init_progress = {
            "completed": 0,
            "total": total_spoken,
            "percent": 0,
            "stage": "preparing" if initial_state == "preparing" else "synthesizing",
        }
        now_claim = datetime.now(timezone.utc)
        claimed_version = prev_version + 1
        if local_db.is_sqlite_session(db):
            cas_res = await db.execute(
                update(Narration)
                .where(
                    Narration.task_id == task_id,
                    Narration.market_id == market_id,
                    Narration.version == prev_version,
                    Narration.state.in_(["preparing", "queued"]),
                )
                .values(
                    draft={**draft_snapshot, "progress": init_progress},
                    state="running",
                    message=None,
                    locked_by=active_worker_id,
                    locked_at=now_claim,
                    version=claimed_version,
                )
            )
            if (cas_res.rowcount or 0) != 1:
                await db.rollback()
                return
        else:
            job.draft = {**draft_snapshot, "progress": init_progress}
            job.state = "running"
            job.message = None
            job.locked_by = active_worker_id
            job.locked_at = now_claim
            job.version = claimed_version
        await _safe_emit_narration_update(
            db,
            user_id=task_user_id,
            task_id=task_id,
            market_id=market_id,
            state="running",
            version=claimed_version,
            message=None,
            progress=init_progress,
            provider=draft_snapshot.get("provider") if isinstance(draft_snapshot, dict) else None,
        )
        try:
            from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log

            m_code = getattr(market, "code", "") or ""
            await safe_record_event_log(
                db,
                level="info",
                event_type="tts_started",
                message=f"Bắt đầu tạo giọng đọc TTS ({m_code or 'thị trường'}): {getattr(task, 'file_name', '')}",
                task_id=task_id,
                actor_id=task_user_id,
                metadata={
                    "marketId": str(market_id),
                    "marketCode": m_code,
                    "provider": draft_snapshot.get("provider") or "omnivoice",
                },
            )
        except Exception:
            pass
        await db.commit()

    next_state = "failed"
    next_draft = draft_snapshot
    next_message: str | None = None
    last_progress_write = 0.0
    last_progress_stage = ""
    latest_progress = dict(init_progress)
    hb_stop = asyncio.Event()
    if claimed_local_omnivoice:
        _active_local_omnivoice_jobs += 1
    hb_task = asyncio.create_task(
        _narration_heartbeat_loop(
            task_id, market_id, active_worker_id, claimed_version, hb_stop
        )
    )

    async def report_progress(completed: int, total: int, stage: str) -> None:
        nonlocal last_progress_write, last_progress_stage, latest_progress
        now = time.monotonic()
        percent = (
            99
            if stage == "encoding"
            else (min(98, round(completed * 98 / total)) if total > 0 else 0)
        )
        latest_progress = {
            "completed": completed,
            "total": total,
            "percent": percent,
            "stage": stage,
        }
        should_write = (
            stage != last_progress_stage
            or completed == total
            or completed == 1
            or (now - last_progress_write) >= 2.0
        )
        if not should_write:
            return
        last_progress_write = now
        last_progress_stage = stage
        if completed in (1, total) or completed % 25 == 0 or stage == "encoding":
            logger.info(
                "Narration %s/%s progress: %d/%d (%d%%, stage=%s)",
                task_id,
                market_id,
                completed,
                total,
                percent,
                stage,
            )
        progress_payload = dict(latest_progress)
        try:
            async with local_db.LocalAsyncSessionLocal() as progress_db:
                row = await progress_db.get(
                    Narration,
                    (task_id, market_id),
                    with_for_update=not local_db.is_sqlite_session(progress_db),
                )
                if not row or row.version != claimed_version:
                    raise NarrationPausedError("Bản đọc đã được tạm dừng.")
                row.draft = {**(row.draft or {}), "progress": progress_payload}
                await _safe_emit_narration_update(
                    progress_db,
                    user_id=task_user_id,
                    task_id=task_id,
                    market_id=market_id,
                    state="running",
                    version=claimed_version,
                    message=None,
                    progress=progress_payload,
                    provider=(row.draft or {}).get("provider") if isinstance(row.draft, dict) else None,
                )
                await progress_db.commit()
        except NarrationPausedError:
            raise
        except Exception:
            pass

    gemini_cost_usd_for_run = 0.0
    tts_started = time.monotonic()
    try:
        async with local_db.LocalAsyncSessionLocal() as verify_db:
            await verify_media_owner(verify_db, task)

        if initial_state == "preparing":
            next_draft = await prepare(task, market)
            auto_tts = "tts" in (getattr(task, "pipeline_steps", None) or [])
            if auto_tts:
                next_draft["lines"] = auto_assign_unresolved_speakers(next_draft["lines"])
                try:
                    async with AsyncSessionLocal() as cfg_db:
                        await attach_provider_config(cfg_db, task, market, next_draft)
                    next_state = "queued"
                    next_message = None
                except ReviewError as cfg_err:
                    next_state = "review"
                    next_message = str(cfg_err)
            else:
                next_state = "review"
                next_message = None
        elif draft_snapshot.get("mode") != voice_roles.MODE:
            async with local_db.LocalAsyncSessionLocal() as upgrade_db:
                row = await upgrade_db.get(
                    Narration,
                    (task_id, market_id),
                    with_for_update=not local_db.is_sqlite_session(upgrade_db),
                )
                if row and row.version == claimed_version:
                    await upgrade_review(upgrade_db, task, row)
                    await upgrade_db.commit()
                return
        else:
            if fingerprint(*inputs(task, market)) != draft_snapshot["fingerprint"]:
                raise ReviewError("Phụ đề đã thay đổi. Hãy phân tích lại.")
            if draft_snapshot.get("provider") == "omnivoice":
                await render(
                    task,
                    market,
                    draft_snapshot,
                    omnivoice_api_url=omnivoice_api_url,
                    omnivoice_api_key=omnivoice_api_key,
                    on_progress=report_progress,
                )
            elif draft_snapshot.get("provider") == "gemini_tts":
                gemini_usage: dict[str, int] = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "characters": 0,
                }
                await render(
                    task,
                    market,
                    draft_snapshot,
                    gemini_api_key=gemini_api_key,
                    gemini_tts_model=gemini_tts_model,
                    on_progress=report_progress,
                    usage_collector=gemini_usage,
                )
                try:
                    from backend.app.modules.markets import market_service
                    in_toks = int(gemini_usage.get("input_tokens", 0))
                    out_toks = int(gemini_usage.get("output_tokens", 0))
                    total_chars = int(gemini_usage.get("characters", 0))
                    if (
                        (in_toks > 0 or out_toks > 0 or total_chars > 0)
                        and getattr(task, "user_id", None) is not None
                    ):
                        cost_usd = tts_gemini.estimate_gemini_tts_cost_usd(
                            gemini_tts_model,
                            in_toks,
                            out_toks,
                        )
                        gemini_cost_usd_for_run = float(cost_usd or 0.0)
                        async with AsyncSessionLocal() as usage_db:
                            await market_service.record_api_usage(
                                usage_db,
                                user_id=task.user_id,
                                service_type="tts",
                                provider="gemini_tts",
                                model_name=gemini_tts_model,
                                cost_usd=cost_usd,
                                input_tokens=in_toks,
                                output_tokens=out_toks,
                                characters_count=total_chars,
                                market_id=market_id,
                                task_id=task_id,
                            )
                            await usage_db.commit()
                except Exception:
                    logger.warning("Failed to record Gemini TTS usage log for %s/%s", task_id, market_id)
            else:
                import inspect
                if "on_progress" in inspect.signature(render).parameters:
                    await render(task, market, draft_snapshot, on_progress=report_progress)
                else:
                    await render(task, market, draft_snapshot)
            next_draft = {
                **draft_snapshot,
                "progress": {
                    "completed": total_spoken,
                    "total": total_spoken,
                    "percent": 100,
                    "stage": "done",
                },
            }
            next_state = "ready"
            next_message = None
    except NarrationPausedError:
        logger.info("Narration job %s/%s paused cooperatively", task_id, market_id)
        return
    except LineTooLong as err:
        logger.warning("Narration job %s/%s failed with LineTooLong: %s", task_id, market_id, err)
        lines = []
        for line in draft_snapshot.get("lines", []):
            if (line["group"], line["start"]) == (err.group, err.start):
                warnings = list(dict.fromkeys([*line["warnings"], "Lời đọc vượt thời lượng của câu"]))
                line = {**line, "confirmed": False, "warnings": warnings}
            lines.append(line)
        next_draft = {
            **draft_snapshot,
            "lines": lines,
            "progress": {**latest_progress, "stage": "failed"},
        }
        next_state, next_message = "failed", str(err)
    except ReviewError as err:
        logger.warning("Narration job %s/%s failed with ReviewError: %s", task_id, market_id, err)
        next_draft = {
            **draft_snapshot,
            "progress": {**latest_progress, "stage": "failed"},
        }
        next_state, next_message = "failed", str(err)
    except Exception:
        logger.exception("Narration job %s/%s failed unexpectedly", task_id, market_id)
        next_draft = {
            **draft_snapshot,
            "progress": {**latest_progress, "stage": "failed"},
        }
        next_state = "failed"
        next_message = "Không thể hoàn tất xử lý. Hãy kiểm tra nguồn video, giọng đọc và kết nối rồi thử lại."
    finally:
        if claimed_local_omnivoice:
            _active_local_omnivoice_jobs = max(0, _active_local_omnivoice_jobs - 1)
        hb_stop.set()
        hb_task.cancel()
        with suppress(asyncio.CancelledError):
            await hb_task

    tts_elapsed_s = time.monotonic() - tts_started
    enqueued_render = False
    async with local_db.LocalAsyncSessionLocal() as db:
        row = await db.get(
            Narration,
            (task_id, market_id),
            with_for_update=not local_db.is_sqlite_session(db),
        )
        if not row or row.version != claimed_version:
            return
        row.draft = next_draft
        row.state = next_state
        row.message = next_message
        row.locked_by = None
        row.locked_at = None
        row.version += 1
        await _safe_emit_narration_update(
            db,
            user_id=task_user_id,
            task_id=task_id,
            market_id=market_id,
            state=next_state,
            version=row.version,
            message=next_message,
            progress=next_draft.get("progress") if isinstance(next_draft, dict) else None,
            provider=next_draft.get("provider") if isinstance(next_draft, dict) else None,
        )
        if next_state == "ready":
            try:
                from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log

                m_code = getattr(market, "code", "") or ""
                await safe_record_event_log(
                    db,
                    level="success",
                    event_type="tts_completed",
                    message=f"Hoàn tất tạo giọng đọc TTS ({m_code or 'thị trường'}): {getattr(task, 'file_name', '')}",
                    task_id=task_id,
                    actor_id=task_user_id,
                    metadata={
                        "marketId": str(market_id),
                        "marketCode": m_code,
                        "provider": draft_snapshot.get("provider") or "omnivoice",
                    },
                )
            except Exception:
                pass
            try:
                from backend.app.modules.render import video_renderer

                enqueued_render = await video_renderer.enqueue_render_if_enabled(
                    db,
                    task_id=task_id,
                    market_id=market_id,
                )
            except Exception:
                logger.warning("Failed to auto-enqueue render job for %s/%s", task_id, market_id)
        elif next_state == "failed":
            try:
                from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log

                m_code = getattr(market, "code", "") or ""
                await safe_record_event_log(
                    db,
                    level="error",
                    event_type="tts_failed",
                    message=f"Lỗi tạo giọng đọc TTS ({m_code or 'thị trường'}): {next_message or 'không xác định'}",
                    task_id=task_id,
                    actor_id=task_user_id,
                    metadata={
                        "marketId": str(market_id),
                        "marketCode": m_code,
                        "provider": draft_snapshot.get("provider") or "omnivoice",
                    },
                )
            except Exception:
                pass
        await db.commit()

    if next_state in {"ready", "failed"} and task is not None:
        m_code = getattr(market, "code", "") or ""
        await job_tracker.record_job_run_milestone(
            task_id=task_id,
            user_id=task_user_id,
            video_name=getattr(task, "file_name", ""),
            folder_name=getattr(task, "resolved_output_folder_id", None) or getattr(task, "target_output_folder_id", None),
            duration_sec=getattr(task, "duration", None),
            pipeline_steps=list(getattr(task, "pipeline_steps", None) or []),
            market_codes=[m_code] if m_code else None,
            current_stage=("render" if enqueued_render else "completed") if next_state == "ready" else "tts",
            status=("running" if enqueued_render else "completed") if next_state == "ready" else "failed",
            progress_pct=(85 if enqueued_render else 100) if next_state == "ready" else None,
            delta_cost_usd=gemini_cost_usd_for_run,
            error_message=next_message if next_state == "failed" else None,
            clear_error=(next_state == "ready"),
            stage_timings_update=(
                {f"tts_s:{m_code}": round(tts_elapsed_s, 2)} if next_state == "ready" else None
            ),
        )
