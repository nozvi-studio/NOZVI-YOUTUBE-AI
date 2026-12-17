"""Add multi-market target_market_ids and market_translations JSONB columns to dub_tasks."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013_multi_market_tasks"
down_revision = "0012_gemini_tts_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dub_tasks",
        sa.Column(
            "target_market_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        schema="public",
    )
    op.add_column(
        "dub_tasks",
        sa.Column(
            "market_translations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema="public",
    )
    # Backfill existing single-market tasks into target_market_ids
    op.execute(
        """
        UPDATE public.dub_tasks
        SET target_market_ids = jsonb_build_array(target_market_id::text)
        WHERE target_market_id IS NOT NULL
          AND jsonb_array_length(target_market_ids) = 0
        """
    )


def downgrade() -> None:
    op.drop_column("dub_tasks", "market_translations", schema="public")
    op.drop_column("dub_tasks", "target_market_ids", schema="public")
