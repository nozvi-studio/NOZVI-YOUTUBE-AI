"""TransVoice SRT endpoints: download, translate, cancel translation, compare."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Response,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubTask
from backend.app.schemas.transvoice import (
    DubTaskResponse,
    TaskSrtCompareResponse,
    TranslateTaskRequest,
)
from backend.app.modules.pipeline import batch_state
from backend.app.modules.translation import srt_translator
from backend.app.modules.pipeline import transvoice_service
from backend.app.shared import market_access

router = APIRouter()

_STOPPABLE = ("queued", "translating", "waiting_names")


@router.get("/tasks/{task_id}/srt")
async def download_task_srt(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    labeled: bool = False,
) -> FileResponse:
    """Download the generated .srt file from local data/<video-name>/ with containment checks."""
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and current_profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == current_profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")
    if task.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="Phụ đề SRT chưa sẵn sàng vì tác vụ chưa hoàn tất.",
        )

    data_dir = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
    from backend.app.modules.speakers import speaker_review
    srt_path = speaker_review.source(task)
    if not srt_path.is_relative_to(data_dir):
        raise HTTPException(status_code=403, detail="Đường dẫn tệp không hợp lệ.")
    if not srt_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy file phụ đề SRT trong thư mục data.",
        )
    if labeled:
        from backend.app.modules.narration.narration import verify_media_owner
        try:
            await verify_media_owner(db, task)
            original = srt_path.read_text(encoding="utf-8")
            await speaker_review.analyze(task, original)
            content = speaker_review.labeled_srt(task, original)
        except ValueError as err:
            raise HTTPException(409, str(err)) from None
        return Response(content, media_type="application/x-subrip", headers={
            "Content-Disposition": 'attachment; filename="speakers.srt"'})
    return FileResponse(
        path=srt_path,
        filename=srt_path.name,
        media_type="application/x-subrip; charset=utf-8",
    )


@router.post("/tasks/{task_id}/translate", response_model=DubTaskResponse)
async def translate_task_srt(
    task_id: UUID,
    background_tasks: BackgroundTasks,
    payload: TranslateTaskRequest | None = Body(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubTaskResponse:
    """Start Step 2 SRT translation using Claude for a completed Step 1 task."""
    await local_db.begin_write(db)
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and current_profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == current_profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")
    if task.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="Video chưa có phụ đề SRT hoàn tất nên chưa thể dịch.",
        )
    requested_market_ids: list[UUID] = []
    if payload and payload.market_ids:
        requested_market_ids = list(payload.market_ids)
    elif payload and payload.market_id is not None:
        requested_market_ids = [payload.market_id]
    elif task.target_market_ids:
        requested_market_ids = [UUID(str(m)) for m in task.target_market_ids]
    elif task.target_market_id is not None:
        requested_market_ids = [task.target_market_id]

    if not requested_market_ids:
        raise HTTPException(
            status_code=422,
            detail="Vui lòng chọn ít nhất một thị trường mục tiêu trước khi dịch.",
        )
    if payload and (payload.market_ids or payload.market_id is not None):
        market_access.ensure_can_use(current_profile, requested_market_ids)
    else:
        # "Every market of the video" means the ones this account may use.
        requested_market_ids = market_access.usable(current_profile, requested_market_ids)
        if not requested_market_ids:
            raise HTTPException(403, market_access.MARKET_NOT_GRANTED_DETAIL)
    if not config_module.settings.ANTHROPIC_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Hệ thống chưa cấu hình khóa API cho model dịch Claude.",
        )

    markets_to_run = [
        mid for mid in requested_market_ids if not srt_translator.is_translation_active(task.id, mid)
    ]
    if not markets_to_run:
        raise HTTPException(
            status_code=409,
            detail="Các thị trường đã chọn đang trong quá trình dịch phụ đề.",
        )

    existing_mids = list(task.target_market_ids or [])
    for mid in requested_market_ids:
        if str(mid) not in existing_mids:
            existing_mids.append(str(mid))
    task.target_market_ids = existing_mids
    task.target_market_id = UUID(existing_mids[0]) if existing_mids else requested_market_ids[0]
    if "translate" not in (task.pipeline_steps or []):
        task.pipeline_steps = list(dict.fromkeys([*(task.pipeline_steps or ["srt"]), "translate"]))

    now = datetime.now(timezone.utc)
    mt = dict(task.market_translations or {})
    for mid in markets_to_run:
        mt[str(mid)] = {
            **(mt.get(str(mid)) or {}),
            "status": "queued",
            "progressPct": 0,
            "errorMessage": None,
            "updatedAt": now.isoformat(),
        }
    task.market_translations = mt
    task.translate_status = "queued"
    task.translate_progress_pct = 0
    task.translate_error_message = None
    task.updated_at = now
    await batch_state.emit_task_update(db, task)
    await db.commit()

    background_tasks.add_task(
        srt_translator.run_task_translations_for_markets,
        task.id,
        markets_to_run,
        actor_user_id=current_profile.id,
    )
    return transvoice_service.serialize_task(task)


@router.post("/tasks/{task_id}/translate/cancel", response_model=DubTaskResponse)
async def cancel_task_translation(
    task_id: UUID,
    payload: TranslateTaskRequest | None = Body(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> DubTaskResponse:
    """Idempotently cancel/pause queued or running Step 2 translation for a video task."""
    await local_db.begin_write(db)
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and current_profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == current_profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")

    requested_ids: set[str] = set()
    if payload and payload.market_ids:
        requested_ids = {str(mid) for mid in payload.market_ids}
    elif payload and payload.market_id is not None:
        requested_ids = {str(payload.market_id)}

    if requested_ids:
        for mid_str in requested_ids:
            srt_translator.request_pause_translation(task.id, UUID(mid_str))
    else:
        srt_translator.request_pause_translation(task.id)

    now = datetime.now(timezone.utc)
    mt = dict(task.market_translations or {})
    changed = False
    for mkey, entry in list(mt.items()):
        if requested_ids and mkey not in requested_ids:
            continue
        if isinstance(entry, dict) and entry.get("status") in _STOPPABLE:
            mt[mkey] = {
                **entry,
                "status": "idle",
                "errorMessage": None,
                "updatedAt": now.isoformat(),
            }
            changed = True

    if changed or (not requested_ids and task.translate_status in _STOPPABLE):
        task.market_translations = mt
        target_ids = list(task.target_market_ids or [])
        if not target_ids and task.target_market_id is not None:
            target_ids = [str(task.target_market_id)]
        agg_status, agg_pct, agg_path, agg_err = (
            srt_translator._derive_aggregate_translation_state(target_ids, mt)
        )
        task.translate_status = agg_status
        task.translate_progress_pct = agg_pct
        if agg_path is not None:
            task.translated_srt_path = agg_path
        task.translate_error_message = agg_err
        task.updated_at = now
        await batch_state.emit_task_update(db, task)
        await db.commit()

    return transvoice_service.serialize_task(task)


@router.get("/tasks/{task_id}/srt-compare", response_model=TaskSrtCompareResponse)
async def get_task_srt_compare(
    task_id: UUID,
    marketCode: str | None = Query(default=None),
    allMarkets: bool = Query(default=False),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    cloud_db: AsyncSession = Depends(get_db),
) -> TaskSrtCompareResponse:
    """Return side-by-side original and translated SRT cues for a video task."""
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and current_profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == current_profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")
    return await srt_translator.build_task_srt_compare(
        task,
        cloud_db,
        market_code=marketCode,
        include_all_markets=allMarkets,
    )


@router.get("/tasks/{task_id}/srt/translated")
async def download_task_translated_srt(
    task_id: UUID,
    marketCode: str | None = Query(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> FileResponse:
    """Download the Step 2 translated .srt file from local data/<video-name>/."""
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and current_profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == current_profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")

    data_dir = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
    translated_path = srt_translator.resolve_translated_srt_for_market(
        data_dir,
        task,
        market_code=marketCode,
    )
    if translated_path is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy file phụ đề sau dịch trong thư mục dữ liệu.",
        )
    return FileResponse(
        path=translated_path,
        filename=translated_path.name,
        media_type="application/x-subrip; charset=utf-8",
    )
