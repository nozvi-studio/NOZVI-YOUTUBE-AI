"""Add public.dub_tasks.render_overrides (per-video aspect preset / fit overrides).

Revision ID: 0026_dub_tasks_render_overrides
Revises: 0025_translation_glossary
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0026_dub_tasks_render_overrides"
down_revision = "0025_translation_glossary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dub_tasks",
        sa.Column("render_overrides", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("dub_tasks", "render_overrides", schema="public")
