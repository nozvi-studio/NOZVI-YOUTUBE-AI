"""Drop dead Supabase objects no code reads or writes.

- public.transvoice_videos and public.transvoice_upload_sessions (legacy video store)
- public.transvoice_event_logs.video_id (and its foreign key to transvoice_videos)
- public.profiles.hardware_mode (the hardware mode is now stored per machine)

Every drop uses IF EXISTS so a database built from 0001 (which never had the two
legacy tables) upgrades cleanly. Downgrade restores the empty structure only; the
data does not come back. Restore it from the JSON backup taken before upgrading.
Downgrade targets the shared database as it was at 0028; on a database built from
0001 it creates the two legacy tables, which never existed there.

Revision ID: 0029_drop_dead_tables
Revises: 0028_remove_edge_tts_default
Create Date: 2026-12-22
"""

from alembic import op

revision = "0029_drop_dead_tables"
down_revision = "0028_remove_edge_tts_default"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Dropping a column on profiles takes an ACCESS EXCLUSIVE lock. On the shared
    # database, fail fast (and roll back) instead of stalling every login behind it.
    op.execute("SET LOCAL lock_timeout = '5s'")
    # The foreign key to transvoice_videos goes away with the column.
    op.execute("ALTER TABLE public.transvoice_event_logs DROP COLUMN IF EXISTS video_id")
    op.execute("DROP TABLE IF EXISTS public.transvoice_upload_sessions")
    op.execute("DROP TABLE IF EXISTS public.transvoice_videos")
    op.execute("ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS ck_profiles_hardware_mode")
    op.execute("ALTER TABLE public.profiles DROP COLUMN IF EXISTS hardware_mode")


def downgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.transvoice_videos (
            id uuid PRIMARY KEY,
            created_by uuid REFERENCES public.profiles(id),
            title text NOT NULL,
            source_type text NOT NULL,
            source_url text,
            gdrive_file_id text,
            storage_path text,
            file_size_bytes bigint,
            duration_seconds double precision,
            upload_status text NOT NULL DEFAULT 'uploading',
            srt_status text NOT NULL DEFAULT 'pending',
            srt_progress smallint NOT NULL DEFAULT 0,
            srt_stage_label text,
            srt_language text,
            srt_content text,
            srt_file_path text,
            srt_segment_count integer NOT NULL DEFAULT 0,
            retry_count smallint NOT NULL DEFAULT 0,
            last_checkpoint jsonb,
            error_message text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_transvoice_videos_source_type
                CHECK (source_type IN ('local', 'gdrive')),
            CONSTRAINT ck_transvoice_videos_upload_status
                CHECK (upload_status IN (
                    'uploading', 'remote_pending', 'queued_download', 'downloading', 'ready', 'failed'
                )),
            CONSTRAINT ck_transvoice_videos_srt_status
                CHECK (srt_status IN (
                    'pending', 'queued', 'extracting', 'completed', 'failed', 'cancelled'
                ))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE public.transvoice_upload_sessions (
            id uuid PRIMARY KEY,
            video_id uuid NOT NULL REFERENCES public.transvoice_videos(id) ON DELETE CASCADE,
            filename text NOT NULL,
            total_size_bytes bigint NOT NULL,
            chunk_size_bytes integer NOT NULL,
            total_chunks integer NOT NULL,
            uploaded_chunks jsonb NOT NULL DEFAULT '[]'::jsonb,
            status text NOT NULL DEFAULT 'active',
            expires_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_transvoice_upload_sessions_status
                CHECK (status IN ('active', 'completed', 'aborted'))
        )
        """
    )
    # Match the originals: RLS on, no grants to the API roles (backend-only access).
    for table in ("transvoice_videos", "transvoice_upload_sessions"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM public, anon, authenticated")
    op.execute(
        "ALTER TABLE public.transvoice_event_logs ADD COLUMN video_id uuid "
        "REFERENCES public.transvoice_videos(id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE public.profiles ADD COLUMN hardware_mode text NOT NULL DEFAULT 'balanced'"
    )
    op.execute(
        "ALTER TABLE public.profiles ADD CONSTRAINT ck_profiles_hardware_mode "
        "CHECK (hardware_mode IN ('max', 'balanced', 'light'))"
    )
