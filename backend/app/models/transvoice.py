from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base

_JSONType = JSON().with_variant(JSONB, "postgresql")
_DoubleType = Float().with_variant(Double, "postgresql")


class UserDriveCredential(Base):
    """Backend-only table storing AES-256-GCM encrypted Google OAuth refresh tokens."""

    __tablename__ = "user_drive_credentials"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'revoked', 'error')",
            name="ck_user_drive_credentials_status",
        ),
        {"schema": "public"},
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    google_email: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'active'"),
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class DubBatch(Base):
    """Batch submission metadata for Step 1 Batch SRT Studio."""

    __tablename__ = "dub_batches"
    __table_args__ = (
        CheckConstraint("total_files > 0", name="ck_dub_batches_total_files"),
        CheckConstraint(
            "output_mode IN ('batch_root', 'per_video')",
            name="ck_dub_batches_output_mode",
        ),
        CheckConstraint(
            "status IN ('uploading', 'queued', 'processing', 'completed', "
            "'partial_failed', 'failed', 'cancelled')",
            name="ck_dub_batches_status",
        ),
        Index("idx_dub_batches_user_created", "user_id", text("created_at DESC")),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    total_files: Mapped[int] = mapped_column(Integer, nullable=False)
    output_mode: Mapped[str] = mapped_column(Text, nullable=False)
    default_output_folder_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_output_folder_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_output_folder_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    created_at: Mapped[datetime] = mapped_column(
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


class DubTask(Base):
    """Persistent PostgreSQL queue row per video (Zero srt_content retention)."""

    __tablename__ = "dub_tasks"
    __table_args__ = (
        CheckConstraint(
            "asr_provider IN ('faster_whisper', 'groq', 'hardsub_ocr', 'hybrid_ocr')",
            name="ck_dub_tasks_asr_provider",
        ),
        CheckConstraint("file_size > 0", name="ck_dub_tasks_file_size"),
        CheckConstraint(
            "source_type IN ('gdrive', 'upload')",
            name="ck_dub_tasks_source_type",
        ),
        CheckConstraint(
            "status IN ('uploading', 'queued', 'downloading', 'extracting', "
            "'transcribing', 'uploading_output', 'completed', 'failed', 'cancelled')",
            name="ck_dub_tasks_status",
        ),
        CheckConstraint(
            "progress_pct BETWEEN 0 AND 100",
            name="ck_dub_tasks_progress_pct",
        ),
        CheckConstraint(
            "visibility_timeout_sec > 0",
            name="ck_dub_tasks_visibility_timeout_sec",
        ),
        CheckConstraint("attempts >= 0", name="ck_dub_tasks_attempts"),
        CheckConstraint("max_attempts > 0", name="ck_dub_tasks_max_attempts"),
        Index("idx_dub_tasks_user_created", "user_id", text("created_at DESC")),
        Index("idx_dub_tasks_batch_status", "batch_id", "status"),
        Index(
            "idx_dub_tasks_queue_poll",
            "next_run_at",
            "created_at",
            postgresql_where=text("status = 'queued'"),
        ),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    batch_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.dub_batches.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    duration: Mapped[float | None] = mapped_column(_DoubleType, nullable=True)
    asr_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    srt_source_engine: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Per-video render overrides ({"aspectPreset": "9:16", "aspectFit": "blur_bg"}); NULL = use
    # the global/batch render config.
    render_overrides: Mapped[dict[str, Any] | None] = mapped_column(_JSONType, nullable=True)
    # Per-video Hardsub OCR config: multi-band ROI (percent) + tuning switches; NULL = defaults.
    ocr_config: Mapped[dict[str, Any] | None] = mapped_column(_JSONType, nullable=True)
    # Episode-level SRT confidence summary ({"score", "cueCount", "lowCount", "engine"}).
    srt_quality: Mapped[dict[str, Any] | None] = mapped_column(_JSONType, nullable=True)
    # The film this video is an episode of (`models/film.py`); NULL = translate without its table.
    film_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_drive_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tus_upload_id: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    target_output_folder_id: Mapped[str] = mapped_column(Text, nullable=False)
    create_video_subfolder: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    resolved_output_folder_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_srt_drive_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_drive_web_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_steps: Mapped[list[str]] = mapped_column(
        _JSONType,
        nullable=False,
        default=lambda: ["srt"],
        server_default=text("'[\"srt\"]'::jsonb"),
    )
    target_market_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.markets.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_market_ids: Mapped[list[str]] = mapped_column(
        _JSONType,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    market_translations: Mapped[dict] = mapped_column(
        _JSONType,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    translate_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="idle",
        server_default=text("'idle'"),
    )
    translate_progress_pct: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    translated_srt_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    translate_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    progress_pct: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    locked_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    volume: Mapped[str | None] = mapped_column(Text, nullable=True)
    visibility_timeout_sec: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=90,
        server_default=text("90"),
    )
    attempts: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    max_attempts: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=3,
        server_default=text("3"),
    )
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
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


class DubTaskChunk(Base):
    """Transient Whisper chunk checkpoint deleted immediately upon task completion."""

    __tablename__ = "dub_task_chunks"
    __table_args__ = (
        CheckConstraint("chunk_index >= 0", name="ck_dub_task_chunks_chunk_index"),
        CheckConstraint("start_ms >= 0", name="ck_dub_task_chunks_start_ms"),
        CheckConstraint("end_ms >= start_ms", name="ck_dub_task_chunks_end_ms"),
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed')",
            name="ck_dub_task_chunks_status",
        ),
        UniqueConstraint("task_id", "chunk_index", name="uq_dub_task_chunks_task_index"),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.dub_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    transcript_json: Mapped[dict[str, Any] | None] = mapped_column(_JSONType, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )


class TransvoiceEventLog(Base):
    """Persistent TransVoice activity and processing log table."""

    __tablename__ = "transvoice_event_logs"
    __table_args__ = (
        CheckConstraint(
            "level IN ('info', 'warning', 'error', 'success')",
            name="ck_transvoice_event_logs_level",
        ),
        Index("idx_transvoice_event_logs_created_at", text("created_at DESC")),
        Index("idx_transvoice_event_logs_task_created", "task_id", text("created_at DESC")),
        Index("idx_transvoice_event_logs_actor_created", "actor_id", text("created_at DESC")),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    actor_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    level: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="info",
        server_default=text("'info'"),
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata",
        _JSONType,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
