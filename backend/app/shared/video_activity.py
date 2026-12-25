"""Which videos on this machine have work queued or running."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubTask

ACTIVE_TASK_STATUSES: frozenset[str] = frozenset(
    {"uploading", "queued", "downloading", "extracting", "transcribing", "uploading_output"}
)
ACTIVE_NARRATION_STATES: frozenset[str] = frozenset({"preparing", "queued", "running"})
ACTIVE_TRANSLATION_STATES: frozenset[str] = frozenset({"queued", "translating"})
ACTIVE_RENDER_STATES: frozenset[str] = frozenset({"queued", "separating", "mixing"})


async def busy_task_ids(
    db: AsyncSession, task_id: UUID | None = None, *, later_steps_only: bool = False
) -> set[UUID]:
    """Ids of videos with any step queued or running (only `task_id` when given).

    `later_steps_only` ignores the upload and subtitle step.
    """
    tasks = select(DubTask.id, DubTask.status, DubTask.translate_status, DubTask.market_translations)
    narrations = select(Narration.task_id).where(Narration.state.in_(ACTIVE_NARRATION_STATES))
    renders = select(RenderJob.task_id).where(RenderJob.state.in_(ACTIVE_RENDER_STATES))
    if task_id is not None:
        tasks = tasks.where(DubTask.id == task_id)
        narrations = narrations.where(Narration.task_id == task_id)
        renders = renders.where(RenderJob.task_id == task_id)

    busy = {
        row.id
        for row in (await db.execute(tasks)).all()
        if (row.status in ACTIVE_TASK_STATUSES and not later_steps_only)
        or row.translate_status in ACTIVE_TRANSLATION_STATES
        or any(
            isinstance(entry, dict) and entry.get("status") in ACTIVE_TRANSLATION_STATES
            for entry in (row.market_translations or {}).values()
        )
    }
    busy.update((await db.execute(narrations)).scalars().all())
    busy.update((await db.execute(renders)).scalars().all())
    return busy
