"""Create public.profiles table, Read-Only RLS, 3 hardened triggers, and backfill.

Revision ID: 0001_profiles_rls
Revises: None
Create Date: 2026-11-22 17:15:00

Phase 2 Skeleton Stub — SQL Contract for Human Gate 2 Review:

```sql
CREATE TABLE public.profiles (
  id UUID NOT NULL PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  full_name TEXT,
  role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.profiles
  ADD CONSTRAINT fk_profiles_auth_users
  FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE NOT VALID;

ALTER TABLE public.profiles VALIDATE CONSTRAINT fk_profiles_auth_users;

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can view own profile"
  ON public.profiles
  FOR SELECT
  TO authenticated
  USING ((select auth.uid()) = id);

REVOKE INSERT, UPDATE, DELETE ON public.profiles FROM public, anon, authenticated;

-- Trigger 1: AFTER INSERT ON auth.users
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
  INSERT INTO public.profiles (id, email, full_name, role, is_active)
  VALUES (
    NEW.id,
    NEW.email,
    COALESCE(
      NULLIF(pg_catalog.btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
      pg_catalog.split_part(NEW.email, '@', 1)
    ),
    'member',
    true
  )
  ON CONFLICT (id) DO NOTHING;
  RETURN NEW;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.handle_new_user() FROM public, anon, authenticated;

CREATE TRIGGER on_auth_user_created
  AFTER INSERT ON auth.users
  FOR EACH ROW
  EXECUTE FUNCTION public.handle_new_user();

-- Trigger 2: AFTER UPDATE OF email ON auth.users
CREATE OR REPLACE FUNCTION public.handle_user_email_updated()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
  IF NEW.email IS DISTINCT FROM OLD.email THEN
    UPDATE public.profiles
    SET email = NEW.email,
        updated_at = pg_catalog.now()
    WHERE id = NEW.id;
  END IF;
  RETURN NEW;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.handle_user_email_updated() FROM public, anon, authenticated;

CREATE TRIGGER on_auth_user_email_updated
  AFTER UPDATE OF email ON auth.users
  FOR EACH ROW
  EXECUTE FUNCTION public.handle_user_email_updated();

-- Trigger 3: BEFORE UPDATE ON public.profiles
CREATE OR REPLACE FUNCTION public.handle_profiles_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
  NEW.updated_at = pg_catalog.now();
  RETURN NEW;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.handle_profiles_updated_at() FROM public, anon, authenticated;

CREATE TRIGGER on_profiles_updated_at
  BEFORE UPDATE ON public.profiles
  FOR EACH ROW
  EXECUTE FUNCTION public.handle_profiles_updated_at();

-- Idempotent backfill for existing auth.users rows
INSERT INTO public.profiles (id, email, full_name, role, is_active)
SELECT
  u.id,
  u.email,
  COALESCE(
    NULLIF(pg_catalog.btrim(u.raw_user_meta_data ->> 'full_name'), ''),
    pg_catalog.split_part(u.email, '@', 1)
  ),
  'member',
  true
FROM auth.users u
WHERE u.email IS NOT NULL
ON CONFLICT (id) DO NOTHING;
```
"""
from collections.abc import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_profiles_rls"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create public.profiles, Read-Only RLS, 3 triggers, and idempotent backfill."""
    op.execute(
        sa.text(
            """
            CREATE TABLE public.profiles (
              id UUID NOT NULL PRIMARY KEY,
              email TEXT NOT NULL UNIQUE,
              full_name TEXT,
              role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
              is_active BOOLEAN NOT NULL DEFAULT true,
              created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
              updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
    )

    op.execute(
        sa.text(
            """
            ALTER TABLE public.profiles
              ADD CONSTRAINT fk_profiles_auth_users
              FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE NOT VALID
            """
        )
    )

    op.execute(
        sa.text(
            """
            ALTER TABLE public.profiles VALIDATE CONSTRAINT fk_profiles_auth_users
            """
        )
    )

    op.execute(
        sa.text(
            """
            ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE POLICY "Users can view own profile"
              ON public.profiles
              FOR SELECT
              TO authenticated
              USING ((select auth.uid()) = id)
            """
        )
    )

    op.execute(
        sa.text(
            """
            REVOKE INSERT, UPDATE, DELETE ON public.profiles FROM public, anon, authenticated
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.handle_new_user()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = ''
            AS $$
            BEGIN
              INSERT INTO public.profiles (id, email, full_name, role, is_active)
              VALUES (
                NEW.id,
                NEW.email,
                COALESCE(
                  NULLIF(pg_catalog.btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
                  pg_catalog.split_part(NEW.email, '@', 1)
                ),
                'member',
                true
              )
              ON CONFLICT (id) DO NOTHING;
              RETURN NEW;
            END;
            $$
            """
        )
    )

    op.execute(
        sa.text(
            """
            REVOKE EXECUTE ON FUNCTION public.handle_new_user() FROM public, anon, authenticated
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE TRIGGER on_auth_user_created
              AFTER INSERT ON auth.users
              FOR EACH ROW
              EXECUTE FUNCTION public.handle_new_user()
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.handle_user_email_updated()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = ''
            AS $$
            BEGIN
              IF NEW.email IS DISTINCT FROM OLD.email THEN
                UPDATE public.profiles
                SET email = NEW.email,
                    updated_at = pg_catalog.now()
                WHERE id = NEW.id;
              END IF;
              RETURN NEW;
            END;
            $$
            """
        )
    )

    op.execute(
        sa.text(
            """
            REVOKE EXECUTE ON FUNCTION public.handle_user_email_updated() FROM public, anon, authenticated
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE TRIGGER on_auth_user_email_updated
              AFTER UPDATE OF email ON auth.users
              FOR EACH ROW
              EXECUTE FUNCTION public.handle_user_email_updated()
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION public.handle_profiles_updated_at()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = ''
            AS $$
            BEGIN
              NEW.updated_at = pg_catalog.now();
              RETURN NEW;
            END;
            $$
            """
        )
    )

    op.execute(
        sa.text(
            """
            REVOKE EXECUTE ON FUNCTION public.handle_profiles_updated_at() FROM public, anon, authenticated
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE TRIGGER on_profiles_updated_at
              BEFORE UPDATE ON public.profiles
              FOR EACH ROW
              EXECUTE FUNCTION public.handle_profiles_updated_at()
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO public.profiles (id, email, full_name, role, is_active)
            SELECT
              u.id,
              u.email,
              COALESCE(
                NULLIF(pg_catalog.btrim(u.raw_user_meta_data ->> 'full_name'), ''),
                pg_catalog.split_part(u.email, '@', 1)
              ),
              'member',
              true
            FROM auth.users u
            WHERE u.email IS NOT NULL
            ON CONFLICT (id) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    """Drop triggers, functions, policies, and public.profiles table."""
    op.execute(
        sa.text("DROP TRIGGER IF EXISTS on_profiles_updated_at ON public.profiles")
    )
    op.execute(
        sa.text("DROP TRIGGER IF EXISTS on_auth_user_email_updated ON auth.users")
    )
    op.execute(
        sa.text("DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users")
    )
    op.execute(
        sa.text("DROP FUNCTION IF EXISTS public.handle_profiles_updated_at()")
    )
    op.execute(
        sa.text("DROP FUNCTION IF EXISTS public.handle_user_email_updated()")
    )
    op.execute(
        sa.text("DROP FUNCTION IF EXISTS public.handle_new_user()")
    )
    op.execute(
        sa.text(
            'DROP POLICY IF EXISTS "Users can view own profile" ON public.profiles'
        )
    )
    op.execute(sa.text("DROP TABLE IF EXISTS public.profiles"))
