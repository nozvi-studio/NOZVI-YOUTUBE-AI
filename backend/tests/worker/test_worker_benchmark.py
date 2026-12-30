import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import httpx
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.pool import StaticPool

from backend.app.modules.system import machine_router as api
from backend.app.core import ffmpeg_bin
from backend.app.core.config import settings
from backend.app.models.worker_machine import WorkerMachine
from backend.app.shared.machine_identity import local_machine_id
from backend.app.worker import benchmark, machine
from backend.app.worker.local_control import app as local_app


@compiles(JSONB, "sqlite")
def _json_type(_column, _compiler, **_kwargs):
    return "JSON"


@pytest.fixture
def machine_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
        WorkerMachine.__table__.create(conn)

    @asynccontextmanager
    async def session():
        with Session(engine, expire_on_commit=False) as sync:
            def get(*args, **kwargs):
                row = sync.get(*args, **kwargs)
                # SQLite drops the time zone that Postgres keeps.
                for name in ("pairing_until", "last_seen"):
                    if row is not None and getattr(row, name) is not None:
                        set_committed_value(row, name, getattr(row, name).replace(tzinfo=timezone.utc))
                return row

            yield SimpleNamespace(get=AsyncMock(side_effect=get), **{
                key: AsyncMock(wraps=getattr(sync, key)) for key in ("scalars", "execute", "commit")
            })

    monkeypatch.setattr(machine, "AsyncSessionLocal", session)
    yield session
    engine.dispose()


@pytest.fixture
def on_machine(monkeypatch, tmp_path):
    """Switch to another computer: each one has its own data folder."""
    def switch(name):
        monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / name))
    return switch


async def _new_code(session, user):
    async with session() as db:
        return (await api.issue_code(user, db))["code"]


async def _status(session, user):
    async with session() as db:
        return await api.status(user, db)


async def _online_worker(tmp_path):
    monitor = machine.MachineMonitor(tmp_path, uuid4())
    monitor.identity = local_machine_id()
    await monitor.sync(True)
    return monitor


@pytest.mark.asyncio
async def test_one_account_can_pair_two_machines(machine_db, on_machine, tmp_path):
    user = SimpleNamespace(id=uuid4())
    for name in ("a", "b"):
        on_machine(name)
        await machine.pair(await _new_code(machine_db, user))
        async with machine_db() as db:
            await api.update_render_config(api.RenderConfigRequest(encoder="libx264"), user, db)
    async with machine_db() as db:
        rows = (await db.scalars(select(WorkerMachine))).all()
    assert len(rows) == 2
    assert {row.user_id for row in rows} == {user.id}
    assert [row.render_encoder for row in rows] == ["libx264", "libx264"]


@pytest.mark.asyncio
async def test_status_shows_the_machine_running_the_app(machine_db, on_machine, tmp_path):
    user = SimpleNamespace(id=uuid4())
    on_machine("a")
    await machine.pair(await _new_code(machine_db, user))
    await _online_worker(tmp_path)
    assert (await _status(machine_db, user))["online"] is True
    on_machine("b")
    assert await _status(machine_db, user) == {
        "name": None, "online": False, "pairing": False, "status": "idle", "renderEncoder": None, "result": None,
    }


@pytest.mark.asyncio
async def test_two_accounts_share_one_machine(machine_db, on_machine, tmp_path):
    users = [SimpleNamespace(id=uuid4()) for _ in range(2)]
    on_machine("a")
    for user in users:
        await machine.pair(await _new_code(machine_db, user))
    await _online_worker(tmp_path)
    async with machine_db() as db:
        assert (await db.get(WorkerMachine, local_machine_id())).user_id == users[1].id
    first, second = [await _status(machine_db, user) for user in users]
    assert first == second
    assert first["online"] is True


@pytest.mark.asyncio
async def test_a_code_for_another_machine_is_refused(machine_db, on_machine):
    user = SimpleNamespace(id=uuid4())
    on_machine("a")
    code = await _new_code(machine_db, user)
    on_machine("b")
    with pytest.raises(machine.PairingError, match="máy khác"):
        await machine.accept_code(code)
    on_machine("a")
    assert await machine.accept_code(code) == "idle"


