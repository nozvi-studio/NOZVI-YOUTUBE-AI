"""Speaker analysis of a video: characters, Male/Female detection with confidence
(ECAPA-TDNN gender model / F0), KNN voice borrowing, climax lines, and re-analysis."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import local_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.modules.speakers import climax_voice
from backend.app.modules.narration import narration
from backend.app.modules.speakers import speaker_identity
from backend.app.modules.speakers import speaker_review

router = APIRouter(prefix="/tts/speakers")
ACTIVE_STATES = ("queued", "preparing", "running")


async def _owned_task(task_id: UUID, profile, db: AsyncSession) -> DubTask:
    task = await db.get(DubTask, task_id)
    if task is None or (
        not local_db.is_sqlite_session(db)
        and task.user_id != profile.id
        and getattr(profile, "role", None) != "admin"
    ):
        raise HTTPException(status_code=404, detail="Không tìm thấy video.")
    return task


def summarize_analysis(task: DubTask, analysis: dict[str, Any] | None) -> dict[str, Any]:
    rows = (analysis or {}).get("rows") or []
    threshold = climax_voice.DEFAULT_CLIMAX_CONFIG["threshold"]
    return {
        "taskId": str(task.id),
        "analyzed": bool(analysis),
        "stale": bool(analysis) and analysis.get("identityVersion") != speaker_identity.IDENTITY_VERSION,
        "reanalysisPending": speaker_review.reanalysis_requested(task),
        "genderEngine": (analysis or {}).get("genderEngine"),
        "notice": (analysis or {}).get("notice"),
        "characters": (analysis or {}).get("characters") or [],
        "lineCount": len(rows),
        "unresolvedCount": sum(1 for r in rows if not r.get("speaker")),
        "knnResolvedCount": sum(1 for r in rows if r.get("roleSource") == speaker_identity.METHOD_KNN),
        "climaxCandidateCount": sum(1 for r in rows if float(r.get("climaxScore") or 0) >= threshold),
    }


@router.get("/{task_id}")
async def get_speaker_analysis(
    task_id: UUID,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    task = await _owned_task(task_id, profile, db)
    analysis = await asyncio.to_thread(speaker_review.load_analysis, task)
    out = summarize_analysis(task, analysis)
    out["engines"] = await asyncio.to_thread(speaker_identity.engine_status)
    return out


@router.post("/{task_id}/reanalyze", status_code=202)
async def reanalyze_speakers(
    task_id: UUID,
    profile=Depends(get_current_profile),
    db: AsyncSession = Depends(get_local_db),
) -> dict[str, Any]:
    """Re-run diarization + gender + KNN for the video and rebuild every market's review.

    Every narration of the video that is not running goes back to `preparing`; the review
    lines are rebuilt from the new analysis (unsaved line edits are lost, as with `prepare`).
    """
    task = await _owned_task(task_id, profile, db)
    if task.status != "completed":
        raise HTTPException(status_code=409, detail="Hãy chờ tách phụ đề hoàn tất.")
    rows = list(
        (
            await db.execute(
                select(Narration).where(Narration.task_id == task.id).with_for_update(
                    skip_locked=False
                )
                if not local_db.is_sqlite_session(db)
                else select(Narration).where(Narration.task_id == task.id)
            )
        ).scalars().all()
    )
    if any(row.state in ACTIVE_STATES for row in rows):
        raise HTTPException(status_code=409, detail="Video đang được xử lý giọng đọc. Hãy chờ xong rồi phân tích lại.")
    await asyncio.to_thread(speaker_review.request_reanalysis, task)
    for row in rows:
        row.version += 1
        row.state, row.message = "preparing", None
        await narration._safe_emit_narration_update(
            db,
            user_id=getattr(task, "user_id", None),
            task_id=task.id,
            market_id=row.market_id,
            state=row.state,
            version=row.version,
            message=row.message,
            progress=None,
        )
    await db.commit()
    return {"taskId": str(task.id), "queued": True, "markets": [str(r.market_id) for r in rows]}
