"""Baseline schema of the team database: accounts, markets, costs and activity.

Video processing state lives in SQLite on each machine, never here. The browser only uses
Supabase to sign in, so every table is closed to the public (anon) key.

Revision ID: 1001_baseline
Revises: None
Create Date: 2026-12-24
"""

from alembic import op

revision = "1001_baseline"
down_revision = None
branch_labels = None
depends_on = None

_TABLES = (
    "profiles",
    "user_drive_credentials",
    "worker_machines",
    "markets",
    "translation_glossary_terms",
    "market_global_config",
    "api_usage_logs",
    "job_runs",
    "transvoice_event_logs",
)

_CREATE_TABLES = (
    """
    CREATE TABLE public.profiles (
        id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
        asr_provider text,
        email text NOT NULL UNIQUE,
        full_name text,
        role text NOT NULL DEFAULT 'member',
        is_active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_profiles_role CHECK (role IN ('admin', 'member')),
        CONSTRAINT ck_profiles_asr_provider
            CHECK (asr_provider IN ('faster_whisper', 'groq', 'hardsub_ocr', 'hybrid_ocr'))
    )
    """,
    """
    CREATE TABLE public.user_drive_credentials (
        user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
        google_email text NOT NULL,
        encrypted_refresh_token text NOT NULL,
        scope text NOT NULL,
        status text NOT NULL DEFAULT 'active',
        connected_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_user_drive_credentials_status
            CHECK (status IN ('active', 'revoked', 'error'))
    )
    """,
    """
    CREATE TABLE public.worker_machines (
        machine_id uuid PRIMARY KEY,
        user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
        name varchar(255),
        pairing_hash varchar(64) UNIQUE,
        pairing_until timestamptz,
        last_seen timestamptz,
        run_id uuid,
        process_id uuid,
        status varchar(24) NOT NULL DEFAULT 'idle',
        render_encoder varchar(32),
        result jsonb
    )
    """,
    """
    CREATE TABLE public.markets (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
        code text NOT NULL,
        name text NOT NULL,
        target_language text NOT NULL,
        chars_per_second double precision NOT NULL DEFAULT 15.0,
        lang_notes text NOT NULL DEFAULT '',
        tts_speaking_rate double precision NOT NULL DEFAULT 1.0,
        previous_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
        is_active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT uq_markets_code UNIQUE (code),
        CONSTRAINT ck_markets_code_upper CHECK (code = upper(code)),
        CONSTRAINT ck_markets_tts_speaking_rate
            CHECK (tts_speaking_rate >= 0.5 AND tts_speaking_rate <= 2.0),
        CONSTRAINT ck_markets_chars_per_second
            CHECK (chars_per_second > 0 AND chars_per_second <= 50)
    )
    """,
    """
    CREATE TABLE public.translation_glossary_terms (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
        market_id uuid REFERENCES public.markets(id) ON DELETE CASCADE,
        source_term text NOT NULL,
        target_term text NOT NULL,
        note text NOT NULL DEFAULT '',
        case_sensitive boolean NOT NULL DEFAULT false,
        is_active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_glossary_source_term_len CHECK (char_length(source_term) BETWEEN 1 AND 200),
        CONSTRAINT ck_glossary_target_term_len CHECK (char_length(target_term) BETWEEN 1 AND 400)
    )
    """,
    """
    CREATE TABLE public.market_global_config (
        id integer PRIMARY KEY DEFAULT 1,
        tts_provider text NOT NULL DEFAULT 'omnivoice',
        omnivoice_api_url text NOT NULL DEFAULT '',
        gemini_tts_model text NOT NULL DEFAULT 'gemini-2.5-flash-preview-tts',
        translation_prompt_template text NOT NULL,
        translation_provider_chain jsonb NOT NULL DEFAULT '[]'::jsonb,
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_market_global_config_singleton CHECK (id = 1)
    )
    """,
    """
    CREATE TABLE public.api_usage_logs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
        market_id uuid REFERENCES public.markets(id) ON DELETE SET NULL,
        task_id uuid,
        service_type text NOT NULL,
        provider text NOT NULL,
        model_name text NOT NULL,
        input_tokens integer NOT NULL DEFAULT 0,
        cache_write_tokens integer NOT NULL DEFAULT 0,
        cache_read_tokens integer NOT NULL DEFAULT 0,
        output_tokens integer NOT NULL DEFAULT 0,
        characters_count integer NOT NULL DEFAULT 0,
        cost_usd double precision NOT NULL DEFAULT 0.0,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE public.job_runs (
        id uuid PRIMARY KEY,
        user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
        actor_email text,
        machine_name text,
        volume text,
        video_name text NOT NULL,
        folder_name text,
        duration_sec double precision,
        market_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
        pipeline_steps jsonb NOT NULL DEFAULT '[]'::jsonb,
        current_stage text NOT NULL DEFAULT 'queued',
        status text NOT NULL DEFAULT 'running',
        progress_pct integer NOT NULL DEFAULT 0,
        elapsed_sec double precision,
        cost_usd numeric(12, 6) NOT NULL DEFAULT 0,
        error_message text,
        stage_timings jsonb,
        started_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz,
        CONSTRAINT ck_job_runs_status
            CHECK (status IN ('running', 'completed', 'failed', 'cancelled')),
        CONSTRAINT ck_job_runs_progress_pct CHECK (progress_pct BETWEEN 0 AND 100)
    )
    """,
    # task_id is the id of a video on one machine, so it cannot be a foreign key.
    """
    CREATE TABLE public.transvoice_event_logs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        task_id uuid,
        actor_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
        level text NOT NULL DEFAULT 'info',
        event_type text NOT NULL,
        message text NOT NULL,
        metadata jsonb,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_transvoice_event_logs_level
            CHECK (level IN ('info', 'warning', 'error', 'success'))
    )
    """,
)

