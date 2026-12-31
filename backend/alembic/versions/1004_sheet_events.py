"""Let the admins' Google Sheet show the event log and add its own market switches to it.

`service_role` gets the event text, the ids that join an event to its video, and the few columns
of a new event. It still cannot change or delete events. The app itself needs none of this, so
it also runs on a database without this revision.

Revision ID: 1004_sheet_events
Revises: 1003_activity_log
Create Date: 2026-12-31
"""

from alembic import op

revision = "1004_sheet_events"
down_revision = "1003_activity_log"
branch_labels = None
depends_on = None

_GRANTS = (
    "GRANT SELECT (id, task_id, message) ON public.transvoice_event_logs TO service_role",
    "GRANT INSERT (actor_id, event_type, message, metadata) ON public.transvoice_event_logs TO service_role",
    "GRANT SELECT (id) ON public.job_runs TO service_role",
)


def upgrade() -> None:
    for grant in _GRANTS:
        op.execute(grant)


def downgrade() -> None:
    for grant in _GRANTS:
        op.execute(grant.replace("GRANT", "REVOKE").replace(" TO ", " FROM "))
