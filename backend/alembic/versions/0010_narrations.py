"""Persist per-video, per-market narration reviews and worker requests."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_narrations"
down_revision = "0009_worker_machines"
branch_labels = depends_on = None


def upgrade():
    op.create_table("narrations",
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("public.dub_tasks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("market_id", sa.Uuid(), sa.ForeignKey("public.markets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("volume", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("draft", JSONB(), nullable=False),
        sa.Column("message", sa.Text()), schema="public")
    op.execute("ALTER TABLE public.narrations ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.narrations FROM anon, authenticated")
    op.create_index("ix_narrations_pending", "narrations", ["state"], schema="public",
                    postgresql_where=sa.text("state IN ('preparing','queued')"))


def downgrade():
    op.drop_table("narrations", schema="public")
