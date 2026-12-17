"""Add pipeline_steps and target_market_id columns to public.dub_tasks.

Revision ID: 0005_dub_task_pipeline_steps
Revises: 0004_markets
Create Date: 2026-11-30 15:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_dub_task_pipeline_steps"
down_revision = "0004_markets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dub_tasks",
        sa.Column(
            "pipeline_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[\"srt\"]'::jsonb"),
        ),
        schema="public",
    )
    op.add_column(
        "dub_tasks",
        sa.Column(
            "target_market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.markets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="public",
    )
    op.create_index(
        "idx_dub_tasks_target_market_id",
        "dub_tasks",
        ["target_market_id"],
        schema="public",
    )


def downgrade() -> None:
    op.drop_index(
        "idx_dub_tasks_target_market_id",
        table_name="dub_tasks",
        schema="public",
    )
    op.drop_column("dub_tasks", "target_market_id", schema="public")
    op.drop_column("dub_tasks", "pipeline_steps", schema="public")
