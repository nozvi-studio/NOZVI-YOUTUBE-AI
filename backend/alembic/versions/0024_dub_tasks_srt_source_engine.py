"""Add public.dub_tasks.srt_source_engine (engine that actually produced the Step 1 SRT).

Revision ID: 0024_dub_tasks_srt_source_engine
Revises: 0023_drop_api_usage_logs_task_fk
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa

revision = "0024_dub_tasks_srt_source_engine"
down_revision = "0023_drop_api_usage_logs_task_fk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dub_tasks",
        sa.Column("srt_source_engine", sa.Text(), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("dub_tasks", "srt_source_engine", schema="public")
