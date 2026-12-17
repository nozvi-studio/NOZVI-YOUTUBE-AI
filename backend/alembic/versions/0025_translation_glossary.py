"""Multi-provider translation config and structured translation glossary.

- public.market_global_config.translation_provider_chain (JSONB ordered provider list, '[]' = env default)
- public.market_global_config.openai_api_key_encrypted (AES-GCM, same scheme as the Gemini key)
- public.translation_glossary_terms (global per owner when market_id IS NULL, else per market)

Revision ID: 0025_translation_glossary
Revises: 0024_dub_tasks_srt_source_engine
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0025_translation_glossary"
down_revision = "0024_dub_tasks_srt_source_engine"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_global_config",
        sa.Column(
            "translation_provider_chain",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        schema="public",
    )
    op.add_column(
        "market_global_config",
        sa.Column(
            "openai_api_key_encrypted",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        schema="public",
    )

    op.create_table(
        "translation_glossary_terms",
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
        sa.Column(
            "market_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.markets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("source_term", sa.Text(), nullable=False),
        sa.Column("target_term", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "case_sensitive",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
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
            "char_length(source_term) BETWEEN 1 AND 200",
            name="ck_glossary_source_term_len",
        ),
        sa.CheckConstraint(
            "char_length(target_term) BETWEEN 1 AND 400",
            name="ck_glossary_target_term_len",
        ),
        schema="public",
    )
    op.create_index(
        "idx_glossary_user_market",
        "translation_glossary_terms",
        ["user_id", "market_id"],
        schema="public",
    )
    # One entry per (owner, scope, case-folded source term); NULL market = global scope.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_glossary_owner_scope_term
        ON public.translation_glossary_terms (
            user_id,
            COALESCE(market_id, '00000000-0000-0000-0000-000000000000'::uuid),
            lower(source_term)
        )
        """
    )
    op.execute("ALTER TABLE public.translation_glossary_terms ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.translation_glossary_terms FROM anon, authenticated")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.uq_glossary_owner_scope_term")
    op.drop_index(
        "idx_glossary_user_market",
        table_name="translation_glossary_terms",
        schema="public",
    )
    op.drop_table("translation_glossary_terms", schema="public")
    op.drop_column("market_global_config", "openai_api_key_encrypted", schema="public")
    op.drop_column("market_global_config", "translation_provider_chain", schema="public")
