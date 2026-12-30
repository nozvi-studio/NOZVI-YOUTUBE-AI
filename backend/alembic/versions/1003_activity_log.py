"""Where each account is signed in, for the admins' Google Sheet.

One row per account and machine, overwritten while the app is open. Sign-ins and sign-outs go to
`transvoice_event_logs`, which already exists.

`service_role` may read what the Sheet shows. The cost and error columns stay closed; `metadata`
of other events can hold a cost, and the function never asks for those events.

Revision ID: 1003_activity_log
Revises: 1002_market_access
Create Date: 2026-12-30
"""

from alembic import op

revision = "1003_activity_log"
down_revision = "1002_market_access"
branch_labels = None
depends_on = None

_GRANTS = (
    "GRANT SELECT (user_id, machine_id, machine_name, signed_in, last_seen_at) ON public.user_activity TO service_role",
    "GRANT SELECT (user_id, actor_email, machine_name, video_name, market_codes, current_stage, status, progress_pct,"
    " started_at, updated_at, finished_at) ON public.job_runs TO service_role",
    "GRANT SELECT (event_type, actor_id, metadata, created_at) ON public.transvoice_event_logs TO service_role",
)


def upgrade() -> None:
    # The foreign key needs a short lock on `profiles`, which an open app can keep in use.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        """
        CREATE TABLE public.user_activity (
            user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
            machine_id uuid NOT NULL,
            machine_name text NOT NULL,
            signed_in boolean NOT NULL,
            last_seen_at timestamptz NOT NULL,
            PRIMARY KEY (user_id, machine_id)
        )
        """
    )
    op.execute("ALTER TABLE public.user_activity ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.user_activity FROM public, anon, authenticated")
    op.execute("REVOKE ALL ON public.user_activity FROM service_role")
    for grant in _GRANTS:
        op.execute(grant)


def downgrade() -> None:
    for grant in _GRANTS:
        op.execute(grant.replace("GRANT", "REVOKE").replace(" TO ", " FROM "))
    op.execute("DROP TABLE public.user_activity")
