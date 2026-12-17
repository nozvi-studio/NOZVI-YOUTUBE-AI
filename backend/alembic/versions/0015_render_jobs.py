"""Add public.render_jobs table for Step 4 video rendering and vocal separation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0015_render_jobs"
down_revision = "0014_hardware_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "render_jobs",
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.dub_tasks.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.markets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "state",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column(
            "progress_pct",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("stage", sa.Text(), nullable=True),
        sa.Column("output_path", sa.Text(), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'separating', 'mixing', 'ready', 'failed')",
            name="ck_render_jobs_state",
        ),
        schema="public",
    )
    op.create_index(
        "ix_render_jobs_state_updated",
        "render_jobs",
        ["state", "updated_at"],
        schema="public",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_render_jobs_state_updated",
        table_name="render_jobs",
        schema="public",
    )
    op.drop_table("render_jobs", schema="public")