_CREATE_INDEXES = (
    "CREATE INDEX idx_markets_created ON public.markets (created_at DESC)",
    "CREATE INDEX idx_glossary_user_market ON public.translation_glossary_terms (user_id, market_id)",
    # One entry per (owner, scope, case-folded source term); NULL market = every market.
    """
    CREATE UNIQUE INDEX uq_glossary_owner_scope_term ON public.translation_glossary_terms (
        user_id,
        COALESCE(market_id, '00000000-0000-0000-0000-000000000000'::uuid),
        lower(source_term)
    )
    """,
    "CREATE INDEX idx_api_usage_logs_created_at ON public.api_usage_logs (created_at DESC)",
    "CREATE INDEX idx_api_usage_logs_user_created ON public.api_usage_logs (user_id, created_at DESC)",
    "CREATE INDEX idx_job_runs_started_at ON public.job_runs (started_at DESC)",
    "CREATE INDEX idx_job_runs_user_started ON public.job_runs (user_id, started_at DESC)",
    "CREATE INDEX idx_job_runs_status_started ON public.job_runs (status, started_at DESC)",
    "CREATE INDEX idx_transvoice_event_logs_created_at ON public.transvoice_event_logs (created_at DESC)",
    """
    CREATE INDEX idx_transvoice_event_logs_task_created
        ON public.transvoice_event_logs (task_id, created_at DESC)
    """,
    """
    CREATE INDEX idx_transvoice_event_logs_actor_created
        ON public.transvoice_event_logs (actor_id, created_at DESC)
    """,
)

# SECURITY DEFINER functions must not trust the caller's search_path.
_CREATE_FUNCTIONS = {
    "handle_new_user": """
    CREATE FUNCTION public.handle_new_user() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
    BEGIN
        INSERT INTO public.profiles (id, email, full_name, role, is_active)
        VALUES (
            NEW.id,
            NEW.email,
            COALESCE(
                NULLIF(pg_catalog.btrim(NEW.raw_user_meta_data ->> 'full_name'), ''),
                pg_catalog.split_part(NEW.email, '@', 1)
            ),
            'member', true
        )
        ON CONFLICT (id) DO NOTHING;
        RETURN NEW;
    END;
    $$
    """,
    "handle_user_email_updated": """
    CREATE FUNCTION public.handle_user_email_updated() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
    BEGIN
        IF NEW.email IS DISTINCT FROM OLD.email THEN
            UPDATE public.profiles SET email = NEW.email WHERE id = NEW.id;
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    "handle_updated_at": """
    CREATE FUNCTION public.handle_updated_at() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
    BEGIN
        NEW.updated_at = pg_catalog.now();
        RETURN NEW;
    END;
    $$
    """,
}

_CREATE_TRIGGERS = (
    """
    CREATE TRIGGER on_auth_user_created AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user()
    """,
    """
    CREATE TRIGGER on_auth_user_email_updated AFTER UPDATE OF email ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_user_email_updated()
    """,
    """
    CREATE TRIGGER on_profiles_updated_at BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at()
    """,
    """
    CREATE TRIGGER on_user_drive_credentials_updated_at BEFORE UPDATE ON public.user_drive_credentials
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at()
    """,
)


def upgrade() -> None:
    for statement in (*_CREATE_TABLES, *_CREATE_INDEXES):
        op.execute(statement)
    for name, statement in _CREATE_FUNCTIONS.items():
        op.execute(statement)
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{name}() FROM public, anon, authenticated")
    for statement in _CREATE_TRIGGERS:
        op.execute(statement)
    # Alembic creates its own version table in the same schema before this runs.
    for table in (*_TABLES, "alembic_version"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM public, anon, authenticated")


def downgrade() -> None:
    raise NotImplementedError("The baseline cannot be downgraded.")
