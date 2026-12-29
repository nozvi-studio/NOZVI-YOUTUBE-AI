from uuid import UUID
from typing import Literal
from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market, MarketGlobalConfig
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.narration import narration
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_engines
from backend.app.modules.speakers import voice_roles
from backend.app.shared import market_access
from backend.app.shared.market_machine_settings import with_machine_settings

router = APIRouter(prefix="/tts")
ACTIVE_STATES = ("queued", "preparing", "running")


@router.get("/states")
async def list_states(
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    from pathlib import Path
    from types import SimpleNamespace

    local_folders = local_data_scanner.scan_local_data_folders(Path(settings.MEDIA_DATA_DIR))
    local_volume = speaker_review.volume_id()
    is_sqlite = local_db.is_sqlite_session(db)

    if is_sqlite:
        stmt = select(Narration, DubTask).join(DubTask, DubTask.id == Narration.task_id)
        rows = (await db.execute(stmt)).all()
        states = {}
        for narr, task in rows:
            if not local_data_scanner.is_task_visible_on_local_machine(
                task,
                local_folders=local_folders,
                local_volume=local_volume,
            ):
                continue
            draft = narr.draft if isinstance(narr.draft, dict) else {}
            entry = {
                "state": narr.state,
                "version": narr.version,
                "message": narr.message,
            }
            progress = draft.get("progress")
            if isinstance(progress, dict):
                entry["progress"] = progress
            provider = draft.get("provider")
            if isinstance(provider, str) and provider.strip():
                entry["provider"] = provider.strip()
            states[f"{narr.task_id}:{narr.market_id}"] = entry
        return {"states": states}

    stmt = (
        select(
            Narration.task_id,
            Narration.market_id,
            Narration.state,
            Narration.version,
            Narration.message,
            Narration.draft["progress"].label("progress"),
            Narration.draft["provider"].as_string().label("provider"),
            DubTask.file_name.label("file_name"),
            DubTask.resolved_output_folder_id.label("resolved_output_folder_id"),
            DubTask.target_output_folder_id.label("target_output_folder_id"),
            DubTask.status.label("task_status"),
            DubTask.volume.label("task_volume"),
        )
        .join(DubTask, DubTask.id == Narration.task_id)
        .where(DubTask.user_id == profile.id)
    )
    rows = (await db.execute(stmt)).all()
    states = {}
    for row in rows:
        file_name = getattr(row, "file_name", None)
        if file_name is not None:
            task_stub = SimpleNamespace(
                file_name=file_name,
                resolved_output_folder_id=getattr(row, "resolved_output_folder_id", None),
                target_output_folder_id=getattr(row, "target_output_folder_id", None),
                status=getattr(row, "task_status", None),
                volume=getattr(row, "task_volume", None),
            )
            if not local_data_scanner.is_task_visible_on_local_machine(
                task_stub,
                local_folders=local_folders,
                local_volume=local_volume,
            ):
                continue
        entry = {
            "state": row.state,
            "version": row.version,
            "message": row.message,
        }
        progress = getattr(row, "progress", None)
        if isinstance(progress, dict):
            entry["progress"] = progress
        provider = getattr(row, "provider", None)
        if isinstance(provider, str) and provider.strip():
            entry["provider"] = provider.strip()
        states[f"{row.task_id}:{row.market_id}"] = entry
    return {"states": states}


async def context(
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
    return db, task, with_machine_settings(market)


async def editable_context(ctx=Depends(context), profile=Depends(get_current_profile)):
    """`context` for requests that start or change work on the market."""
    _db, _task, market = ctx
    market_access.ensure_can_use(profile, [market.id])
    return ctx


def view(row, task=None):
    if not row:
        return {"state": "new", "version": 0, "draft": {}, "message": None}
    draft = row.draft
    state = row.state
    if draft and draft.get("lines"):
        draft = {
            **draft,
            "lines": [
                {**line, "warnings": voice_roles.sanitize_warnings(line.get("speaker", 0), line.get("warnings", []))}
                for line in draft["lines"]
                if not narration.is_empty_gap_line(line)
            ],
        }
    if task and draft and state not in ACTIVE_STATES:
        voices = speaker_review.video_voices(task, draft)
        if state == "ready" and voices != draft.get("voices", {}):
            state = "review"
        draft = {**draft, "voices": voices}
    return {"state": state, "version": row.version, "draft": draft, "message": row.message}


@router.get("/{task_id}/{market_id}")
async def get(ctx=Depends(context)):
    db, task, market = ctx
    row = await db.get(Narration, (task.id, market.id))
    if row and row.draft.get("lines") and not row.draft.get("mode") and row.state not in ACTIVE_STATES:
        row = await db.get(
            Narration,
            (task.id, market.id),
            with_for_update=not local_db.is_sqlite_session(db),
            populate_existing=True,
        )
        if row and row.state not in ACTIVE_STATES:
            try:
                await narration.upgrade_review(db, task, row)
            except narration.ReviewError as err:
                raise HTTPException(409, str(err)) from None
            await db.commit()
    result = view(row, task)
    draft = result.get("draft") or {}
    if draft.get("lines") and result.get("state") not in ACTIVE_STATES:
        lines, qc_summary = narration.attach_qc_to_lines(
            draft["lines"], narration.load_qc_report(task, market)
        )
        if qc_summary is not None:
            result["draft"] = {**draft, "lines": lines, "qcSummary": qc_summary}
    return result


class VoiceChoice(BaseModel):
    version: int
    speaker: int = Field(gt=0, le=9999)
    voice: Literal["male", "female"] | None


@router.put("/{task_id}/{market_id}/voice")
async def choose_voice(choice: VoiceChoice, ctx=Depends(editable_context)):
    db, task, market = ctx
    row = await db.get(Narration, (task.id, market.id), with_for_update=not local_db.is_sqlite_session(db))
    if not row or not row.draft or row.version != choice.version or row.state in ACTIVE_STATES:
        raise HTTPException(409, "Bản đọc đã thay đổi. Hãy tải lại.")
    if row.draft.get("mode"):
        raise HTTPException(409, "Hãy chọn giọng nam hoặc nữ ngay tại câu thoại.")
    speaker_review.write_voice(task, row.draft, choice.speaker, choice.voice)
    voices = speaker_review.video_voices(task, row.draft)
    if choice.voice:
        voices[str(choice.speaker)] = choice.voice
    else:
        voices.pop(str(choice.speaker), None)
    if row.state == "ready" and voices != row.draft.get("voices"):
        row.state = "review"
    row.draft = {**row.draft, "voices": voices}
    row.version += 1
    await db.commit()
    return view(row, task)


@router.post("/{task_id}/{market_id}/prepare")
async def prepare(version: int = Query(ge=0), ctx=Depends(editable_context)):
    db, task, market = ctx
    if task.status != "completed":
        raise HTTPException(409, "Hãy chờ tách phụ đề hoàn tất.")
    if version == 0:
        stmt = local_db.build_insert_ignore_stmt(
            db,
            Narration,
            values=dict(
                task_id=task.id,
                market_id=market.id,
                version=1,
                state="preparing",
                draft={},
                volume=speaker_review.volume_id(create=True),
            ),
        )
        await db.execute(stmt)
    row = await db.get(
        Narration,
        (task.id, market.id),
        with_for_update=not local_db.is_sqlite_session(db),
    )
    if not row or (version and (row.version != version or row.state in ACTIVE_STATES)):
        raise HTTPException(409, "Trạng thái đã thay đổi. Hãy tải lại.")
    if version:
        row.version += 1
        row.state, row.message = "preparing", None
    await narration._safe_emit_narration_update(
        db,
        user_id=getattr(task, "user_id", None),
        task_id=task.id,
        market_id=market.id,
        state=row.state,
        version=row.version,
        message=row.message,
        progress=(row.draft or {}).get("progress") if isinstance(row.draft, dict) else None,
    )
    await db.commit()
    return view(row)


async def _attach_provider_config(db: AsyncSession, task, market, draft: dict) -> None:
    await narration.attach_provider_config(db, task, market, draft)


@router.put("/{task_id}/{market_id}")
async def save(payload: narration.Edits, ctx=Depends(editable_context)):
    db, task, market = ctx
    row = await db.get(Narration, (task.id, market.id), with_for_update=not local_db.is_sqlite_session(db))
    if not row or row.version != payload.version or row.state in ACTIVE_STATES or not row.draft:
        raise HTTPException(409, "Bản đọc đã thay đổi. Hãy tải lại.")
    try:
        shared = speaker_review.video_voices(task, {**row.draft, "lines": [l.model_dump() for l in payload.lines],
            "voices": {str(k):v for k,v in payload.voices.items()}})
        if shared != {str(k):v for k,v in payload.voices.items()}:
            raise narration.ReviewError("Lựa chọn giọng của video đã thay đổi. Hãy tải lại.")
        previous_provider = row.draft.get("provider") if isinstance(row.draft, dict) else None
        draft = narration.edit(row.draft, payload)
        if payload.generate:
            await _attach_provider_config(db, task, market, draft)
            if previous_provider and draft.get("provider") != previous_provider:
                draft.pop("progress", None)
    except narration.ReviewError as err:
        raise HTTPException(422, str(err)) from None
    row.version += 1
    row.draft, row.message = draft, None
    row.state = "queued" if payload.generate else "review"
    await narration._safe_emit_narration_update(
        db,
        user_id=getattr(task, "user_id", None),
        task_id=task.id,
        market_id=market.id,
        state=row.state,
        version=row.version,
        message=None,
        progress=draft.get("progress") if isinstance(draft, dict) else None,
        provider=draft.get("provider") if isinstance(draft, dict) else None,
    )
    await db.commit()
    return view(row)


@router.post("/{task_id}/{market_id}/generate")
async def generate_from_saved(
    force: bool = Query(False),
    ctx=Depends(editable_context),
):
    """Queue TTS synthesis directly from the already-reviewed saved draft.

    When ``force=True``, allows superseding an existing queued/running job (e.g.
    after switching TTS provider when the previous provider hit quota limits)
    using cooperative version fencing.
    """
    db, task, market = ctx
    row = await db.get(Narration, (task.id, market.id), with_for_update=not local_db.is_sqlite_session(db))
    if not row or not row.draft or not row.draft.get("lines"):
        raise HTTPException(422, "Hãy mở 'Duyệt SRT & giọng' để phân tích và duyệt giọng trước khi tạo giọng đọc.")
    if row.state == "preparing":
        raise HTTPException(409, "Bản đọc đang được phân tích lời thoại.")
    if row.state in ACTIVE_STATES and not force:
        raise HTTPException(409, "Bản đọc đang được xử lý.")
    draft = dict(row.draft)
    previous_provider = draft.get("provider")
    voices = draft.get("voices") or {"1": "male", "2": "female"}
    try:
        cleaned_lines = []
        for line in draft["lines"]:
            speaker = line.get("speaker", 0)
            raw_warnings = voice_roles.sanitize_warnings(speaker, line.get("warnings", []))
            # Allow resuming/regenerating without blocking on prior LineTooLong warnings
            non_duration_warnings = [w for w in raw_warnings if w != "Lời đọc vượt thời lượng của câu"]
            text = (line.get("text") or "").strip()
            confirmed = bool(line.get("confirmed"))
            if (
                speaker not in (1, 2)
                or str(speaker) not in voices
                or (non_duration_warnings and not confirmed)
                or (not text and not confirmed)
            ):
                raise narration.ReviewError(
                    "Vẫn còn câu thoại chưa duyệt hoặc chưa xác nhận. Hãy mở 'Duyệt SRT & giọng' để hoàn tất trước."
                )
            if (row.state == "failed" or force) and len(non_duration_warnings) != len(raw_warnings):
                cleaned_lines.append({**line, "warnings": non_duration_warnings, "confirmed": True})
            else:
                cleaned_lines.append(line)
        draft["lines"] = cleaned_lines
        await _attach_provider_config(db, task, market, draft)
        provider_changed = bool(
            previous_provider and draft.get("provider") != previous_provider
        )
        if provider_changed or row.state == "ready":
            draft.pop("progress", None)
    except narration.ReviewError as err:
        raise HTTPException(422, str(err)) from None
    row.version += 1
    row.draft = draft
    row.message = None
    row.locked_by = None
    row.locked_at = None
    row.state = "queued"
    await narration._safe_emit_narration_update(
        db,
        user_id=getattr(task, "user_id", None),
        task_id=task.id,
        market_id=market.id,
        state=row.state,
        version=row.version,
        message=None,
        progress=draft.get("progress") if isinstance(draft, dict) else None,
        provider=draft.get("provider") if isinstance(draft, dict) else None,
    )
    await db.commit()
    return view(row)


@router.post("/{task_id}/cancel")
async def cancel_task_narration(
    task_id: UUID,
    market_id: UUID | None = Query(default=None),
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    """Idempotently cancel queued/preparing/running TTS narration via cooperative version fencing."""
    task = await db.get(DubTask, task_id)
    is_sqlite = local_db.is_sqlite_session(db)
    if not task or (not is_sqlite and task.user_id != profile.id and profile.role != "admin"):
        raise HTTPException(404, "Không tìm thấy video.")

    stmt = select(Narration).where(Narration.task_id == task.id)
    if market_id is not None:
        stmt = stmt.where(Narration.market_id == market_id)
    rows = list((await db.execute(local_db.with_for_update_safe(stmt, db))).scalars().all())

    cancelled = 0
    for row in rows:
        if row.state not in ACTIVE_STATES:
            continue
        has_lines = bool(isinstance(row.draft, dict) and row.draft.get("lines"))
        row.version += 1
        row.locked_by = None
        row.locked_at = None
        row.message = None
        if has_lines:
            row.state = "review"
            next_state = "review"
            progress = row.draft.get("progress") if isinstance(row.draft, dict) else None
            provider = row.draft.get("provider") if isinstance(row.draft, dict) else None
        else:
            next_state = "new"
            progress = None
            provider = None
            await db.delete(row)
        await narration._safe_emit_narration_update(
            db,
            user_id=getattr(task, "user_id", None),
            task_id=task.id,
            market_id=row.market_id,
            state=next_state,
            version=row.version,
            message=None,
            progress=progress,
            provider=provider,
        )
        cancelled += 1

    if cancelled > 0:
        await db.commit()
    return {"cancelled": cancelled, "taskId": str(task.id)}


@router.get("/{task_id}/{market_id}/sample")
async def sample(start: int = Query(ge=0), end: int = Query(gt=0), ctx=Depends(context)):
    _, task, _ = ctx
    video = speaker_review.video(task)
    if task.status != "completed" or end <= start or not video.is_file():
        raise HTTPException(404, "Không tìm thấy đoạn âm thanh gốc.")
    try:
        await narration.verify_media_owner(ctx[0], task)
        data = await speaker_review.command(resolve_ffmpeg_bin(), "-nostdin", "-v", "error", "-ss", str(start/1000),
            "-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
            "-i", video, "-t", str(min(end-start, 30000)/1000), "-vn", "-ac", "1", "-f", "mp3", "pipe:1", capture=True)
    except narration.ReviewError as err:
        raise HTTPException(409, str(err)) from None
    except (OSError, RuntimeError, TimeoutError):
        raise HTTPException(422, "Không thể đọc đoạn âm thanh gốc.") from None
    return Response(data, media_type="audio/mpeg")


@router.get("/{task_id}/{market_id}/audio")
async def audio(ctx=Depends(context)):
    db, task, market = ctx
    row = await db.get(Narration, (task.id, market.id))
    path = narration.output_path(task, market)
    if not path.is_file():
        exported = narration.export_path(task, market)
        if exported is not None and exported.is_file():
            path = exported
    if not row or row.state != "ready" or not path.is_file():
        raise HTTPException(404, "Bản đọc chưa sẵn sàng.")
    if view(row, task)["state"] != "ready":
        raise HTTPException(409, "Giọng của video đã thay đổi. Hãy tạo lại bản đọc.")
    expected_fp = (row.draft or {}).get("fingerprint") if isinstance(row.draft, dict) else None
    if expected_fp:
        try:
            if narration.fingerprint(*narration.inputs(task, market)) != expected_fp:
                raise narration.ReviewError("Phụ đề đã thay đổi. Hãy phân tích lại trước khi tải bản đọc.")
        except narration.ReviewError as err:
            raise HTTPException(409, str(err)) from None
    return FileResponse(path, media_type="audio/mpeg", filename=f"{market.code}.mp3")
