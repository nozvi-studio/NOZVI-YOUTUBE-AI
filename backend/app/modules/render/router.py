import asyncio
import base64
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import time
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask
from backend.app.schemas.render import (
    RenderJobSummary,
    RenderJobsMapResponse,
    RenderPreviewRequest,
    RenderSubtitleConfig,
    StartRenderRequest,
    TaskRenderOverrides,
    TaskRenderOverridesResponse,
)
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.pipeline import batch_state
from backend.app.shared import hardware_policy, market_access
from backend.app.modules.render import render_fonts
from backend.app.modules.render import video_inpaint
from backend.app.modules.render import video_renderer
from backend.app.modules.render import vocal_separator

router = APIRouter(prefix="/render")
# Response headers of the quick preview endpoint (exposed to browsers via CORS in main.py).
PREVIEW_RESPONSE_HEADERS: tuple[str, ...] = (
    "X-Render-Mask-Mode",
    "X-Render-Mask-Status",
    "X-Render-Dialogue-Source",
    "X-Render-Aspect",
)
ACTIVE_STATES = ("queued", "separating", "mixing")
_STREAM_TOKEN_TTL_SECONDS = 300
_PROCESS_STREAM_SECRET = secrets.token_hex(32)


def _stream_signing_key() -> bytes:
    seed = (
        getattr(config_module.settings, "DRIVE_TOKEN_ENCRYPTION_KEY", "")
        or getattr(config_module.settings, "SUPABASE_SERVICE_ROLE_KEY", "")
        or _PROCESS_STREAM_SECRET
    )
    return hashlib.sha256(f"nozvi-render-stream:{seed}".encode("utf-8")).digest()


