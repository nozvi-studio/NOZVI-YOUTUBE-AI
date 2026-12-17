"""Create Phase 3 TransVoice tables, Read-Only RLS, REVOKE, queue index and triggers.

Revision ID: 0002_phase3_transvoice
Revises: 0001_profiles_rls
Create Date: 2026-11-23 04:30:00.000000

SQL Contract (Approved for Human Gate 1 — executed against live Supabase only in Phase 3 Implement):

-- 1. public.user_drive_credentials (Backend-only; encrypted refresh_token; zero client access)
CREATE TABLE public.user_drive_credentials (
  user_id UUID NOT NULL PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
  google_email TEXT NOT NULL,
  encrypted_refresh_token TEXT NOT NULL,
  scope TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'error')),
  connected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.user_drive_credentials ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.user_drive_credentials FROM public, anon, authenticated;

-- 2. public.dub_batches (Read-Only RLS for owner; backend-only writes)
CREATE TABLE public.dub_batches (
  id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  total_files INTEGER NOT NULL CHECK (total_files > 0),
  output_mode TEXT NOT NULL CHECK (output_mode IN ('batch_root', 'per_video')),
  default_output_folder_id TEXT,
  default_output_folder_name TEXT,
  default_output_folder_link TEXT,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (
    status IN ('uploading', 'queued', 'processing', 'completed', 'partial_failed', 'failed', 'cancelled')
  ),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_dub_batches_user_created ON public.dub_batches (user_id, created_at DESC);

ALTER TABLE public.dub_batches ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can view own dub batches"
  ON public.dub_batches
  FOR SELECT
  TO authenticated
  USING ((select auth.uid()) = user_id);

REVOKE INSERT, UPDATE, DELETE ON public.dub_batches FROM public, anon, authenticated;

-- 3. public.dub_tasks (Persistent PostgreSQL Queue; Zero srt_content column)
CREATE TABLE public.dub_tasks (
  id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
  batch_id UUID NOT NULL REFERENCES public.dub_batches(id) ON DELETE CASCADE,
  user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
  file_name TEXT NOT NULL,
  file_size BIGINT NOT NULL CHECK (file_size > 0),
  duration DOUBLE PRECISION,
  source_type TEXT NOT NULL CHECK (source_type IN ('gdrive', 'upload')),
  source_drive_file_id TEXT,
  tus_upload_id TEXT UNIQUE,
  target_output_folder_id TEXT NOT NULL,
  create_video_subfolder BOOLEAN NOT NULL DEFAULT true,
  resolved_output_folder_id TEXT,
  output_srt_drive_file_id TEXT,
  output_drive_web_link TEXT,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (
    status IN (
      'uploading', 'queued', 'downloading', 'extracting',
      'transcribing', 'uploading_output', 'completed', 'failed', 'cancelled'
    )
  ),
  progress_pct SMALLINT NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
  locked_by UUID,
  locked_at TIMESTAMPTZ,
  visibility_timeout_sec INTEGER NOT NULL DEFAULT 90 CHECK (visibility_timeout_sec > 0),
  attempts SMALLINT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts SMALLINT NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
  next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  error_code TEXT,
  error_message TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_dub_tasks_user_created ON public.dub_tasks (user_id, created_at DESC);
CREATE INDEX idx_dub_tasks_batch_status ON public.dub_tasks (batch_id, status);
CREATE INDEX idx_dub_tasks_queue_poll
  ON public.dub_tasks (next_run_at ASC, created_at ASC)
  WHERE status = 'queued';

ALTER TABLE public.dub_tasks ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can view own dub tasks"
  ON public.dub_tasks
  FOR SELECT
  TO authenticated
  USING ((select auth.uid()) = user_id);

REVOKE INSERT, UPDATE, DELETE ON public.dub_tasks FROM public, anon, authenticated;

-- 4. public.dub_task_chunks (Backend-only transient Whisper checkpoint; deleted on task completed)
CREATE TABLE public.dub_task_chunks (
  id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id UUID NOT NULL REFERENCES public.dub_tasks(id) ON DELETE CASCADE,
  chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
  start_ms BIGINT NOT NULL CHECK (start_ms >= 0),
  end_ms BIGINT NOT NULL CHECK (end_ms >= start_ms),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
  transcript_json JSONB,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_dub_task_chunks_task_index UNIQUE (task_id, chunk_index)
);

ALTER TABLE public.dub_task_chunks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.dub_task_chunks FROM public, anon, authenticated;

-- 5. Hardened updated_at trigger function (Supabase Security Advisor compliant)
CREATE OR REPLACE FUNCTION public.handle_phase3_updated_at()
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

REVOKE EXECUTE ON FUNCTION public.handle_phase3_updated_at() FROM public, anon, authenticated;

CREATE TRIGGER on_user_drive_credentials_updated_at
  BEFORE UPDATE ON public.user_drive_credentials
  FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at();

CREATE TRIGGER on_dub_batches_updated_at
  BEFORE UPDATE ON public.dub_batches
  FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at();

CREATE TRIGGER on_dub_tasks_updated_at
  BEFORE UPDATE ON public.dub_tasks
  FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at();

CREATE TRIGGER on_dub_task_chunks_updated_at
  BEFORE UPDATE ON public.dub_task_chunks
  FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at();
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_phase3_transvoice"
down_revision: Union[str, Sequence[str], None] = "0001_profiles_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


UPGRADE_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE public.user_drive_credentials (
      user_id UUID NOT NULL PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
      google_email TEXT NOT NULL,
      encrypted_refresh_token TEXT NOT NULL,
      scope TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'error')),
      connected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "ALTER TABLE public.user_drive_credentials ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON public.user_drive_credentials FROM public, anon, authenticated",
    """
    CREATE TABLE public.dub_batches (
      id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
      total_files INTEGER NOT NULL CHECK (total_files > 0),
      output_mode TEXT NOT NULL CHECK (output_mode IN ('batch_root', 'per_video')),
      default_output_folder_id TEXT,
      default_output_folder_name TEXT,
      default_output_folder_link TEXT,
      status TEXT NOT NULL DEFAULT 'queued' CHECK (
        status IN ('uploading', 'queued', 'processing', 'completed', 'partial_failed', 'failed', 'cancelled')
      ),
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX idx_dub_batches_user_created ON public.dub_batches (user_id, created_at DESC)",
    "ALTER TABLE public.dub_batches ENABLE ROW LEVEL SECURITY",
    """
    CREATE POLICY "Users can view own dub batches"
      ON public.dub_batches
      FOR SELECT
      TO authenticated
      USING ((select auth.uid()) = user_id)
    """,
    "REVOKE INSERT, UPDATE, DELETE ON public.dub_batches FROM public, anon, authenticated",
    """
    CREATE TABLE public.dub_tasks (
      id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
      batch_id UUID NOT NULL REFERENCES public.dub_batches(id) ON DELETE CASCADE,
      user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
      file_name TEXT NOT NULL,
      file_size BIGINT NOT NULL CHECK (file_size > 0),
      duration DOUBLE PRECISION,
      source_type TEXT NOT NULL CHECK (source_type IN ('gdrive', 'upload')),
      source_drive_file_id TEXT,
      tus_upload_id TEXT UNIQUE,
      target_output_folder_id TEXT NOT NULL,
      create_video_subfolder BOOLEAN NOT NULL DEFAULT true,
      resolved_output_folder_id TEXT,
      output_srt_drive_file_id TEXT,
      output_drive_web_link TEXT,
      status TEXT NOT NULL DEFAULT 'queued' CHECK (
        status IN (
          'uploading', 'queued', 'downloading', 'extracting',
          'transcribing', 'uploading_output', 'completed', 'failed', 'cancelled'
        )
      ),
      progress_pct SMALLINT NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
      locked_by UUID,
      locked_at TIMESTAMPTZ,
      visibility_timeout_sec INTEGER NOT NULL DEFAULT 90 CHECK (visibility_timeout_sec > 0),
      attempts SMALLINT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
      max_attempts SMALLINT NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
      next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      error_code TEXT,
      error_message TEXT,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX idx_dub_tasks_user_created ON public.dub_tasks (user_id, created_at DESC)",
    "CREATE INDEX idx_dub_tasks_batch_status ON public.dub_tasks (batch_id, status)",
    """
    CREATE INDEX idx_dub_tasks_queue_poll
      ON public.dub_tasks (next_run_at ASC, created_at ASC)
      WHERE status = 'queued'
    """,
    "ALTER TABLE public.dub_tasks ENABLE ROW LEVEL SECURITY",
    """
    CREATE POLICY "Users can view own dub tasks"
      ON public.dub_tasks
      FOR SELECT
      TO authenticated
      USING ((select auth.uid()) = user_id)
    """,
    "REVOKE INSERT, UPDATE, DELETE ON public.dub_tasks FROM public, anon, authenticated",
    """
    CREATE TABLE public.dub_task_chunks (
      id UUID NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
      task_id UUID NOT NULL REFERENCES public.dub_tasks(id) ON DELETE CASCADE,
      chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
      start_ms BIGINT NOT NULL CHECK (start_ms >= 0),
      end_ms BIGINT NOT NULL CHECK (end_ms >= start_ms),
      status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
      transcript_json JSONB,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      CONSTRAINT uq_dub_task_chunks_task_index UNIQUE (task_id, chunk_index)
    )
    """,
    "ALTER TABLE public.dub_task_chunks ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON public.dub_task_chunks FROM public, anon, authenticated",
    """
    CREATE OR REPLACE FUNCTION public.handle_phase3_updated_at()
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
    """,
    "REVOKE EXECUTE ON FUNCTION public.handle_phase3_updated_at() FROM public, anon, authenticated",
    """
    CREATE TRIGGER on_user_drive_credentials_updated_at
      BEFORE UPDATE ON public.user_drive_credentials
      FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at()
    """,
    """
    CREATE TRIGGER on_dub_batches_updated_at
      BEFORE UPDATE ON public.dub_batches
      FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at()
    """,
    """
    CREATE TRIGGER on_dub_tasks_updated_at
      BEFORE UPDATE ON public.dub_tasks
      FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at()
    """,
    """
    CREATE TRIGGER on_dub_task_chunks_updated_at
      BEFORE UPDATE ON public.dub_task_chunks
      FOR EACH ROW EXECUTE FUNCTION public.handle_phase3_updated_at()
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TRIGGER IF EXISTS on_dub_task_chunks_updated_at ON public.dub_task_chunks",
    "DROP TRIGGER IF EXISTS on_dub_tasks_updated_at ON public.dub_tasks",
    "DROP TRIGGER IF EXISTS on_dub_batches_updated_at ON public.dub_batches",
    "DROP TRIGGER IF EXISTS on_user_drive_credentials_updated_at ON public.user_drive_credentials",
    "DROP FUNCTION IF EXISTS public.handle_phase3_updated_at()",
    "DROP TABLE IF EXISTS public.dub_task_chunks",
    "DROP TABLE IF EXISTS public.dub_tasks",
    "DROP TABLE IF EXISTS public.dub_batches",
    "DROP TABLE IF EXISTS public.user_drive_credentials",
)


def upgrade() -> None:
    """Apply Phase 3 TransVoice schema migration with asyncpg single-statement execution."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(sa.text(statement.strip()))


def downgrade() -> None:
    """Revert Phase 3 TransVoice schema migration cleanly."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(sa.text(statement.strip()))
