import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest

from backend.alembic.env import include_object
from backend.app.core.config import Settings, validate_runtime_settings
from backend.app.models.profile import Profile

MIGRATION_0001_PATH = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0001_create_public_profiles_and_rls.py"
)


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("migration_0001", MIGRATION_0001_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_alembic_include_object_manages_only_public_schema():
    public_table = SimpleNamespace(schema="public", name="profiles")
    default_schema_table = SimpleNamespace(schema=None, name="alembic_version")
    auth_table = SimpleNamespace(schema="auth", name="users")
    storage_table = SimpleNamespace(schema="storage", name="objects")
    realtime_table = SimpleNamespace(schema="realtime", name="messages")
    extensions_table = SimpleNamespace(schema="extensions", name="pg_stat_statements")

    assert include_object(public_table, "profiles", "table", True, None) is True
    assert include_object(default_schema_table, "alembic_version", "table", True, None) is True
    assert include_object(auth_table, "users", "table", True, None) is False
    assert include_object(storage_table, "objects", "table", True, None) is False
    assert include_object(realtime_table, "messages", "table", True, None) is False
    assert include_object(extensions_table, "pg_stat_statements", "table", True, None) is False


def test_profile_orm_model_matches_contract_without_avatar_url():
    column_names = set(Profile.__table__.columns.keys())
    expected_columns = {
        "id",
        "email",
        "full_name",
        "role",
        "asr_provider",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert column_names == expected_columns
    assert "avatar_url" not in column_names
    assert "hardware_mode" not in column_names  # dropped by migration 0029_drop_dead_tables
    assert Profile.__table__.schema == "public"


def test_initial_migration_enforces_read_only_rls_and_hardened_triggers(
    monkeypatch: pytest.MonkeyPatch,
):
    source = MIGRATION_0001_PATH.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FOR SELECT" in source
    assert "REVOKE INSERT, UPDATE, DELETE ON public.profiles" in source
    assert "FOR UPDATE" not in source
    assert "SECURITY DEFINER" in source
    assert "SET search_path = ''" in source
    assert "REVOKE EXECUTE ON FUNCTION" in source
    assert "NOT VALID" in source
    assert "VALIDATE CONSTRAINT" in source
    assert "ON CONFLICT (id) DO NOTHING" in source

    migration_mod = _load_migration_module()
    executed_sql: list[str] = []

    import alembic.op as alembic_op

    monkeypatch.setattr(alembic_op, "execute", lambda sql, *a, **kw: executed_sql.append(str(sql)), raising=False)
    migration_mod.upgrade()
    assert len(executed_sql) > 0


def test_config_fail_fast_rejects_missing_database_url_in_production(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    prod_settings = Settings()

    with pytest.raises(ValueError):
        validate_runtime_settings(prod_settings, check_migration_port=True)

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:pw@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres",
    )
    pooler_6543_settings = Settings()
    with pytest.raises(ValueError):
        validate_runtime_settings(pooler_6543_settings, check_migration_port=True)
