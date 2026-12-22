import importlib.util
import io
from pathlib import Path
import re

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

VERSIONS_DIR = Path(__file__).resolve().parents[2] / "alembic" / "versions"
MIGRATION_PATH = VERSIONS_DIR / "0029_drop_dead_tables.py"


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("migration_0029", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _render_sql(fn) -> str:
    """Run a migration function in offline mode and return the emitted SQL (no DB connection)."""
    buffer = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": buffer},
    )
    with Operations.context(ctx):
        fn()
    return re.sub(r"\s+", " ", buffer.getvalue()).lower()


def test_0029_follows_0028_and_is_the_only_head():
    module = _load_migration_module()
    assert module.revision == "0029_drop_dead_tables"
    assert module.down_revision == "0028_remove_edge_tts_default"

    parents = []
    for path in VERSIONS_DIR.glob("*.py"):
        match = re.search(r'^down_revision\s*=\s*"([^"]+)"', path.read_text(encoding="utf-8"), re.M)
        if match:
            parents.append(match.group(1))
    assert parents.count("0028_remove_edge_tts_default") == 1
    assert "0029_drop_dead_tables" not in parents


def test_0029_upgrade_drops_dead_objects_in_safe_order():
    sql = _render_sql(_load_migration_module().upgrade)

    # Fail fast instead of queueing every login behind the ACCESS EXCLUSIVE lock on profiles.
    assert sql.find("set local lock_timeout") == sql.find("set local")
    assert 0 <= sql.find("set local lock_timeout") < sql.find("alter table public.profiles")

    steps = [
        "drop column if exists video_id",
        "drop table if exists public.transvoice_upload_sessions",
        "drop table if exists public.transvoice_videos",
        "drop constraint if exists ck_profiles_hardware_mode",
        "drop column if exists hardware_mode",
    ]
    positions = [sql.find(step) for step in steps]
    assert all(pos >= 0 for pos in positions), dict(zip(steps, positions))
    assert positions == sorted(positions)


def test_0029_downgrade_restores_structure():
    sql = _render_sql(_load_migration_module().downgrade)

    for fragment in (
        "create table public.transvoice_videos",
        "create table public.transvoice_upload_sessions",
        "add column video_id",
        "add column hardware_mode",
        "default 'balanced'",
        "ck_profiles_hardware_mode",
    ):
        assert fragment in sql, fragment
    assert sql.find("create table public.transvoice_videos") < sql.find(
        "create table public.transvoice_upload_sessions"
    )
    # Recreated tables must not be exposed to the anon/authenticated API roles.
    for table in ("transvoice_videos", "transvoice_upload_sessions"):
        assert f"alter table public.{table} enable row level security" in sql, table
        assert f"revoke all on public.{table} from public, anon, authenticated" in sql, table
    for fragment in (
        "upload_status text not null default 'uploading'",
        "srt_status text not null default 'pending'",
        "uploaded_chunks jsonb not null default '[]'::jsonb",
        "ck_transvoice_videos_source_type",
        "ck_transvoice_upload_sessions_status",
    ):
        assert fragment in sql, fragment
    assert sql.find("create table public.transvoice_videos") < sql.find("add column video_id")
