"""Add Gemini TTS API key and model columns to market_global_config."""

from alembic import op
import sqlalchemy as sa

revision = "0012_gemini_tts_config"
down_revision = "0011_market_voice_samples"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_global_config",
        sa.Column(
            "gemini_api_key_encrypted",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "market_global_config",
        sa.Column(
            "gemini_tts_model",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'gemini-2.5-flash-preview-tts'"),
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("market_global_config", "gemini_tts_model", schema="public")
    op.drop_column("market_global_config", "gemini_api_key_encrypted", schema="public")
