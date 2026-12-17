"""Add hardware_mode column to public.profiles for 3-mode resource limits."""

from alembic import op
import sqlalchemy as sa

revision = "0014_hardware_mode"
down_revision = "0013_multi_market_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column(
            "hardware_mode",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'balanced'"),
        ),
        schema="public",
    )
    op.create_check_constraint(
        "ck_profiles_hardware_mode",
        "profiles",
        "hardware_mode IN ('max', 'balanced', 'light')",
        schema="public",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_profiles_hardware_mode",
        "profiles",
        schema="public",
        type_="check",
    )
    op.drop_column("profiles", "hardware_mode", schema="public")
