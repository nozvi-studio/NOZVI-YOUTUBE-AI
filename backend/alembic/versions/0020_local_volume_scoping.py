"""Add local volume scoping column to dub_tasks and render_jobs."""

from alembic import op
import sqlalchemy as sa

revision = "0020_local_volume_scoping"
down_revision = "0019_worker_machine_render_encoder"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dub_tasks",
        sa.Column("volume", sa.Text(), nullable=True),
        schema="public",
    )
    op.add_column(
        "render_jobs",
        sa.Column("volume", sa.Text(), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("render_jobs", "volume", schema="public")
    op.drop_column("dub_tasks", "volume", schema="public")
