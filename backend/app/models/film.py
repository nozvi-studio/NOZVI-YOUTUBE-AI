"""Films and their character tables. These tables exist only in SQLite on each machine.

They are not exported from `models/__init__.py`: Alembic reads the metadata from there and
must not create them in the cloud.
"""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Film(Base):
    __tablename__ = "films"
    __table_args__ = {"schema": "public"}

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(Text)
    # The name without case and extra spaces: one film, however it is typed.
    name_key: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class FilmCharacters(Base):
    """One table per film and market: names and forms of address differ by language."""

    __tablename__ = "film_characters"
    __table_args__ = {"schema": "public"}

    film_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("public.films.id", ondelete="CASCADE"), primary_key=True
    )
    market_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    market_code: Mapped[str] = mapped_column(Text)
    # none (nothing read or saved yet), review (waits for the user), ready
    status: Mapped[str] = mapped_column(Text, default="none")
    characters: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # Source names the user took out, so that a later episode does not bring them back.
    removed: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Raised by every change of the rows; a writer with an older number must look again.
    version: Mapped[int] = mapped_column(Integer, default=0)
    # Video id -> digest of the subtitles already read for this table.
    scanned: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    # Who is reading an episode now. Seconds since the epoch, so every process can compare it.
    claim_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    claim_until: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
