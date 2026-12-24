"""The app must not run against the team's previous database."""

import asyncio
import importlib.util
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.core import database
from backend.app.core.config import Settings

OLD_DATABASE = "Máy này đang kết nối cơ sở dữ liệu cũ. Hãy cập nhật file cấu hình theo hướng dẫn."


def _connected_to(monkeypatch, revision, *, table_exists=True):
    @asynccontextmanager
    async def session():
        async def scalar(stmt):
            if "to_regclass" in str(stmt):
                return "alembic_version" if table_exists else None
            return revision

        yield SimpleNamespace(scalar=scalar)

    monkeypatch.setattr(database, "AsyncSessionLocal", session)


def test_constant_matches_the_baseline_migration():
    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "1001_baseline.py"
    spec = importlib.util.spec_from_file_location("baseline_revision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert database.BASELINE_REVISION == module.revision


@pytest.mark.parametrize(
    ("revision", "table_exists"),
    [("0028_remove_edge_tts_default", True), ("0029_drop_dead_tables", True), (None, True), (None, False)],
)
def test_old_or_empty_database_is_refused(monkeypatch, revision, table_exists):
    _connected_to(monkeypatch, revision, table_exists=table_exists)
    with pytest.raises(RuntimeError) as err:
        asyncio.run(database.ensure_schema_revision())
    assert str(err.value) == OLD_DATABASE


@pytest.mark.parametrize("revision", ["1001_baseline", "1002_a_later_change"])
def test_current_and_later_databases_are_accepted(monkeypatch, revision):
    _connected_to(monkeypatch, revision)
    asyncio.run(database.ensure_schema_revision())


@pytest.mark.parametrize("hangs", [False, True])
def test_no_network_does_not_block_startup(monkeypatch, caplog, hangs):
    @asynccontextmanager
    async def session():
        if hangs:
            await asyncio.sleep(60)
        raise OSError("secret-host.example unreachable")
        yield

    monkeypatch.setattr(database, "AsyncSessionLocal", session)
    monkeypatch.setattr(database, "_REVISION_CHECK_TIMEOUT_SEC", 0.05)
    asyncio.run(database.ensure_schema_revision())
    assert "schema_check_skipped" in caplog.text
    assert "secret-host" not in caplog.text


def test_postgres_state_mode_is_no_longer_accepted(monkeypatch):
    monkeypatch.setenv("LOCAL_STATE_MODE", "postgres")
    assert Settings().LOCAL_STATE_MODE == "sqlite"
