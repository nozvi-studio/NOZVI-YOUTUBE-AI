"""Remove Microsoft Edge TTS default from market_global_config.

Sets market_global_config.tts_provider server_default to 'omnivoice' and
migrates any existing 'edge_tts' rows to 'omnivoice'.

Revision ID: 0028_remove_edge_tts_default
Revises: 0027_ocr_srt_score_climax
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa

revision = "0028_remove_edge_tts_default"
down_revision = "0027_ocr_srt_score_climax"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "market_global_config",
        "tts_provider",
        schema="public",
        server_default=sa.text("'omnivoice'"),
    )
    op.execute(
        sa.text(
            "UPDATE public.market_global_config "
            "SET tts_provider = 'omnivoice' "
            "WHERE tts_provider = 'edge_tts' OR tts_provider = ''"
        )
    )


def downgrade() -> None:
    op.alter_column(
        "market_global_config",
        "tts_provider",
        schema="public",
        server_default=sa.text("'edge_tts'"),
    )