@pytest.mark.asyncio
async def test_benchmark_request_cancel_and_disconnect(machine_db, on_machine, tmp_path, monkeypatch):
    user = SimpleNamespace(id=uuid4())
    on_machine("a")
    code = await _new_code(machine_db, user)
    await machine.pair(code)
    with pytest.raises(SystemExit):
        await machine.pair(code)
    worker = await _online_worker(tmp_path)

    async def click(client, origin):
        code = await _new_code(machine_db, user)
        return await client.post("/benchmark", json={"code": code}, headers={"Origin": origin})

    async def row():
        async with machine_db() as db:
            return await db.get(WorkerMachine, local_machine_id())

    origin = "http://localhost:5173"
    monkeypatch.setattr(settings, "CORS_ORIGINS", [origin])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=local_app),
                                 base_url="http://127.0.0.1:17843") as client:
        assert (await click(client, "https://example.invalid")).status_code == 403
        assert (await click(client, origin)).json()["status"] == "queued"
        run_id = (await row()).run_id
        # A second click keeps the run that is already waiting.
        assert (await click(client, origin)).json()["status"] == "queued"
        assert (await row()).run_id == run_id
    assert await worker.sync(False)
    assert worker.task is None

    entered, stopped = asyncio.Event(), asyncio.Event()
    async def hold(*_args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()
    monkeypatch.setattr(machine, "benchmark", hold)
    assert await worker.sync(True)
    await entered.wait()
    async with machine_db() as db:
        await api.cancel(user, db)
    assert not await worker.sync(True)
    assert stopped.is_set()
    async with machine_db() as db:
        current = await db.get(WorkerMachine, local_machine_id())
        assert current.status == "cancelled"
        current.last_seen = datetime.now(timezone.utc) - timedelta(minutes=1)
        with pytest.raises(HTTPException) as err:
            await api.start(user, db)
        assert err.value.status_code == 409


@pytest.mark.asyncio
async def test_missing_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "command", AsyncMock(side_effect=FileNotFoundError()))
    result = await benchmark.benchmark(tmp_path, AsyncMock())
    assert "ffmpeg" in result["error"]
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_cancel_reclaims_scratch(tmp_path, monkeypatch):
    working = asyncio.Event()
    async def fake_command(*args, **kwargs):
        if Path(str(args[0])).stem.lower() in ("ffmpeg", "ffprobe"):
            return "7.32" if "-show_entries" in args else "version"
        working.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(benchmark, "command", fake_command)
    job = asyncio.create_task(benchmark.benchmark(tmp_path, AsyncMock()))
    await working.wait()
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert not list(tmp_path.iterdir())


def test_capacity_and_smallest_near_peak_level():
    rows = [{"count": i, "speed": v} for i, v in enumerate([1, 2, 2.95, 3], 1)]
    assert benchmark.summarize(rows) == {"highest": 4, "atLeast": True, "recommended": 3}


def test_ffmpeg_bin_priority_resolution(tmp_path, monkeypatch):
    project_dir = tmp_path / "tools" / "ffmpeg"
    project_dir.mkdir(parents=True)
    env_bin = tmp_path / "custom" / "ffmpeg.exe"
    env_bin.parent.mkdir(parents=True)
    env_bin.write_bytes(b"env")

    monkeypatch.setattr(ffmpeg_bin.settings, "FFMPEG_DIR", str(project_dir))
    monkeypatch.setattr(ffmpeg_bin.settings, "FFMPEG_PATH", "")
    assert ffmpeg_bin.resolve_ffmpeg_bin() == "ffmpeg"
    assert ffmpeg_bin.get_ffmpeg_source() == "path"

    local_bin = project_dir / ("ffmpeg.exe" if ffmpeg_bin.os.name == "nt" else "ffmpeg")
    local_bin.write_bytes(b"project")
    assert Path(ffmpeg_bin.resolve_ffmpeg_bin()) == local_bin.resolve()
    assert ffmpeg_bin.get_ffmpeg_source() == "project"

    monkeypatch.setattr(ffmpeg_bin.settings, "FFMPEG_PATH", str(env_bin))
    assert Path(ffmpeg_bin.resolve_ffmpeg_bin()) == env_bin.resolve()
    assert ffmpeg_bin.get_ffmpeg_source() == "env"


