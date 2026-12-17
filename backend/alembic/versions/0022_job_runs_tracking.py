"""Add public.job_runs tracking table and decouple transvoice_event_logs.task_id FK."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0022_job_runs_tracking"
down_revision = "0021_hardsub_ocr_providers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop FK from transvoice_event_logs.task_id -> dub_tasks.id so local SQLite task IDs
    # can write activity logs directly to Supabase without requiring cloud dub_tasks rows.
    op.execute(
        """
        DO $$
        DECLARE
            fk_name text;
        BEGIN
            SELECT tc.constraint_name INTO fk_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
            WHERE tc.table_schema = 'public'
              AND tc.table_name = 'transvoice_event_logs'
              AND tc.constraint_type = 'FOREIGN KEY'
              AND kcu.column_name = 'task_id'
            LIMIT 1;
            IF fk_name IS NOT NULL THEN
                EXECUTE format('ALTER TABLE public.transvoice_event_logs DROP CONSTRAINT %I', fk_name);
            END IF;
        END $$;
        """
    )

    op.create_table(
        "job_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_email", sa.Text(), nullable=True),
        sa.Column("machine_name", sa.Text(), nullable=True),
        sa.Column("volume", sa.Text(), nullable=True),
        sa.Column("video_name", sa.Text(), nullable=False),
        sa.Column("folder_name", sa.Text(), nullable=True),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column(
            "market_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "pipeline_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "current_stage",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'running'"),
        ),
        sa.Column(
            "progress_pct",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("elapsed_sec", sa.Float(), nullable=True),
        sa.Column(
            "cost_usd",
            sa.Numeric(12, 6),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("stage_timings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "started_at",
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
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled')",
            name="ck_job_runs_status",
        ),
        sa.CheckConstraint(
            "progress_pct BETWEEN 0 AND 100",
            name="ck_job_runs_progress_pct",
        ),
        schema="public",
    )
    op.create_index(
        "idx_job_runs_started_at",
        "job_runs",
        [sa.text("started_at DESC")],
        schema="public",
    )
    op.create_index(
        "idx_job_runs_user_started",
        "job_runs",
        ["user_id", sa.text("started_at DESC")],
        schema="public",
    )
    op.create_index(
        "idx_job_runs_status_started",
        "job_runs",
        ["status", sa.text("started_at DESC")],
        schema="public",
    )


def downgrade() -> None:
    op.drop_index("idx_job_runs_status_started", table_name="job_runs", schema="public")
    op.drop_index("idx_job_runs_user_started", table_name="job_runs", schema="public")
    op.drop_index("idx_job_runs_started_at", table_name="job_runs", schema="public")
    op.drop_table("job_runs", schema="public")
