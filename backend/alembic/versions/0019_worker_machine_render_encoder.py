"""Add render_encoder column to public.worker_machines."""

from alembic import op
import sqlalchemy as sa

revision = "0019_worker_machine_render_encoder"
down_revision = "0018_render_subtitle_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "worker_machines",
        sa.Column("render_encoder", sa.String(length=32), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("worker_machines", "render_encoder", schema="public")
