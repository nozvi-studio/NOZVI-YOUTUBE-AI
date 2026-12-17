"""Create public.transvoice_event_logs table with RLS and indexes.

Revision ID: 0003_transvoice_event_logs
Revises: 0002_phase3_transvoice
Create Date: 2026-11-29 20:45:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_transvoice_event_logs"
down_revision = "0002_phase3_transvoice"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transvoice_event_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.dub_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "level",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'info'"),
        ),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "level IN ('info', 'warning', 'error', 'success')",
            name="ck_transvoice_event_logs_level",
        ),
        schema="public",
    )
    op.create_index(
        "idx_transvoice_event_logs_created_at",
        "transvoice_event_logs",
        [sa.text("created_at DESC")],
        schema="public",
    )
    op.create_index(
        "idx_transvoice_event_logs_task_created",
        "transvoice_event_logs",
        ["task_id", sa.text("created_at DESC")],
        schema="public",
    )
    op.create_index(
        "idx_transvoice_event_logs_actor_created",
        "transvoice_event_logs",
        ["actor_id", sa.text("created_at DESC")],
        schema="public",
    )

    op.execute("ALTER TABLE public.transvoice_event_logs ENABLE ROW LEVEL SECURITY;")
    op.execute(
        "REVOKE ALL ON public.transvoice_event_logs FROM public, anon, authenticated;"
    )


def downgrade() -> None:
    op.drop_index(
        "idx_transvoice_event_logs_actor_created",
        table_name="transvoice_event_logs",
        schema="public",
    )
    op.drop_index(
        "idx_transvoice_event_logs_task_created",
        table_name="transvoice_event_logs",
        schema="public",
    )
    op.drop_index(
        "idx_transvoice_event_logs_created_at",
        table_name="transvoice_event_logs",
        schema="public",
    )
    op.drop_table("transvoice_event_logs", schema="public")
