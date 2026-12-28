"""Standalone SRT translation jobs. These tables exist only in SQLite on each machine.

They are not exported from `models/__init__.py`: Alembic reads the metadata from there and
must not create them in the cloud.
"""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Float, ForeignKey, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SrtJob(Base):
    __tablename__ = "srt_jobs"
    __table_args__ = {"schema": "public"}

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    file_name: Mapped[str] = mapped_column(Text)
    # Under data/_SRT/. Empty only for jobs of the first version, until the next start.
    folder_name: Mapped[str] = mapped_column(Text, default="")
    cue_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SrtJobMarket(Base):
    """One row per market, so markets that progress together never overwrite each other."""

    __tablename__ = "srt_job_markets"
    __table_args__ = {"schema": "public"}

    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("public.srt_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    market_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    market_code: Mapped[str] = mapped_column(Text)
    # queued, translating, stopping, completed, failed, idle (stopped)
    status: Mapped[str] = mapped_column(Text, default="queued")
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    # Every finished run of this market, added up.
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
