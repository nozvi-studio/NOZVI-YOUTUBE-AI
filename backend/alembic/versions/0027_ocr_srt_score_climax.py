"""Phase 3: per-video OCR config, SRT confidence summary, market climax voice config.

Adds nullable JSONB columns:
- public.dub_tasks.ocr_config   (multi-band OCR ROI + tuning switches)
- public.dub_tasks.srt_quality  (episode-level srt_score summary)
- public.markets.tts_climax_config (climax_voice settings + climax reference samples)

Revision ID: 0027_ocr_srt_score_climax
Revises: 0026_dub_tasks_render_overrides
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0027_ocr_srt_score_climax"
down_revision = "0026_dub_tasks_render_overrides"
branch_labels = None
depends_on = None


def _jsonb() -> postgresql.JSONB:
    return postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column("dub_tasks", sa.Column("ocr_config", _jsonb(), nullable=True), schema="public")
    op.add_column("dub_tasks", sa.Column("srt_quality", _jsonb(), nullable=True), schema="public")
    op.add_column("markets", sa.Column("tts_climax_config", _jsonb(), nullable=True), schema="public")


def downgrade() -> None:
    op.drop_column("markets", "tts_climax_config", schema="public")
    op.drop_column("dub_tasks", "srt_quality", schema="public")
    op.drop_column("dub_tasks", "ocr_config", schema="public")
