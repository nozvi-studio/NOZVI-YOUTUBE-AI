"""Pair a local worker and persist its latest benchmark."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009_worker_machines"
down_revision = "0008_asr_preferences"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "worker_machines",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("machine_id", sa.Uuid(), unique=True),
        sa.Column("name", sa.String(255)),
        sa.Column("pairing_hash", sa.String(64), unique=True),
        sa.Column("pairing_until", sa.DateTime(timezone=True)),
        sa.Column("last_seen", sa.DateTime(timezone=True)),
        sa.Column("run_id", sa.Uuid()),
        sa.Column("process_id", sa.Uuid()),
        sa.Column("status", sa.String(24), nullable=False, server_default="idle"),
        sa.Column("result", JSONB()),
        schema="public",
    )
    op.execute("ALTER TABLE public.worker_machines ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.worker_machines FROM anon, authenticated")


def downgrade():
    op.drop_table("worker_machines", schema="public")