@pytest.mark.asyncio
async def test_benchmark_compares_render_encoders_and_picks_fastest(tmp_path, monkeypatch):
    async def fake_command(*args, **kwargs):
        _ = kwargs
        tool = Path(str(args[0])).stem.lower()
        if tool == "ffprobe":
            return "7.32" if "-show_entries" in args else "ffprobe version 9.1"
        if tool == "ffmpeg":
            return "ffmpeg version 9.1"
        # benchmark_asr subprocess
        return "2.0"

    async def fake_probe(encoder, _folder):
        return encoder in ("h264_nvenc", "h264_qsv")

    async def fake_render_level(_folder, count, encoder="libx264"):
        # Make h264_qsv fastest (0.5s), h264_nvenc second (1.0s), libx264 slowest (2.0s)
        base = {"h264_qsv": 0.5, "h264_nvenc": 1.0, "libx264": 2.0}[encoder]
        return base * count * 0.8 if count > 1 else base

    monkeypatch.setattr(benchmark, "command", fake_command)
    monkeypatch.setattr(benchmark, "probe_render_encoder", fake_probe)
    monkeypatch.setattr(benchmark, "render_level", fake_render_level)

    result = await benchmark.benchmark(tmp_path, AsyncMock())
    assert result["recommendedRender"]["encoder"] == "h264_qsv"
    assert result["recommendedRender"]["label"] == "Intel Quick Sync"
    assert "Intel Quick Sync" in result["render"]

    by_enc = {row["encoder"]: row for row in result["renderEncoders"]}
    assert by_enc["h264_amf"]["available"] is False
    assert by_enc["h264_qsv"]["available"] is True
    assert by_enc["h264_qsv"]["selected"] is True
    assert by_enc["h264_nvenc"]["available"] is True
    assert by_enc["h264_nvenc"]["selected"] is False
    assert by_enc["libx264"]["available"] is True
    assert by_enc["libx264"]["selected"] is False
    assert len(result["tests"]["render"]["levels"]) == 4


@pytest.mark.asyncio
async def test_update_render_config_endpoint(machine_db):
    user = SimpleNamespace(id=uuid4())
    async with machine_db() as db:
        with pytest.raises(HTTPException) as err:
            await api.update_render_config(api.RenderConfigRequest(encoder="libx264"), user, db)
        assert err.value.status_code == 404
    await _new_code(machine_db, user)

    async with machine_db() as db:
        res = await api.update_render_config(api.RenderConfigRequest(encoder="h264_nvenc"), user, db)
        assert res == {"renderEncoder": "h264_nvenc"}
        status_payload = await api.status(user, db)
        assert status_payload["renderEncoder"] == "h264_nvenc"

        with pytest.raises(HTTPException) as err:
            await api.update_render_config(api.RenderConfigRequest(encoder="invalid_codec"), user, db)
        assert err.value.status_code == 422


@pytest.mark.asyncio
async def test_a_machine_nobody_checked_rarely_asks_the_cloud(machine_db, on_machine, tmp_path, monkeypatch):
    """Every machine has an id now, but only a checked one has something to follow."""
    monkeypatch.setattr(machine.MachineMonitor, "recheck", False, raising=False)
    on_machine("a")
    local_machine_id(create=True)
    monitor = machine.MachineMonitor(tmp_path, uuid4())
    now = asyncio.get_running_loop().time()
    assert await monitor.poll(True) is False
    assert monitor.next_poll - now >= 29

    # Asking for the first check is noticed at once, not half a minute later.
    await machine.accept_code(await _new_code(machine_db, SimpleNamespace(id=uuid4())))
    await monitor.poll(True)
    async with machine_db() as db:
        assert (await db.get(WorkerMachine, local_machine_id())).process_id == monitor.process_id
    assert monitor.next_poll - asyncio.get_running_loop().time() < 3


@pytest.mark.asyncio
async def test_a_cloud_that_does_not_answer_does_not_hold_up_jobs(on_machine, tmp_path, monkeypatch):
    monkeypatch.setattr(machine.MachineMonitor, "recheck", False, raising=False)
    monkeypatch.setattr(machine, "SYNC_TIMEOUT_SEC", 0.05, raising=False)
    on_machine("a")
    local_machine_id(create=True)
    monitor = machine.MachineMonitor(tmp_path, uuid4())

    async def no_answer(idle):
        await asyncio.sleep(60)

    monitor.sync = no_answer
    assert await asyncio.wait_for(monitor.poll(True), 5) is False
    # The next jobs are not held up either.
    assert monitor.next_poll - asyncio.get_running_loop().time() >= 29
