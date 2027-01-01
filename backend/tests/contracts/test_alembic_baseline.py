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


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"migration_{name}", VERSIONS_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _render(migration) -> str:
    """The SQL a migration sends, rendered offline (no database connection)."""
    buffer = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    with Operations.context(ctx):
        migration.upgrade()
    return re.sub(r"\s+", " ", buffer.getvalue())


@pytest.fixture(scope="module")
def migration():
    return _load("1001_baseline")


@pytest.fixture(scope="module")
def sql(migration) -> str:
    return _render(migration)


@pytest.fixture(scope="module")
def later_sql() -> str:
    """The SQL of every migration after the baseline."""
    names = sorted(path.stem for path in VERSIONS_DIR.glob("*.py"))[1:]
    return " ".join(_render(_load(name)) for name in names)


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


def test_the_migrations_form_one_line():
    names = sorted(path.stem for path in VERSIONS_DIR.glob("*.py"))
    assert names == ["1001_baseline", "1002_market_access", "1003_activity_log", "1004_sheet_events"]
    modules = [_load(name) for name in names]
    assert [module.revision for module in modules] == names
    assert [module.down_revision for module in modules] == [None, *names[:-1]]


def test_baseline_creates_exactly_the_nine_tables(sql):
    assert set(_tables(sql)) == TABLES


@pytest.mark.parametrize("table", sorted(TABLES | {"user_activity"}))
def test_columns_match_the_models(sql, later_sql, table):
    added = re.findall(rf"ALTER TABLE public\.{table} ADD COLUMN ([^;]+);", later_sql)
    created = _columns([*_tables(sql + later_sql)[table], *added])
    model = Base.metadata.tables[f"public.{table}"]
    assert set(created) == {column.name for column in model.columns}
    for column in model.columns:
        required = "NOT NULL" in created[column.name] or "PRIMARY KEY" in created[column.name]
        assert required == (not column.nullable), column.name


@pytest.mark.parametrize("table", sorted(TABLES | {"alembic_version", "user_activity"}))
def test_every_table_is_closed_to_the_browser_key(sql, later_sql, table):
    sql += later_sql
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


def test_the_upgrade_gives_up_instead_of_blocking_everyone(later_sql):
    """Waiting for a table that is in use would hold up every signed-in request behind it."""
    assert later_sql.index("SET LOCAL lock_timeout = '5s'") < later_sql.index("ALTER TABLE")


def test_existing_members_keep_every_market(later_sql):
    """Nobody may be stopped by the upgrade itself; accounts added later start with none."""
    assert "ADD COLUMN allowed_market_ids jsonb NOT NULL DEFAULT '[]'::jsonb" in later_sql
    update = later_sql.split("UPDATE public.profiles", 1)[1].split(";", 1)[0]
    assert "jsonb_agg(id::text)" in update
    assert "FROM public.markets" in update
    assert "WHERE role = 'member'" in update


def test_the_sheet_function_gets_only_the_columns_it_uses(later_sql):
    """Roles, emails and every other table stay out of reach of the function's key."""
    grants: dict[tuple[str, str], list[str]] = {}
    for action, columns, table in re.findall(
        r"GRANT (\w+) \(([^)]+)\) ON public\.(\w+) TO service_role", later_sql
    ):
        grants.setdefault((action, table), []).extend(re.split(r",\s*", columns))
    assert {key: sorted(columns) for key, columns in grants.items()} == {
        ("SELECT", "profiles"): sorted(
            ["id", "email", "full_name", "role", "is_active", "allowed_market_ids", "created_at"]
        ),
        ("UPDATE", "profiles"): sorted(["full_name", "is_active", "allowed_market_ids"]),
        ("SELECT", "markets"): sorted(["id", "code", "name", "target_language", "is_active"]),
        ("UPDATE", "markets"): sorted(["is_active", "updated_at"]),
        ("SELECT", "user_activity"): sorted(["user_id", "machine_id", "machine_name", "signed_in", "last_seen_at"]),
        # No cost and no error text.
        ("SELECT", "job_runs"): sorted(
            ["id", "user_id", "actor_email", "machine_name", "video_name", "market_codes", "current_stage", "status",
             "progress_pct", "started_at", "updated_at", "finished_at"]
        ),
        ("SELECT", "transvoice_event_logs"): sorted(
            ["id", "task_id", "event_type", "actor_id", "message", "metadata", "created_at"]
        ),
        # New events only: none can be changed or deleted.
        ("INSERT", "transvoice_event_logs"): sorted(["actor_id", "event_type", "message", "metadata"]),
    }
    assert later_sql.count("GRANT") == 10


def test_the_sheet_function_can_only_read_activity(later_sql):
    """Supabase may grant new tables to its own roles by default."""
    assert "REVOKE ALL ON public.user_activity FROM service_role" in later_sql


def test_deleting_an_account_removes_its_machines(later_sql):
    owner = _columns(_tables(later_sql)["user_activity"])["user_id"]
    assert "REFERENCES public.profiles(id) ON DELETE CASCADE" in owner
