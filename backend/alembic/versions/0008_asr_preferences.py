"""Persist account ASR preferences and per-task snapshots."""

from alembic import op
import sqlalchemy as sa

revision = "0008_asr_preferences"
down_revision = "0007_step2_translate_and_markets"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("profiles", "dub_tasks"):
        op.add_column(table, sa.Column("asr_provider", sa.Text(), nullable=True), schema="public")
        op.create_check_constraint(
            f"ck_{table}_asr_provider", table,
            "asr_provider IN ('faster_whisper', 'groq')", schema="public",
        )


def downgrade():
    for table in ("dub_tasks", "profiles"):
        op.drop_column(table, "asr_provider", schema="public")
