from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base


class WorkerMachine(Base):
    __tablename__ = "worker_machines"
    __table_args__ = {"schema": "public"}

    machine_id: Mapped[UUID] = mapped_column(primary_key=True)
    # The account that paired the machine last; one account can use several machines.
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("public.profiles.id", ondelete="SET NULL"))
    name: Mapped[str | None] = mapped_column(String(255))
    pairing_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    pairing_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[UUID | None]
    process_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(24), server_default="idle")
    render_encoder: Mapped[str | None] = mapped_column(String(32))
    result: Mapped[dict | None] = mapped_column(JSONB)
