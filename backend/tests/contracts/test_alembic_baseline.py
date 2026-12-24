import importlib.util
import io
from pathlib import Path
import re

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
import pytest

from backend.app.models import Base
from backend.app.models import job_run  # noqa: F401  (registers the table)

VERSIONS_DIR = Path(__file__).resolve().parents[2] / "alembic" / "versions"
TABLES = {
    "profiles",
    "user_drive_credentials",
    "worker_machines",
    "markets",
    "translation_glossary_terms",
    "market_global_config",
    "api_usage_logs",
    "job_runs",
    "transvoice_event_logs",
}


@pytest.fixture(scope="module")
def migration():
    path = VERSIONS_DIR / "1001_baseline.py"
    spec = importlib.util.spec_from_file_location("migration_baseline", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def sql(migration) -> str:
    """The SQL the migration sends, rendered offline (no database connection)."""
    buffer = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    with Operations.context(ctx):
        migration.upgrade()
    return re.sub(r"\s+", " ", buffer.getvalue())


def _tables(sql: str) -> dict[str, list[str]]:
    """Table name -> its column and constraint definitions."""
    tables: dict[str, list[str]] = {}
    for match in re.finditer(r"CREATE TABLE public\.(\w+) \(", sql):
        depth, items, current = 1, [], ""
        for char in sql[match.end():]:
            depth += {"(": 1, ")": -1}.get(char, 0)
            if depth == 0:
                break
            if char == "," and depth == 1:
                items.append(current.strip())
                current = ""
            else:
                current += char
        tables[match.group(1)] = [*items, current.strip()]
    return tables


def _columns(definitions: list[str]) -> dict[str, str]:
    return {
        item.split()[0]: item
        for item in definitions
        if item.split()[0] not in {"CONSTRAINT", "CHECK", "UNIQUE", "PRIMARY", "FOREIGN"}
    }


def test_baseline_is_the_only_migration(migration):
    assert [path.name for path in VERSIONS_DIR.glob("*.py")] == ["1001_baseline.py"]
    assert (migration.revision, migration.down_revision) == ("1001_baseline", None)


def test_baseline_creates_exactly_the_nine_tables(sql):
    assert set(_tables(sql)) == TABLES


@pytest.mark.parametrize("table", sorted(TABLES))
def test_baseline_columns_match_the_models(sql, table):
    created = _columns(_tables(sql)[table])
    model = Base.metadata.tables[f"public.{table}"]
    assert set(created) == {column.name for column in model.columns}
    for column in model.columns:
        required = "NOT NULL" in created[column.name] or "PRIMARY KEY" in created[column.name]
        assert required == (not column.nullable), column.name


@pytest.mark.parametrize("table", sorted(TABLES | {"alembic_version"}))
def test_every_table_is_closed_to_the_browser_key(sql, table):
    assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql
    assert f"REVOKE ALL ON public.{table} FROM public, anon, authenticated" in sql
    assert "CREATE POLICY" not in sql


def test_one_market_per_code(sql):
    definitions = " ".join(_tables(sql)["markets"])
    assert "UNIQUE (code)" in definitions
    assert "CHECK (code = upper(code))" in definitions


def test_deleting_an_account_never_deletes_team_data(sql):
    for table in ("markets", "translation_glossary_terms", "api_usage_logs"):
        owner = _columns(_tables(sql)[table])["user_id"]
        assert "REFERENCES public.profiles(id) ON DELETE RESTRICT" in owner
        (key,) = Base.metadata.tables[f"public.{table}"].c.user_id.foreign_keys
        assert key.ondelete == "RESTRICT"


def test_new_accounts_still_get_a_member_profile(sql):
    for function in ("handle_new_user", "handle_user_email_updated", "handle_updated_at"):
        body = sql.split(f"FUNCTION public.{function}()", 1)[1].split("$$;", 1)[0]
        assert "SECURITY DEFINER SET search_path = ''" in body
        assert f"REVOKE EXECUTE ON FUNCTION public.{function}() FROM public, anon, authenticated" in sql
    assert "AFTER INSERT ON auth.users" in sql
    assert "AFTER UPDATE OF email ON auth.users" in sql
    assert "BEFORE UPDATE ON public.profiles" in sql
    assert "'member', true" in sql
    assert "REFERENCES auth.users(id) ON DELETE CASCADE" in _columns(_tables(sql)["profiles"])["id"]
