"""Add worker lease columns (locked_by, locked_at) to narrations and render_jobs."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0016_worker_leases"
down_revision = "0015_render_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "narrations",
        sa.Column("locked_by", postgresql.UUID(as_uuid=True), nullable=True),
        schema="public",
    )
    op.add_column(
        "narrations",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        schema="public",
    )
    op.create_index(
        "ix_narrations_active_lease",
        "narrations",
        ["locked_at"],
        schema="public",
        postgresql_where=sa.text("state = 'running'"),
    )

    op.add_column(
        "render_jobs",
        sa.Column("locked_by", postgresql.UUID(as_uuid=True), nullable=True),
        schema="public",
    )
    op.add_column(
        "render_jobs",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        schema="public",
    )
    op.create_index(
        "ix_render_jobs_active_lease",
        "render_jobs",
        ["locked_at"],
        schema="public",
        postgresql_where=sa.text("state IN ('separating', 'mixing')"),
    )


def downgrade() -> None:
    op.drop_index("ix_render_jobs_active_lease", table_name="render_jobs", schema="public")
    op.drop_column("render_jobs", "locked_at", schema="public")
    op.drop_column("render_jobs", "locked_by", schema="public")

    op.drop_index("ix_narrations_active_lease", table_name="narrations", schema="public")
    op.drop_column("narrations", "locked_at", schema="public")
    op.drop_column("narrations", "locked_by", schema="public")
