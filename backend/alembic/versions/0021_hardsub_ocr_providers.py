"""Allow hardsub_ocr and hybrid_ocr in profiles and dub_tasks asr_provider constraints."""

from alembic import op

revision = "0021_hardsub_ocr_providers"
down_revision = "0020_local_volume_scoping"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("profiles", "dub_tasks"):
        op.drop_constraint(f"ck_{table}_asr_provider", table, schema="public", type_="check")
        op.create_check_constraint(
            f"ck_{table}_asr_provider",
            table,
            "asr_provider IN ('faster_whisper', 'groq', 'hardsub_ocr', 'hybrid_ocr')",
            schema="public",
        )


def downgrade() -> None:
    for table in ("dub_tasks", "profiles"):
        op.drop_constraint(f"ck_{table}_asr_provider", table, schema="public", type_="check")
        op.create_check_constraint(
            f"ck_{table}_asr_provider",
            table,
            "asr_provider IN ('faster_whisper', 'groq')",
            schema="public",
        )
