"""Lightweight cloud job execution tracking table stored on Supabase (`public.job_runs`)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base

_JSONType = JSON().with_variant(JSONB, "postgresql")


class JobRun(Base):
    """Per-video execution summary synced to Supabase for centralized job monitoring."""

    __tablename__ = "job_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled')",
            name="ck_job_runs_status",
        ),
        CheckConstraint(
            "progress_pct BETWEEN 0 AND 100",
            name="ck_job_runs_progress_pct",
        ),
        Index("idx_job_runs_started_at", text("started_at DESC")),
        Index("idx_job_runs_user_started", "user_id", text("started_at DESC")),
        Index("idx_job_runs_status_started", "status", text("started_at DESC")),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    machine_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    volume: Mapped[str | None] = mapped_column(Text, nullable=True)
    video_name: Mapped[str] = mapped_column(Text, nullable=False)
    folder_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_codes: Mapped[list[str]] = mapped_column(
        _JSONType,
        nullable=False,
        default=list,
    )
    pipeline_steps: Mapped[list[str]] = mapped_column(
        _JSONType,
        nullable=False,
        default=list,
    )
    current_stage: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="queued",
    )
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="running",
    )
    progress_pct: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    elapsed_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6),
        nullable=False,
        default=Decimal("0"),
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage_timings: Mapped[dict[str, Any] | None] = mapped_column(
        _JSONType,
        nullable=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
