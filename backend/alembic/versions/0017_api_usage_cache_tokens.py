"""Add cache_write_tokens and cache_read_tokens columns to public.api_usage_logs."""

from alembic import op
import sqlalchemy as sa

revision = "0017_api_usage_cache_tokens"
down_revision = "0016_worker_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "api_usage_logs",
        sa.Column(
            "cache_write_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        schema="public",
    )
    op.add_column(
        "api_usage_logs",
        sa.Column(
            "cache_read_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("api_usage_logs", "cache_read_tokens", schema="public")
    op.drop_column("api_usage_logs", "cache_write_tokens", schema="public")
