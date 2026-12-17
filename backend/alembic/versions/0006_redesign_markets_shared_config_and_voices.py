"""Redesign markets with shared TTS provider, shared dubbing prompt, male/female voices, and daily API usage logs.

Revision ID: 0006_markets_shared_config
Revises: 0005_dub_task_pipeline_steps
Create Date: 2026-12-01 04:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

try:
    from backend.app.modules.translation.translation_prompt import (
        DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
    )
except ImportError:
    from app.services.translation_prompt import (
        DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
    )

revision = "0006_markets_shared_config"
down_revision = "0005_dub_task_pipeline_steps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Singleton global config table for shared TTS provider & translation prompt
    op.create_table(
        "market_global_config",
        sa.Column(
            "id",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "tts_provider",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'edge_tts'"),
        ),
        sa.Column(
            "translation_prompt_template",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("id = 1", name="ck_market_global_config_singleton"),
        sa.PrimaryKeyConstraint("id", name="pk_market_global_config"),
        schema="public",
    )

    config_table = sa.table(
        "market_global_config",
        sa.column("id", sa.Integer()),
        sa.column("tts_provider", sa.Text()),
        sa.column("translation_prompt_template", sa.Text()),
        schema="public",
    )
    op.bulk_insert(
        config_table,
        [
            {
                "id": 1,
                "tts_provider": "edge_tts",
                "translation_prompt_template": DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
            }
        ],
    )

    op.execute("ALTER TABLE public.market_global_config ENABLE ROW LEVEL SECURITY;")
    op.execute(
        "REVOKE ALL ON public.market_global_config FROM public, anon, authenticated;"
    )

    # 2. Daily API usage logs table for tracking translation/TTS API costs
    op.create_table(
        "api_usage_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.markets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.dub_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("service_type", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column(
            "input_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "output_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "characters_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cost_usd",
            sa.Double(),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_api_usage_logs"),
        schema="public",
    )
    op.create_index(
        "idx_api_usage_logs_created_at",
        "api_usage_logs",
        [sa.text("created_at DESC")],
        schema="public",
    )
    op.create_index(
        "idx_api_usage_logs_user_created",
        "api_usage_logs",
        ["user_id", sa.text("created_at DESC")],
        schema="public",
    )
    op.execute("ALTER TABLE public.api_usage_logs ENABLE ROW LEVEL SECURITY;")
    op.execute("REVOKE ALL ON public.api_usage_logs FROM public, anon, authenticated;")

    # 3. Redesign public.markets: chars_per_second, lang_notes, male/female voices
    op.add_column(
        "markets",
        sa.Column(
            "chars_per_second",
            sa.Double(),
            nullable=False,
            server_default=sa.text("15.0"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "lang_notes",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_voice_male",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_voice_female",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )

    op.execute(
        """
        UPDATE public.markets
        SET lang_notes = TRIM(BOTH E'\n' FROM CONCAT_WS(
            E'\n',
            NULLIF(TRIM(translation_style), ''),
            NULLIF(TRIM(glossary_notes), '')
        ))
        WHERE lang_notes = '';
        """
    )
    op.execute(
        """
        UPDATE public.markets
        SET tts_voice_female = tts_voice_id
        WHERE tts_voice_female = '' AND tts_voice_id <> '';
        """
    )

    op.create_check_constraint(
        "ck_markets_chars_per_second",
        "markets",
        "chars_per_second > 0 AND chars_per_second <= 50",
        schema="public",
    )

    op.drop_column("markets", "tts_provider", schema="public")
    op.drop_column("markets", "tts_voice_id", schema="public")
    op.drop_column("markets", "translation_style", schema="public")
    op.drop_column("markets", "glossary_notes", schema="public")


def downgrade() -> None:
    op.add_column(
        "markets",
        sa.Column(
            "translation_style",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "glossary_notes",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_provider",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'edge_tts'"),
        ),
        schema="public",
    )
    op.add_column(
        "markets",
        sa.Column(
            "tts_voice_id",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )
    op.execute(
        """
        UPDATE public.markets
        SET glossary_notes = lang_notes,
            tts_voice_id = COALESCE(NULLIF(tts_voice_female, ''), tts_voice_male);
        """
    )
    op.drop_constraint(
        "ck_markets_chars_per_second",
        "markets",
        type_="check",
        schema="public",
    )
    op.drop_column("markets", "tts_voice_female", schema="public")
    op.drop_column("markets", "tts_voice_male", schema="public")
    op.drop_column("markets", "lang_notes", schema="public")
    op.drop_column("markets", "chars_per_second", schema="public")

    op.drop_index(
        "idx_api_usage_logs_user_created",
        table_name="api_usage_logs",
        schema="public",
    )
    op.drop_index(
        "idx_api_usage_logs_created_at",
        table_name="api_usage_logs",
        schema="public",
    )
    op.drop_table("api_usage_logs", schema="public")
    op.drop_table("market_global_config", schema="public")
