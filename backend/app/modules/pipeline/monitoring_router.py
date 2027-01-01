"""TransVoice observability endpoints: job runs, activity logs, live monitoring."""

import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.job_run import JobRun
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.profile import Profile
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask, DubTaskChunk, TransvoiceEventLog
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.pipeline import monitoring_service
from backend.app.modules.pipeline import transvoice_logs

router = APIRouter()


@router.get("/job-runs")
async def list_transvoice_job_runs(
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    machineName: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List cloud-tracked job execution summaries from Supabase `public.job_runs`."""
    try:
        items, total = await job_tracker.list_job_runs(
            db,
            user_id=current_profile.id,
            is_admin=(current_profile.role == "admin"),
            status=status,
            machine_name=machineName,
            search=search,
            limit=pageSize,
            offset=(page - 1) * pageSize,
        )
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Không thể tải danh sách theo dõi công việc lúc này. Vui lòng thử lại.",
        )
    return {
        "items": items,
        "total": total,
        "page": page,
        "pageSize": pageSize,
    }


@router.get("/logs")
async def list_transvoice_logs(
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=100),
    level: str | None = Query(default=None),
    step: str | None = Query(default=None),
    videoId: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List TransVoice activity logs from Supabase Cloud with pagination, filters, and RBAC."""
    use_job_runs = local_db.is_local_sqlite_mode()
    filters: list[Any] = []
    if current_profile.role != "admin":
        if use_job_runs:
            filters.append(
                or_(
                    TransvoiceEventLog.actor_id == current_profile.id,
                    JobRun.user_id == current_profile.id,
                )
            )
        else:
            filters.append(
                or_(
                    TransvoiceEventLog.actor_id == current_profile.id,
                    DubTask.user_id == current_profile.id,
                )
            )

    clean_level = (level or "").strip().lower()
    if clean_level and clean_level != "all" and clean_level in transvoice_logs.VALID_LOG_LEVELS:
        filters.append(TransvoiceEventLog.level == clean_level)

    clean_step = (step or "").strip().lower()
    if clean_step == "translate":
        filters.append(TransvoiceEventLog.event_type.like("task_translate_%"))
    elif clean_step == "tts":
        filters.append(TransvoiceEventLog.event_type.like("tts_%"))
    elif clean_step == "render":
        filters.append(TransvoiceEventLog.event_type.like("render_%"))
    elif clean_step == "srt_file":
        filters.append(TransvoiceEventLog.event_type.like("srt_job_%"))
    elif clean_step == "auth":
        filters.append(TransvoiceEventLog.event_type.like("auth_%"))
    elif clean_step == "market":
        filters.append(TransvoiceEventLog.event_type.like("market_%"))
    elif clean_step == "srt":
        filters.append(~TransvoiceEventLog.event_type.like("market_%"))
        filters.append(~TransvoiceEventLog.event_type.like("auth_%"))
        filters.append(~TransvoiceEventLog.event_type.like("srt_job_%"))
        filters.append(~TransvoiceEventLog.event_type.like("task_translate_%"))
        filters.append(~TransvoiceEventLog.event_type.like("tts_%"))
        filters.append(~TransvoiceEventLog.event_type.like("render_%"))

    if videoId:
        try:
            task_uuid = UUID(videoId.strip())
        except ValueError:
            return {"items": [], "total": 0, "page": page, "pageSize": pageSize}
        filters.append(TransvoiceEventLog.task_id == task_uuid)

    clean_search = (search or "").strip()
    if clean_search:
        pattern = f"%{clean_search}%"
        title_col = JobRun.video_name if use_job_runs else DubTask.file_name
        filters.append(
            or_(
                TransvoiceEventLog.message.ilike(pattern),
                title_col.ilike(pattern),
                Profile.email.ilike(pattern),
                Profile.full_name.ilike(pattern),
            )
        )

    try:
        if use_job_runs:
            actor_join_cond = func.coalesce(TransvoiceEventLog.actor_id, JobRun.user_id) == Profile.id
            count_stmt = (
                select(func.count(TransvoiceEventLog.id))
                .select_from(TransvoiceEventLog)
                .outerjoin(JobRun, TransvoiceEventLog.task_id == JobRun.id)
                .outerjoin(Profile, actor_join_cond)
            )
            rows_stmt = (
                select(
                    TransvoiceEventLog,
                    JobRun.video_name,
                    Profile.email,
                    Profile.full_name,
                )
                .outerjoin(JobRun, TransvoiceEventLog.task_id == JobRun.id)
                .outerjoin(Profile, actor_join_cond)
                .order_by(desc(TransvoiceEventLog.created_at))
                .limit(pageSize)
                .offset((page - 1) * pageSize)
            )
        else:
            actor_join_cond = func.coalesce(TransvoiceEventLog.actor_id, DubTask.user_id) == Profile.id
            count_stmt = (
                select(func.count(TransvoiceEventLog.id))
                .select_from(TransvoiceEventLog)
                .outerjoin(DubTask, TransvoiceEventLog.task_id == DubTask.id)
                .outerjoin(Profile, actor_join_cond)
            )
            rows_stmt = (
                select(
                    TransvoiceEventLog,
                    DubTask.file_name,
                    Profile.email,
                    Profile.full_name,
                )
                .outerjoin(DubTask, TransvoiceEventLog.task_id == DubTask.id)
                .outerjoin(Profile, actor_join_cond)
                .order_by(desc(TransvoiceEventLog.created_at))
                .limit(pageSize)
                .offset((page - 1) * pageSize)
            )
        if filters:
            count_stmt = count_stmt.where(*filters)
            rows_stmt = rows_stmt.where(*filters)
        total = int((await db.execute(count_stmt)).scalar() or 0)
        rows = (await db.execute(rows_stmt)).all()
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Không thể tải nhật ký hệ thống lúc này. Vui lòng thử lại.",
        )

    items = [
        {
            "id": str(log.id),
            "videoId": str(log.task_id) if log.task_id else None,
            # SRT files translated on their own have no video row.
            "videoTitle": file_name or (log.metadata_json or {}).get("fileName"),
            "actorId": str(log.actor_id) if log.actor_id else None,
            "actorEmail": actor_email,
            "actorName": actor_name,
            "level": log.level,
            "eventType": log.event_type,
            "message": log.message,
            "metadata": log.metadata_json,
            "createdAt": log.created_at.isoformat() if log.created_at else None,
        }
        for log, file_name, actor_email, actor_name in rows
    ]
    return {
        "items": items,
        "total": total,
        "page": page,
        "pageSize": pageSize,
    }


