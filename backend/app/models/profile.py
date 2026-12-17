from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, Text, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Profile(Base):
    """Application user profile stored in public.profiles."""

    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'member')", name="ck_profiles_role"),
        CheckConstraint(
            "asr_provider IN ('faster_whisper', 'groq', 'hardsub_ocr', 'hybrid_ocr')",
            name="ck_profiles_asr_provider",
        ),
        CheckConstraint("hardware_mode IN ('max', 'balanced', 'light')", name="ck_profiles_hardware_mode"),
        {"schema": "public"},
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    asr_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    hardware_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'balanced'")
    )
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    full_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'member'")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
