"""Add market voice sample fields and OmniVoice global config columns."""

from alembic import op
import sqlalchemy as sa

revision = "0011_market_voice_samples"
down_revision = "0010_narrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_global_config",
        sa.Column(
            "omnivoice_api_url",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "market_global_config",
        sa.Column(
            "omnivoice_api_key",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_ref_audio_male",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_ref_text_male",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_ref_audio_female",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_ref_text_female",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("markets", "tts_ref_text_female", schema="public")
    op.drop_column("markets", "tts_ref_audio_female", schema="public")
    op.drop_column("markets", "tts_ref_text_male", schema="public")
    op.drop_column("markets", "tts_ref_audio_male", schema="public")
    op.drop_column("market_global_config", "omnivoice_api_key", schema="public")
    op.drop_column("market_global_config", "omnivoice_api_url", schema="public")
