"""Markets each account may work with.

Accounts that already exist keep every market, so the upgrade stops nobody. Accounts and
markets added later start with nothing granted.

It also lets `service_role` use the columns the function behind the admins' Google Sheet needs
(supabase/functions/market-access). It cannot change a role or an email, or read another table.

Revision ID: 1002_market_access
Revises: 1001_baseline
Create Date: 2026-12-29
"""

from alembic import op

revision = "1002_market_access"
down_revision = "1001_baseline"
branch_labels = None
depends_on = None

_GRANTS = (
    "GRANT SELECT (id, email, full_name, role, is_active, allowed_market_ids, created_at) ON public.profiles TO service_role",
    "GRANT UPDATE (full_name, is_active, allowed_market_ids) ON public.profiles TO service_role",
    "GRANT SELECT (id, code, name, target_language, is_active) ON public.markets TO service_role",
    "GRANT UPDATE (is_active, updated_at) ON public.markets TO service_role",
)


def upgrade() -> None:
    # An open app can keep the table in use. Fail and let the admin try again, rather than wait
    # while every request that needs an account queues behind this one.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE public.profiles ADD COLUMN allowed_market_ids jsonb NOT NULL DEFAULT '[]'::jsonb")
    op.execute(
        """
        UPDATE public.profiles
        SET allowed_market_ids = (
            SELECT COALESCE(jsonb_agg(id::text), '[]'::jsonb) FROM public.markets
        )
        WHERE role = 'member'
        """
    )
    for grant in _GRANTS:
        op.execute(grant)


def downgrade() -> None:
    for grant in _GRANTS:
        op.execute(grant.replace("GRANT", "REVOKE").replace(" TO ", " FROM "))
    op.execute("ALTER TABLE public.profiles DROP COLUMN allowed_market_ids")
