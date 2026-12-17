"""Add subtitle_config JSONB column to public.render_jobs."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0018_render_subtitle_config"
down_revision = "0017_api_usage_cache_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "render_jobs",
        sa.Column(
            "subtitle_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("render_jobs", "subtitle_config", schema="public")
