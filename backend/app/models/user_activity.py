from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base


class UserActivity(Base):
    """Whether an account is signed in on a machine, and when it last used the app there."""

    __tablename__ = "user_activity"
    __table_args__ = {"schema": "public"}

    user_id: Mapped[UUID] = mapped_column(ForeignKey("public.profiles.id", ondelete="CASCADE"), primary_key=True)
    machine_id: Mapped[UUID] = mapped_column(primary_key=True)
    # The Windows name. Two machines can share one, so it never identifies a machine.
    machine_name: Mapped[str] = mapped_column(Text)
    signed_in: Mapped[bool] = mapped_column(Boolean)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
