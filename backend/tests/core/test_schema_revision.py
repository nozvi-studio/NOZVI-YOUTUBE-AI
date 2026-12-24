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


@pytest.mark.parametrize(("revision", "stops"), [("0028_remove_edge_tts_default", 1), ("1001_baseline", 0)])
def test_check_is_repeated_once_the_network_returns(monkeypatch, revision, stops):
    attempts, stopped = [], []

    async def read():
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError("offline")
        return revision

    monkeypatch.setattr(database, "_read_schema_revision", read)
    monkeypatch.setattr(database, "_REVISION_RETRY_SEC", 0)
    asyncio.run(database.watch_schema_revision(lambda: stopped.append(1)))
    assert (len(attempts), len(stopped)) == (3, stops)


def test_postgres_state_mode_is_no_longer_accepted(monkeypatch):
    monkeypatch.setenv("LOCAL_STATE_MODE", "postgres")
    assert Settings().LOCAL_STATE_MODE == "sqlite"


def test_worker_stops_when_the_database_turns_out_to_be_old(monkeypatch):
    from backend.app.worker import __main__ as worker_main

    @asynccontextmanager
    async def listener():
        yield

    async def loop(*, stop_event):
        await asyncio.wait_for(stop_event.wait(), 5)

    async def old():
        return "0028_remove_edge_tts_default"

    monkeypatch.setattr(database, "_read_schema_revision", old)
    monkeypatch.setattr(worker_main, "local_listener", listener)
    monkeypatch.setattr(worker_main, "run_worker_loop", loop)
    asyncio.run(worker_main.run_single())


@pytest.mark.parametrize(("revision", "code"), [("0028_remove_edge_tts_default", 3), ("1001_baseline", 0)])
def test_launcher_can_tell_an_old_database_from_other_failures(monkeypatch, revision, code):
    from backend.app.worker import __main__ as worker_main

    async def read():
        return revision

    monkeypatch.setattr(database, "_read_schema_revision", read)
    assert worker_main.database_exit_code() == code
