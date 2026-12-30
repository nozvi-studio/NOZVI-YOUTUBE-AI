"""Record on which machine an account signs in, signs out and works."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Literal

from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.profile import Profile
from backend.app.models.user_activity import UserActivity
from backend.app.modules.pipeline.transvoice_logs import record_event_log
from backend.app.shared.machine_identity import local_machine_id, machine_name

logger = logging.getLogger(__name__)

ActivityEvent = Literal["login", "logout", "active"]
_MESSAGES = {"login": "Đăng nhập trên máy {}", "logout": "Đăng xuất trên máy {}"}


async def record(db: AsyncSession, profile: Profile, event: ActivityEvent) -> None:
    """Best effort: nobody's work may stop because this could not be written."""
    try:
        machine_id, name = local_machine_id(create=True), machine_name()
        # The database's clock: a machine's own can be wrong.
        seen = {"machine_name": name, "signed_in": event != "logout", "last_seen_at": func.now()}
        stmt = insert(UserActivity).values(user_id=profile.id, machine_id=machine_id, **seen)
        # An "active" that arrives just after the sign-out must not undo it.
        unless_just_signed_out = or_(
            UserActivity.signed_in, UserActivity.last_seen_at < func.now() - timedelta(minutes=1)
        )
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "machine_id"],
                set_=seen,
                where=unless_just_signed_out if event == "active" else None,
            )
        )
        if event in _MESSAGES:
            await record_event_log(
                db,
                level="info",
                event_type=f"auth_{event}",
                message=_MESSAGES[event].format(name),
                actor_id=profile.id,
                metadata={"machineId": str(machine_id), "machineName": name},
            )
        await db.commit()
    except Exception as err:
        logger.warning("activity_not_recorded event=%s error=%s", event, type(err).__name__)
        await db.rollback()