def _create_stream_token(task_id: UUID, market_id: UUID, *, ttl_seconds: int = _STREAM_TOKEN_TTL_SECONDS) -> str:
    payload = {
        "tid": str(task_id),
        "mid": str(market_id),
        "exp": int(time.time()) + max(30, int(ttl_seconds)),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_stream_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def _verify_stream_token(token: str, task_id: UUID, market_id: UUID) -> bool:
    if not token or "." not in token:
        return False
    parts = token.split(".", 1)
    if len(parts) != 2:
        return False
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        _stream_signing_key(), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    expected_b64 = base64.urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
    if not hmac.compare_digest(sig_b64, expected_b64):
        return False
    try:
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if payload.get("tid") != str(task_id) or payload.get("mid") != str(market_id):
            return False
        return int(payload.get("exp", 0)) >= int(time.time())
    except Exception:
        return False


async def _load_context(
    task_id: UUID,
    market_id: UUID,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
):
    task = await db.get(DubTask, task_id)
    market = await cloud_db.get(Market, market_id)
    is_sqlite = local_db.is_sqlite_session(db)
    if (
        not task
        or (not is_sqlite and task.user_id != profile.id)
        or not market
    ):
        raise HTTPException(404, "Không tìm thấy video hoặc thị trường.")
    return db, task, market


async def _load_editable_context(ctx=Depends(_load_context), profile=Depends(get_current_profile)):
    """`_load_context` for requests that start or change work on the market."""
    _db, _task, market = ctx
    market_access.ensure_can_use(profile, [market.id])
    return ctx


def _to_summary(job: RenderJob, task: DubTask) -> RenderJobSummary:
    has_inst = vocal_separator.has_cached_instrumental(
        task.file_name,
        task.resolved_output_folder_id,
    )
    parsed_sub_cfg = (
        RenderSubtitleConfig.model_validate(
            video_renderer.normalize_subtitle_config(job.subtitle_config)
        )
        if job.subtitle_config is not None
        else None
    )
    overrides = video_renderer.normalize_task_render_overrides(getattr(task, "render_overrides", None))
    effective_cfg = RenderSubtitleConfig.model_validate(
        video_renderer.resolve_render_config(
            job.subtitle_config, overrides, getattr(task, "ocr_config", None)
        )
    )
    return RenderJobSummary(
        task_id=job.task_id,
        market_id=job.market_id,
        state=job.state,  # type: ignore[arg-type]
        progress_pct=int(job.progress_pct or 0),
        stage=job.stage,
        output_path=job.output_path,
        file_size=job.file_size,
        message=job.message,
        has_instrumental=has_inst,
        subtitle_config=parsed_sub_cfg,
        task_overrides=TaskRenderOverrides.model_validate(overrides) if overrides else None,
        effective_subtitle_config=effective_cfg,
        updated_at=job.updated_at,
    )


async def _load_task(
    task_id: UUID,
    profile,
    db: AsyncSession,
) -> DubTask:
    task = await db.get(DubTask, task_id)
    is_sqlite = local_db.is_sqlite_session(db)
    if not task or (not is_sqlite and task.user_id != profile.id and profile.role != "admin"):
        raise HTTPException(404, "Không tìm thấy video.")
    return task


def _overrides_response(task: DubTask) -> TaskRenderOverridesResponse:
    stored = video_renderer.normalize_task_render_overrides(getattr(task, "render_overrides", None))
    return TaskRenderOverridesResponse(
        task_id=task.id,
        overrides=TaskRenderOverrides.model_validate(stored),
        has_overrides=bool(stored),
    )


@router.get("/jobs", response_model=RenderJobsMapResponse)
async def list_render_jobs(
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    market_db: AsyncSession = Depends(get_db),
):
    from backend.app.core.config import settings
    from backend.app.modules.pipeline import local_data_scanner
    from backend.app.modules.speakers import speaker_review

    local_folders = local_data_scanner.scan_local_data_folders(Path(settings.MEDIA_DATA_DIR))
    local_volume = speaker_review.volume_id()

    valid_market_ids: set[UUID] | None = None
    if local_db.is_sqlite_session(db):
        try:
            market_ids = list(
                (
                    await market_db.execute(
                        select(Market.id)
                    )
                )
                .scalars()
                .all()
            )
            if market_ids:
                valid_market_ids = set(market_ids)
        except Exception:
            valid_market_ids = None

    stmt = select(RenderJob, DubTask).join(DubTask, DubTask.id == RenderJob.task_id)
    if not local_db.is_sqlite_session(db):
        stmt = stmt.where(DubTask.user_id == profile.id)
    rows = (await db.execute(stmt)).all()
    jobs: dict[str, RenderJobSummary] = {}
    for job, task in rows:
        if valid_market_ids is not None and job.market_id not in valid_market_ids:
            continue
        if not local_data_scanner.is_task_visible_on_local_machine(
            task,
            local_folders=local_folders,
            local_volume=local_volume,
        ):
            continue
        jobs[f"{job.task_id}:{job.market_id}"] = _to_summary(job, task)
    return RenderJobsMapResponse(jobs=jobs)


@router.post("/tasks/{task_id}/markets/{market_id}", response_model=RenderJobSummary)
async def start_render_job(
    force: bool = Query(False),
    payload: StartRenderRequest | None = Body(default=None),
    ctx=Depends(_load_editable_context),
):
    db, task, market = ctx
    narr = await db.get(Narration, (task.id, market.id))
    if narr is None or narr.state != "ready":
        raise HTTPException(
            422,
            "Cần hoàn tất tạo giọng đọc (Bước 3) cho thị trường này trước khi render video.",
        )
    existing = await db.get(RenderJob, (task.id, market.id))
    if existing is not None and existing.state in ACTIVE_STATES and not force:
        raise HTTPException(409, "Video cho thị trường này đang được render.")

    sub_cfg_dict = (
        payload.subtitle_config.model_dump(by_alias=True)
        if payload and payload.subtitle_config is not None
        else None
    )
    job = await video_renderer.enqueue_render_job(
        db,
        task=task,
        market=market,
        force=True,
        subtitle_config=sub_cfg_dict,
    )
    await db.commit()
    return _to_summary(job, task)


@router.post("/tasks/{task_id}/batch", response_model=RenderJobsMapResponse)
async def start_render_batch_for_task(
    task_id: UUID,
    payload: StartRenderRequest | None = Body(default=None),
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
):
    task = await db.get(DubTask, task_id)
    is_sqlite = local_db.is_sqlite_session(db)
    if not task or (not is_sqlite and task.user_id != profile.id):
        raise HTTPException(404, "Không tìm thấy video.")

    narr_rows = list(
        (
            await db.execute(
                select(Narration).where(
                    Narration.task_id == task.id,
                    Narration.state == "ready",
                )
            )
        )
        .scalars()
        .all()
    )
    market_ids = [n.market_id for n in narr_rows]
    markets_map: dict[UUID, Market] = {}
    if market_ids:
        markets = list(
            (await cloud_db.execute(select(Market).where(Market.id.in_(market_ids))))
            .scalars()
            .all()
        )
        markets_map = {m.id: m for m in markets}
    ready_rows = [(n, markets_map[n.market_id]) for n in narr_rows if n.market_id in markets_map]
    if not ready_rows:
        raise HTTPException(
            422,
            "Chưa có thị trường nào hoàn tất giọng đọc (Bước 3) để render.",
        )
    allowed_ids = market_access.usable(profile, [market.id for _narr, market in ready_rows])
    if not allowed_ids:
        raise HTTPException(403, market_access.MARKET_NOT_GRANTED_DETAIL)
    ready_rows = [(narr, market) for narr, market in ready_rows if market.id in allowed_ids]

    sub_cfg_dict = (
        payload.subtitle_config.model_dump(by_alias=True)
        if payload and payload.subtitle_config is not None
        else None
    )
    jobs: dict[str, RenderJobSummary] = {}
    for _narr, market in ready_rows:
        job = await video_renderer.enqueue_render_job(
            db,
            task=task,
            market=market,
            force=False,
            subtitle_config=sub_cfg_dict,
        )
        jobs[f"{job.task_id}:{job.market_id}"] = _to_summary(job, task)
    await db.commit()
    return RenderJobsMapResponse(jobs=jobs)


@router.get("/tasks/{task_id}/overrides", response_model=TaskRenderOverridesResponse)
async def get_task_render_overrides(
    task_id: UUID,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    """Per-video render overrides (aspect preset / fit) saved on the video task."""
    return _overrides_response(await _load_task(task_id, profile, db))


@router.put("/tasks/{task_id}/overrides", response_model=TaskRenderOverridesResponse)
async def put_task_render_overrides(
    task_id: UUID,
    payload: TaskRenderOverrides,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    """Replace the video's overrides; send all fields null (or `{}`) to go back to the global config.

    Applies to every market of the video, to the next full render and to quick previews.
    """
    task = await _load_task(task_id, profile, db)
    task.render_overrides = payload.to_storage()
    await db.commit()
    await db.refresh(task)
    return _overrides_response(task)


@router.delete("/tasks/{task_id}/overrides", response_model=TaskRenderOverridesResponse)
async def delete_task_render_overrides(
    task_id: UUID,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    task = await _load_task(task_id, profile, db)
    task.render_overrides = None
    await db.commit()
    await db.refresh(task)
    return _overrides_response(task)


@router.get("/capabilities")
async def get_render_capabilities(
    _profile=Depends(get_current_profile),
):
    """Report bundled fonts, 3-stem / deep clean sidecar and hardsub inpainting readiness."""
    sep3_configured = audio_separator_3stem.is_sep3_configured()
    inpaint_configured = video_inpaint.is_inpaint_configured()

    async def _noop() -> None:
        return None

    sep3_health, inpaint_health = await asyncio.gather(
        audio_separator_3stem.probe_sep3_health() if sep3_configured else _noop(),
        video_inpaint.probe_inpaint_health() if inpaint_configured else _noop(),
    )
    gpu_caps = hardware_policy.probe_gpu_capabilities()
    inpaint_engines = (inpaint_health or {}).get("engines") or {}
    return {
        "bundledFonts": render_fonts.list_bundled_fonts(),
        "fontCoverage": render_fonts.describe_font_coverage(),
        "sep3Configured": sep3_configured,
        "sep3Available": bool(sep3_health and sep3_health.get("ok")),
        "sep3Cuda": bool(sep3_health and sep3_health.get("cuda")),
        "sep3AiReady": bool(sep3_health and sep3_health.get("aiReady")),
        "sep3DeepClean": bool(sep3_health and sep3_health.get("supportsDeepClean")),
        "sep3DialogueStem": bool(sep3_health and sep3_health.get("supportsDialogueStem")),
        "supportsGpuInpaint": bool(gpu_caps.supports_gpu_inpaint),
        "inpaintConfigured": inpaint_configured,
        "inpaintAvailable": bool(inpaint_health and inpaint_health.get("ok")),
        "inpaintGpuReady": bool(inpaint_health and inpaint_health.get("gpuReady")),
        "inpaintCuda": bool(inpaint_health and inpaint_health.get("cuda")),
        "inpaintFreeVramGb": float((inpaint_health or {}).get("freeVramGb") or 0.0),
        "inpaintMinVramGb": float((inpaint_health or {}).get("minVramGb") or 0.0),
        "inpaintEngines": sorted(name for name, ok in inpaint_engines.items() if ok),
    }


@router.post("/tasks/{task_id}/markets/{market_id}/preview")
async def preview_render_segment(
    payload: RenderPreviewRequest | None = Body(default=None),
    ctx=Depends(_load_context),
):
    """Render a fast 10s MP4 clip or single PNG frame to verify subtitle/audio settings."""
    db, task, market = ctx
    narr = await db.get(Narration, (task.id, market.id))
    req = payload or RenderPreviewRequest()
    sub_cfg_dict = (
        req.subtitle_config.model_dump(by_alias=True)
        if req.subtitle_config is not None
        else None
    )
    overrides = (
        req.task_overrides.to_storage()
        if req.task_overrides is not None
        else getattr(task, "render_overrides", None)
    )
    effective_cfg = video_renderer.resolve_render_config(
        sub_cfg_dict, overrides, getattr(task, "ocr_config", None)
    )
    info: dict[str, object] = {}
    try:
        content, media_type = await video_renderer.render_quick_preview(
            task,
            market,
            narr,
            start_sec=req.start_sec,
            duration_sec=req.duration_sec,
            output_format=req.format,
            subtitle_config=effective_cfg,
            info=info,
        )
    except video_renderer.RenderError as exc:
        raise HTTPException(422, str(exc))
    headers = {
        "X-Render-Mask-Mode": str(info.get("maskMode", "")),
        "X-Render-Mask-Status": str(info.get("maskStatus", "")),
        "X-Render-Dialogue-Source": str(info.get("dialogueSource", "")),
        "X-Render-Aspect": f"{info.get('aspectPreset', '')};{info.get('aspectFit', '')}",
    }
    return Response(content=content, media_type=media_type, headers=headers)


@router.post("/tasks/{task_id}/markets/{market_id}/stream-token")
async def create_render_stream_token(ctx=Depends(_load_context)):
    """Issue a short-lived signed token for direct HTML5 <video> HTTP Range streaming."""
    db, task, market = ctx
    job = await db.get(RenderJob, (task.id, market.id))
    if job is None or job.state != "ready":
        raise HTTPException(404, "Video thành phẩm chưa sẵn sàng.")
    path = Path(job.output_path) if job.output_path else video_renderer.resolve_render_output_path(task, market)
    if not path.is_file():
        raise HTTPException(404, "Không tìm thấy tệp video thành phẩm trên ổ đĩa.")
    if not job.output_path:
        job.output_path = str(path)
        await db.commit()
    token = _create_stream_token(task.id, market.id)
    return {
        "streamToken": token,
        "expiresInSeconds": _STREAM_TOKEN_TTL_SECONDS,
    }


@router.get("/tasks/{task_id}/markets/{market_id}/stream")
async def stream_rendered_video(
    task_id: UUID,
    market_id: UUID,
    token: str = Query(..., min_length=16),
    download: bool = Query(False),
    db: AsyncSession = Depends(get_local_db),
):
    """Stream a rendered MP4 with HTTP Range (206) support using a short-lived signed token.

    Reads only from local DB (no cloud round-trip per Range chunk) so playback and seeking stay instant.
    """
    if not _verify_stream_token(token, task_id, market_id):
        raise HTTPException(401, "Liên kết phát video đã hết hạn hoặc không hợp lệ.")
    job = await db.get(RenderJob, (task_id, market_id))
    if job is None or job.state != "ready" or not job.output_path:
        raise HTTPException(404, "Video thành phẩm chưa sẵn sàng.")
    path = Path(job.output_path)
    if not path.is_file():
        raise HTTPException(404, "Không tìm thấy tệp video thành phẩm trên ổ đĩa.")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=path.name if download else None,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": f"private, max-age={_STREAM_TOKEN_TTL_SECONDS}",
        },
    )


@router.get("/tasks/{task_id}/markets/{market_id}/download")
async def download_rendered_video(ctx=Depends(_load_context)):
    db, task, market = ctx
    job = await db.get(RenderJob, (task.id, market.id))
    if job is None or job.state != "ready":
        raise HTTPException(404, "Video thành phẩm chưa sẵn sàng.")
    path = Path(job.output_path) if job.output_path else video_renderer.resolve_render_output_path(task, market)
    if not path.is_file():
        raise HTTPException(404, "Không tìm thấy tệp video thành phẩm trên ổ đĩa.")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=path.name,
    )


@router.delete("/tasks/{task_id}/markets/{market_id}", status_code=204)
async def reset_render_job(ctx=Depends(_load_editable_context)):
    db, task, market = ctx
    job = await db.get(RenderJob, (task.id, market.id))
    if job is None:
        return None
    await db.delete(job)
    await batch_state.emit_render_update(
        db,
        user_id=task.user_id,
        task_id=task.id,
        market_id=market.id,
        state="deleted",
        progress_pct=0,
        stage="",
    )
    await db.commit()
    return None


@router.post("/tasks/{task_id}/cancel")
async def cancel_render_jobs(
    task_id: UUID,
    market_id: UUID | None = Query(default=None),
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    """Idempotently cancel active (queued/separating/mixing) render jobs for a video task."""
    task = await db.get(DubTask, task_id)
    is_sqlite = local_db.is_sqlite_session(db)
    if not task or (not is_sqlite and task.user_id != profile.id and profile.role != "admin"):
        raise HTTPException(404, "Không tìm thấy video.")

    stmt = select(RenderJob).where(
        RenderJob.task_id == task.id,
        RenderJob.state.in_(ACTIVE_STATES),
    )
    if market_id is not None:
        stmt = stmt.where(RenderJob.market_id == market_id)
    jobs = list((await db.execute(local_db.with_for_update_safe(stmt, db))).scalars().all())

    cancelled = 0
    for job in jobs:
        mid = job.market_id
        await db.delete(job)
        await batch_state.emit_render_update(
            db,
            user_id=task.user_id,
            task_id=task.id,
            market_id=mid,
            state="deleted",
            progress_pct=0,
            stage="",
        )
        cancelled += 1

    if cancelled > 0:
        await db.commit()
    return {"cancelled": cancelled, "taskId": str(task.id)}
