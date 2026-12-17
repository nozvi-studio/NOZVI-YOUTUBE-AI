"""Create public.markets table for target market translation & TTS configurations.

Revision ID: 0004_markets
Revises: 0003_transvoice_event_logs
Create Date: 2026-11-30 15:10:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_markets"
down_revision = "0003_transvoice_event_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "markets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("target_language", sa.Text(), nullable=False),
        sa.Column("translation_style", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("glossary_notes", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("tts_provider", sa.Text(), nullable=False, server_default=sa.text("'edge_tts'")),
        sa.Column("tts_voice_id", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "tts_speaking_rate",
            sa.Double(),
            nullable=False,
            server_default=sa.text("1.0"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "tts_speaking_rate >= 0.5 AND tts_speaking_rate <= 2.0",
            name="ck_markets_tts_speaking_rate",
        ),
        sa.UniqueConstraint("user_id", "code", name="uq_markets_user_code"),
        schema="public",
    )
    op.create_index(
        "idx_markets_user_created",
        "markets",
        ["user_id", sa.text("created_at DESC")],
        schema="public",
    )
    op.execute("ALTER TABLE public.markets ENABLE ROW LEVEL SECURITY;")
    op.execute("REVOKE ALL ON public.markets FROM public, anon, authenticated;")


def downgrade() -> None:
    op.drop_index("idx_markets_user_created", table_name="markets", schema="public")
    op.drop_table("markets", schema="public")
