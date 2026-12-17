"""Drop public.api_usage_logs.task_id FK so cloud cost logs accept local SQLite task UUIDs.

Revision ID: 0023_drop_api_usage_logs_task_fk
Revises: 0022_job_runs_tracking
Create Date: 2026-12-13
"""

from alembic import op
import sqlalchemy as sa

revision = "0023_drop_api_usage_logs_task_fk"
down_revision = "0022_job_runs_tracking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE
                fk_name text;
            BEGIN
                FOR fk_name IN
                    SELECT c.conname
                    FROM pg_constraint c
                    JOIN pg_class t ON c.conrelid = t.oid
                    JOIN pg_namespace n ON t.relnamespace = n.oid
                    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                    WHERE n.nspname = 'public'
                      AND t.relname = 'api_usage_logs'
                      AND c.contype = 'f'
                      AND a.attname = 'task_id'
                LOOP
                    EXECUTE format('ALTER TABLE public.api_usage_logs DROP CONSTRAINT IF EXISTS %I', fk_name);
                END LOOP;
            END $$;
            """
        )
    )


def downgrade() -> None:
    op.create_foreign_key(
        "api_usage_logs_task_id_fkey",
        "api_usage_logs",
        "dub_tasks",
        ["task_id"],
        ["id"],
        source_schema="public",
        referent_schema="public",
        ondelete="SET NULL",
    )
