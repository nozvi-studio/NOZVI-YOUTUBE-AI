"""Hardsub OCR tuning per video: OCR region (multi-band ROI), frame snapshots, single-frame
OCR preview, re-run, and SRT confidence (`srt_score`)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import batch_state
from backend.app.modules.ocr import ocr_hardsub
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.speakers import speaker_review
from backend.app.modules.pipeline import transvoice_service
from backend.app.shared.srt_utils import _ts_to_ms, parse_srt_cues

router = APIRouter()

FRAME_RESPONSE_HEADERS = ("X-Video-Width", "X-Video-Height", "X-Video-Duration", "X-Frame-Time")


class OcrBand(BaseModel):
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    w: float = Field(gt=0, le=100)
    h: float = Field(gt=0, le=100)


class OcrConfigPayload(BaseModel):
    """Per-video OCR config. Every field is optional; omitted = default."""

    model_config = ConfigDict(populate_by_name=True)

    bands: list[OcrBand] = Field(default_factory=list, max_length=ocr_quality.MAX_BANDS)
    boxguard: bool | None = None
    edgetrim: bool | None = None
    zh_bigram: bool | None = Field(default=None, alias="zhBigram")
    recheck: bool | None = None
    fps: float | None = Field(default=None, ge=0.5, le=6.0)
    min_confidence: float | None = Field(default=None, alias="minConfidence", ge=0.3, le=0.95)
    diff_threshold: float | None = Field(default=None, alias="diffThreshold", ge=0.5, le=30.0)

    def to_raw(self) -> dict[str, Any]:
        raw: dict[str, Any] = {"bands": [b.model_dump() for b in self.bands]}
        for key, alias in (("boxguard", "boxguard"), ("edgetrim", "edgetrim"), ("zh_bigram", "zhBigram"),
                           ("recheck", "recheck"), ("fps", "fps"), ("min_confidence", "minConfidence"),
                           ("diff_threshold", "diffThreshold")):
            value = getattr(self, key)
            if value is not None:
                raw[alias] = value
        return raw


class OcrPreviewRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    time_sec: float = Field(default=0.0, alias="timeSec", ge=0)
    config: OcrConfigPayload | None = None


class OcrRerunRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    config: OcrConfigPayload | None = None
    mode: Literal["hardsub_ocr", "hybrid_ocr"] | None = None


def _defaults() -> dict[str, Any]:
    settings = config_module.settings
    band = ocr_quality.default_bands(
        settings.HARDSUB_OCR_ROI_BOTTOM_PCT, settings.HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT
    )[0]
    return {
        "bands": [band.to_dict()],
        "boxguard": True,
        "edgetrim": True,
        "zhBigram": True,
        "recheck": True,
        "fps": settings.HARDSUB_OCR_FPS,
        "minConfidence": settings.HARDSUB_OCR_MIN_CONFIDENCE,
        "diffThreshold": settings.HARDSUB_OCR_DIFF_THRESHOLD,
    }


def _config_response(task: DubTask) -> dict[str, Any]:
    cfg = ocr_quality.normalize_ocr_config(task.ocr_config)
    return {
        "taskId": str(task.id),
        "config": cfg,
        "isDefault": cfg == ocr_quality.DEFAULT_OCR_CONFIG,
        "defaults": _defaults(),
        "ocrAvailable": ocr_hardsub.is_ocr_available(),
        "jiebaAvailable": ocr_quality.jieba_available(),
    }


def _stored(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    cfg = ocr_quality.normalize_ocr_config(raw)
    return None if cfg == ocr_quality.DEFAULT_OCR_CONFIG else cfg


async def _owned_task(task_id: UUID, profile: Profile, db: AsyncSession) -> DubTask:
    stmt = select(DubTask).where(DubTask.id == task_id)
    if not local_db.is_sqlite_session(db) and profile.role != "admin":
        stmt = stmt.where(DubTask.user_id == profile.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ video này.")
    return task


def _video_path(task: DubTask) -> Path:
    path = speaker_review.video(task)
    data_dir = Path(config_module.settings.MEDIA_DATA_DIR).resolve()
    if not path.resolve().is_relative_to(data_dir) or not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy file video của tác vụ này.")
    return path


async def _save_config(db: AsyncSession, task: DubTask, raw: dict[str, Any] | None) -> None:
    task.ocr_config = _stored(raw)
    task.updated_at = datetime.now(timezone.utc)
    await batch_state.emit_task_update(db, task)
    await db.commit()


@router.get("/tasks/{task_id}/ocr-config")
async def get_ocr_config(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """OCR region and tuning of one video (normalized, with server defaults)."""
    return _config_response(await _owned_task(task_id, current_profile, db))


@router.put("/tasks/{task_id}/ocr-config")
async def put_ocr_config(
    task_id: UUID,
    payload: OcrConfigPayload,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """Replace the OCR config of one video (takes effect on the next SRT extraction)."""
    task = await _owned_task(task_id, current_profile, db)
    await _save_config(db, task, payload.to_raw())
    return _config_response(task)


@router.delete("/tasks/{task_id}/ocr-config")
async def delete_ocr_config(
    task_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    task = await _owned_task(task_id, current_profile, db)
    await _save_config(db, task, None)
    return _config_response(task)


@router.put("/batches/{batch_id}/ocr-config")
async def put_batch_ocr_config(
    batch_id: UUID,
    payload: OcrConfigPayload,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """Apply one OCR config to every video of a batch (same drama = same subtitle layout)."""
    is_sqlite = local_db.is_sqlite_session(db)
    batch_stmt = select(DubBatch).where(DubBatch.id == batch_id)
    if not is_sqlite and current_profile.role != "admin":
        batch_stmt = batch_stmt.where(DubBatch.user_id == current_profile.id)
    batch = (await db.execute(batch_stmt)).scalar_one_or_none()
    if batch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lô xử lý này.")
    tasks = list((await db.execute(select(DubTask).where(DubTask.batch_id == batch.id))).scalars().all())
    stored = _stored(payload.to_raw())
    now = datetime.now(timezone.utc)
    for task in tasks:
        task.ocr_config = stored
        task.updated_at = now
        await batch_state.emit_task_update(db, task)
    await db.commit()
    return {
        "batchId": str(batch.id),
        "updated": len(tasks),
        "config": ocr_quality.normalize_ocr_config(stored),
    }


@router.get("/tasks/{task_id}/frame")
async def get_task_frame(
    task_id: UUID,
    t: float = Query(default=0.0, ge=0, description="Time in seconds"),
    max_width: int = Query(default=960, alias="maxWidth", ge=160, le=3840),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
    fmt: Literal["png", "jpeg"] = Query(default="png", alias="format"),
) -> Response:
    """One PNG or JPEG frame of the source video, for drawing the OCR region on."""
    task = await _owned_task(task_id, current_profile, db)
    video_path = _video_path(task)
    width, height, duration = await ocr_hardsub._probe_video_meta(video_path)
    at = min(float(t), max(0.0, duration - 0.05)) if duration > 0 else float(t)
    if fmt == "jpeg":
        img_bytes = await asyncio.to_thread(
            ocr_hardsub.grab_frame_jpeg, video_path, at, max_width=max_width
        )
        media_type = "image/jpeg"
    else:
        img_bytes = await asyncio.to_thread(
            ocr_hardsub.grab_frame_png, video_path, at, max_width=max_width
        )
        media_type = "image/png"
    if img_bytes is None:
        raise HTTPException(status_code=422, detail="Không trích được khung hình tại thời điểm này.")
    return Response(
        content=img_bytes,
        media_type=media_type,
        headers={
            "X-Video-Width": str(width),
            "X-Video-Height": str(height),
            "X-Video-Duration": f"{duration:.3f}",
            "X-Frame-Time": f"{at:.3f}",
            "Cache-Control": "private, max-age=300",
        },
    )


@router.post("/tasks/{task_id}/ocr/preview")
async def preview_ocr(
    task_id: UUID,
    payload: OcrPreviewRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """OCR a single frame with the given (or saved) region, to check the box before re-running."""
    task = await _owned_task(task_id, current_profile, db)
    if not ocr_hardsub.is_ocr_available():
        raise HTTPException(status_code=409, detail="Máy chủ chưa cài công cụ đọc phụ đề trên hình.")
    video_path = _video_path(task)
    raw = payload.config.to_raw() if payload.config is not None else task.ocr_config
    tuning = ocr_quality.tuning_from_config(raw)
    settings = config_module.settings
    bands = tuning.bands or ocr_quality.default_bands(
        settings.HARDSUB_OCR_ROI_BOTTOM_PCT, settings.HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT
    )
    min_conf = tuning.min_confidence if tuning.min_confidence is not None else settings.HARDSUB_OCR_MIN_CONFIDENCE

    def _run() -> tuple[list[dict[str, Any]], int, int]:
        frame = ocr_hardsub.grab_frame_bgr(video_path, payload.time_sec)
        if frame is None:
            raise HTTPException(status_code=422, detail="Không trích được khung hình tại thời điểm này.")
        engine = ocr_hardsub._get_rapidocr_engine()
        results = ocr_hardsub.ocr_frame_bands(
            frame, bands, engine=engine, min_confidence=min_conf,
            boxguard=tuning.boxguard, edgetrim=tuning.edgetrim,
        )
        return results, int(frame.shape[1]), int(frame.shape[0])

    results, frame_w, frame_h = await asyncio.to_thread(_run)
    text = "\n".join(r["text"] for r in results if r["text"])
    lang = ocr_quality.zh_language_score(text) if tuning.zh_bigram and text else None
    return {
        "taskId": str(task.id),
        "timeSec": payload.time_sec,
        "frameWidth": frame_w,
        "frameHeight": frame_h,
        "text": text,
        "languageScore": lang,
        "bands": results,
    }


@router.post("/tasks/{task_id}/ocr/rerun", status_code=202)
async def rerun_ocr(
    task_id: UUID,
    payload: OcrRerunRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
):
    """Save the OCR config (optional), switch the extraction mode (optional) and re-extract the SRT."""
    task = await _owned_task(task_id, current_profile, db)
    if payload.config is not None:
        task.ocr_config = _stored(payload.config.to_raw())
    if payload.mode is not None:
        task.asr_provider = payload.mode
    elif config_module.parse_asr_provider(task.asr_provider or config_module.settings.ASR_PROVIDER) not in (
        "hardsub_ocr",
        "hybrid_ocr",
    ):
        task.asr_provider = "hardsub_ocr"
    return await transvoice_service.retry_task(task.user_id, task.id, db)


@router.get("/tasks/{task_id}/srt-score")
async def get_srt_score(
    task_id: UUID,
    only_low: bool = Query(default=False, alias="onlyLow"),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """Per-cue confidence of the current SRT (scores matched by timestamps)."""
    task = await _owned_task(task_id, current_profile, db)
    srt_path = speaker_review.source(task)
    if not srt_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy file phụ đề SRT trong thư mục data.")
    stored = await asyncio.to_thread(ocr_quality.read_scores, srt_path)
    text = await asyncio.to_thread(srt_path.read_text, encoding="utf-8")
    cues = [(c.index, _ts_to_ms(c.start), _ts_to_ms(c.end), c.text) for c in parse_srt_cues(text)]
    scored = ocr_quality.attach_scores_to_cues(stored, cues)
    summary = ocr_quality.summarize(scored)
    if only_low:
        scored = [c for c in scored if c["score"] is not None and c["score"] < ocr_quality.LOW_SCORE_THRESHOLD]
    return {
        "taskId": str(task.id),
        "available": stored is not None,
        "engine": (stored or {}).get("engine") or task.srt_source_engine,
        "summary": summary,
        "cues": scored,
    }