@router.get("/monitoring")
async def get_transvoice_monitoring(
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return host resource utilization and active 4-step pipeline telemetry."""
    resources = await asyncio.to_thread(monitoring_service.collect_system_resources)
    is_admin = current_profile.role == "admin"
    is_sqlite = local_db.is_sqlite_session(db)

    sys_srt = int(
        (
            await db.execute(
                select(func.count(DubTask.id)).where(
                    DubTask.status.in_(monitoring_service.ACTIVE_TASK_STATUSES)
                )
            )
        ).scalar()
        or 0
    )
    sys_translate = int(
        (
            await db.execute(
                select(func.count(DubTask.id)).where(
                    DubTask.translate_status.in_(("queued", "translating"))
                )
            )
        ).scalar()
        or 0
    )
    sys_tts = int(
        (
            await db.execute(
                select(func.count(Narration.task_id)).where(
                    Narration.state.in_(("preparing", "queued", "running"))
                )
            )
        ).scalar()
        or 0
    )
    sys_render = int(
        (
            await db.execute(
                select(func.count(RenderJob.task_id)).where(
                    RenderJob.state.in_(("queued", "separating", "mixing"))
                )
            )
        ).scalar()
        or 0
    )
    system_active_count = sys_srt + sys_translate + sys_tts + sys_render

    srt_stmt = (
        select(DubTask)
        .where(DubTask.status.in_(monitoring_service.ACTIVE_TASK_STATUSES))
        .order_by(desc(DubTask.updated_at))
        .limit(20)
    )
    tr_stmt = (
        select(DubTask)
        .where(DubTask.translate_status.in_(("queued", "translating")))
        .order_by(desc(DubTask.updated_at))
        .limit(15)
    )
    tts_stmt = (
        select(Narration, DubTask)
        .join(DubTask, Narration.task_id == DubTask.id)
        .where(Narration.state.in_(("preparing", "queued", "running")))
        .limit(15)
    )
    render_stmt = (
        select(RenderJob, DubTask)
        .join(DubTask, RenderJob.task_id == DubTask.id)
        .where(RenderJob.state.in_(("queued", "separating", "mixing")))
        .order_by(desc(RenderJob.updated_at))
        .limit(15)
    )
    if not is_admin and not is_sqlite:
        srt_stmt = srt_stmt.where(DubTask.user_id == current_profile.id)
        tr_stmt = tr_stmt.where(DubTask.user_id == current_profile.id)
        tts_stmt = tts_stmt.where(DubTask.user_id == current_profile.id)
        render_stmt = render_stmt.where(DubTask.user_id == current_profile.id)

    active_tasks = list((await db.execute(srt_stmt)).scalars().all())
    tr_tasks = list((await db.execute(tr_stmt)).scalars().all())
    tts_rows = list((await db.execute(tts_stmt)).all())
    render_rows = list((await db.execute(render_stmt)).all())

    needed_user_ids: set[UUID] = set()
    needed_market_ids: set[UUID] = set()
    if is_admin:
        for t in (*active_tasks, *tr_tasks):
            if t.user_id:
                needed_user_ids.add(t.user_id)
        for _n, t in tts_rows:
            if t.user_id:
                needed_user_ids.add(t.user_id)
        for _r, t in render_rows:
            if t.user_id:
                needed_user_ids.add(t.user_id)
    for n, _t in tts_rows:
        needed_market_ids.add(n.market_id)
    for r, _t in render_rows:
        needed_market_ids.add(r.market_id)

    profiles_map: dict[UUID, tuple[str | None, str | None]] = {}
    if needed_user_ids:
        profs = (
            await cloud_db.execute(
                select(Profile.id, Profile.full_name, Profile.email).where(
                    Profile.id.in_(needed_user_ids)
                )
            )
        ).all()
        profiles_map = {pid: (fname, email) for pid, fname, email in profs}

    markets_map: dict[UUID, str] = {}
    if needed_market_ids:
        mkts = (
            await cloud_db.execute(
                select(Market.id, Market.code).where(Market.id.in_(needed_market_ids))
            )
        ).all()
        markets_map = {mid: code for mid, code in mkts}

    chunk_counts_by_task: dict[UUID, tuple[int, int]] = {}
    if active_tasks:
        active_ids = [task.id for task in active_tasks]
        chunk_stmt = (
            select(
                DubTaskChunk.task_id,
                func.count(DubTaskChunk.id),
                func.sum(case((DubTaskChunk.status == "completed", 1), else_=0)),
            )
            .where(DubTaskChunk.task_id.in_(active_ids))
            .group_by(DubTaskChunk.task_id)
        )
        for task_id_val, total_cnt, completed_cnt in (await db.execute(chunk_stmt)).all():
            chunk_counts_by_task[task_id_val] = (
                int(completed_cnt or 0),
                int(total_cnt or 0),
            )

    active_jobs: list[dict[str, Any]] = []
    for task in active_tasks:
        actor_name, actor_email = profiles_map.get(task.user_id, (None, None))
        item = monitoring_service.extract_active_job_metrics(
            task,
            completed_chunks=chunk_counts_by_task.get(task.id, (0, 0))[0],
            total_chunks=chunk_counts_by_task.get(task.id, (0, 0))[1],
        )
        item["step"] = "srt"
        item["marketCode"] = None
        if is_admin:
            item["actorName"] = actor_name
            item["actorEmail"] = actor_email
        active_jobs.append(item)

    for task in tr_tasks:
        actor_name, actor_email = profiles_map.get(task.user_id, (None, None))
        tr_pct = int(task.translate_progress_pct or 0)
        entry: dict[str, Any] = {
            "id": f"{task.id}:translate",
            "title": task.file_name,
            "sourceType": task.source_type,
            "uploadStatus": "ready",
            "srtStatus": task.translate_status,
            "step": "translate",
            "marketCode": None,
            "phase": "translating",
            "speedBps": 0.0,
            "downloadedBytes": 0,
            "totalBytes": int(task.file_size or 0),
            "completedChunks": 0,
            "totalChunks": 0,
            "srtChunksPerMin": 0.0,
            "srtAvgSecPerChunk": 0.0,
            "srtStageLabel": (
                "Đang dịch phụ đề"
                if task.translate_status == "translating"
                else "Chờ dịch phụ đề"
            ),
            "srtProgress": tr_pct,
            "etaSeconds": None,
        }
        if is_admin:
            entry["actorName"] = actor_name
            entry["actorEmail"] = actor_email
        active_jobs.append(entry)

    for narr, task in tts_rows:
        actor_name, actor_email = profiles_map.get(task.user_id, (None, None))
        market_code = markets_map.get(narr.market_id)
        prog = (narr.draft or {}).get("progress") if isinstance(narr.draft, dict) else {}
        pct = int((prog or {}).get("percent") or 0)
        stage_label = (
            "Đang tạo giọng đọc TTS"
            if narr.state == "running"
            else "Chuẩn bị lời thoại TTS"
            if narr.state == "preparing"
            else "Chờ tạo giọng đọc TTS"
        )
        entry = {
            "id": f"{narr.task_id}:tts:{narr.market_id}",
            "title": task.file_name,
            "sourceType": task.source_type,
            "uploadStatus": "ready",
            "srtStatus": narr.state,
            "step": "tts",
            "marketCode": market_code,
            "phase": "tts",
            "speedBps": 0.0,
            "downloadedBytes": 0,
            "totalBytes": int(task.file_size or 0),
            "completedChunks": int((prog or {}).get("completed") or 0),
            "totalChunks": int((prog or {}).get("total") or 0),
            "srtChunksPerMin": 0.0,
            "srtAvgSecPerChunk": 0.0,
            "srtStageLabel": stage_label,
            "srtProgress": pct,
            "etaSeconds": None,
        }
        if is_admin:
            entry["actorName"] = actor_name
            entry["actorEmail"] = actor_email
        active_jobs.append(entry)

    for rjob, task in render_rows:
        actor_name, actor_email = profiles_map.get(task.user_id, (None, None))
        market_code = markets_map.get(rjob.market_id)
        stage_label = (
            "Đang tách giọng gốc"
            if rjob.state == "separating"
            else "Đang ghép video"
            if rjob.state == "mixing"
            else "Chờ render video"
        )
        entry = {
            "id": f"{rjob.task_id}:render:{rjob.market_id}",
            "title": task.file_name,
            "sourceType": task.source_type,
            "uploadStatus": "ready",
            "srtStatus": rjob.state,
            "step": "render",
            "marketCode": market_code,
            "phase": "rendering",
            "speedBps": 0.0,
            "downloadedBytes": 0,
            "totalBytes": int(task.file_size or 0),
            "completedChunks": 0,
            "totalChunks": 0,
            "srtChunksPerMin": 0.0,
            "srtAvgSecPerChunk": 0.0,
            "srtStageLabel": stage_label,
            "srtProgress": int(rjob.progress_pct or 0),
            "etaSeconds": None,
        }
        if is_admin:
            entry["actorName"] = actor_name
            entry["actorEmail"] = actor_email
        active_jobs.append(entry)

    downloading_count = sum(1 for j in active_jobs if j["phase"] == "downloading")
    uploading_count = sum(1 for j in active_jobs if j["phase"] == "uploading")
    extracting_count = sum(1 for j in active_jobs if j["phase"] == "extracting")
    queued_count = sum(1 for j in active_jobs if j["phase"] == "queued")
    translating_count = sum(1 for j in active_jobs if j["step"] == "translate")
    tts_count = sum(1 for j in active_jobs if j["step"] == "tts")
    rendering_count = sum(1 for j in active_jobs if j["step"] == "render")
    total_download_bps = sum(
        j["speedBps"] for j in active_jobs if j["phase"] == "downloading"
    )
    total_upload_bps = sum(
        j["speedBps"] for j in active_jobs if j["phase"] == "uploading"
    )
    srt_rates = [
        j["srtChunksPerMin"]
        for j in active_jobs
        if j["phase"] == "extracting" and j["srtChunksPerMin"] > 0
    ]
    avg_srt_cpm = round(sum(srt_rates) / len(srt_rates), 2) if srt_rates else 0.0

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "resources": resources,
        "summary": {
            "activeCount": len(active_jobs),
            "systemActiveCount": system_active_count,
            "workerProcesses": config_module.settings.WORKER_PROCESSES,
            "downloadingCount": downloading_count,
            "uploadingCount": uploading_count,
            "extractingCount": extracting_count,
            "queuedCount": queued_count,
            "translatingCount": translating_count,
            "ttsCount": tts_count,
            "renderingCount": rendering_count,
            "totalDownloadSpeedBps": round(total_download_bps, 1),
            "totalUploadSpeedBps": round(total_upload_bps, 1),
            "avgSrtChunksPerMin": avg_srt_cpm,
        },
        "activeJobs": active_jobs,
    }
