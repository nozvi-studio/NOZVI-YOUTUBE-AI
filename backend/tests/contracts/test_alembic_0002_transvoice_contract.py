import importlib.util
from pathlib import Path

from alembic import op

from backend.app.core.config import Settings, validate_phase3_runtime_settings
from backend.app.models import (
    Base,
    DubBatch,
    DubTask,
    DubTaskChunk,
    UserDriveCredential,
)

MIGRATION_0002_PATH = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0002_create_phase3_transvoice_tables.py"
)


def _load_migration_0002():
    spec = importlib.util.spec_from_file_location("migration_0002_phase3", MIGRATION_0002_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_orm_models_match_phase3_contract_and_have_no_srt_content_column(monkeypatch):
    registered_tables = set(Base.metadata.tables.keys())
    assert {
        "public.profiles",
        "public.user_drive_credentials",
        "public.dub_batches",
        "public.dub_tasks",
        "public.dub_task_chunks",
    }.issubset(registered_tables)

    assert "srt_content" not in set(DubTask.__table__.columns.keys())
    assert "srt_content" not in set(DubBatch.__table__.columns.keys())
    assert {"user_id", "google_email", "encrypted_refresh_token", "scope", "status"}.issubset(
        set(UserDriveCredential.__table__.columns.keys())
    )
    assert {"id", "task_id", "chunk_index", "start_ms", "end_ms", "status", "transcript_json"}.issubset(
        set(DubTaskChunk.__table__.columns.keys())
    )

    executed_sql: list[str] = []
    monkeypatch.setattr(op, "execute", lambda stmt, *_a, **_kw: executed_sql.append(str(stmt)))
    migration = _load_migration_0002()
    migration.upgrade()
    combined = "\n".join(executed_sql)
    assert "srt_content" not in combined.lower()


def test_migration_0002_chains_from_0001_and_enforces_rls_revoke_and_triggers(monkeypatch):
    migration = _load_migration_0002()
    assert migration.revision == "0002_phase3_transvoice"
    assert migration.down_revision == "0001_profiles_rls"

    executed_sql: list[str] = []
    monkeypatch.setattr(op, "execute", lambda stmt, *_a, **_kw: executed_sql.append(str(stmt)))
    migration.upgrade()
    combined = "\n".join(executed_sql)

    assert "CREATE TABLE public.user_drive_credentials" in combined
    assert "CREATE TABLE public.dub_batches" in combined
    assert "CREATE TABLE public.dub_tasks" in combined
    assert "CREATE TABLE public.dub_task_chunks" in combined
    assert "REVOKE ALL ON public.user_drive_credentials FROM public, anon, authenticated" in combined
    assert "REVOKE ALL ON public.dub_task_chunks FROM public, anon, authenticated" in combined
    assert "ENABLE ROW LEVEL SECURITY" in combined
    assert "(select auth.uid()) = user_id" in combined
    assert "REVOKE INSERT, UPDATE, DELETE ON public.dub_batches" in combined
    assert "REVOKE INSERT, UPDATE, DELETE ON public.dub_tasks" in combined
    assert "idx_dub_tasks_queue_poll" in combined
    assert "WHERE status = 'queued'" in combined
    assert "SECURITY DEFINER" in combined
    assert "SET search_path = ''" in combined
    assert "REVOKE EXECUTE ON FUNCTION public.handle_phase3_updated_at()" in combined


def test_phase3_runtime_config_validation_rejects_invalid_encryption_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db.example.supabase.co:5432/postgres")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "too-short-not-hex")

    cfg = Settings()
    try:
        validate_phase3_runtime_settings(cfg)
    except ValueError:
        return
    raise AssertionError("Expected ValueError for invalid TOKEN_ENCRYPTION_KEY in production")
