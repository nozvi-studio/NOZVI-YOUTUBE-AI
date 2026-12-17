import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import httpx
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.modules.system import machine_router as api
from backend.app.core import ffmpeg_bin
from backend.app.models.worker_machine import WorkerMachine
from backend.app.worker import benchmark, machine
from backend.app.worker.local_control import app as local_app


@compiles(JSONB, "sqlite")
def _json_type(_column, _compiler, **_kwargs):
    return "JSON"


@pytest.mark.asyncio
async def test_pairing_routing_cancel_and_disconnect(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
        WorkerMachine.__table__.create(conn)

    @asynccontextmanager
    async def session():
        with Session(engine, expire_on_commit=False) as sync:
            yield SimpleNamespace(**{
                key: AsyncMock(wraps=getattr(sync, key))
                for key in ("get", "scalars", "execute", "commit")
            })

    monkeypatch.setattr(machine, "AsyncSessionLocal", session)
    users = [SimpleNamespace(id=uuid4()) for _ in range(2)]
    workers = []
    for index, user in enumerate(users):
        path = tmp_path / str(index)
        monkeypatch.setattr(machine, "identity_path", lambda: path)
        async with session() as db:
            code = (await api.issue_code(user, db))["code"]
        await machine.pair(code)
        with pytest.raises(SystemExit):
            await machine.pair(code)
        monitor = machine.MachineMonitor(tmp_path, uuid4())
        monitor.identity = UUID(path.read_text())
        await monitor.sync(True)
        workers.append(monitor)

    async def click(user, client, origin):
        async with session() as db:
            code = (await api.issue_code(user, db))["code"]
        return await client.post("/benchmark", json={"code": code}, headers={"Origin": origin})

    monkeypatch.setattr(machine, "identity_path", lambda: tmp_path / "0")
    origin = "http://localhost:5173"
    monkeypatch.setattr(machine.settings, "CORS_ORIGINS", [origin])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=local_app),
                                 base_url="http://127.0.0.1:17843") as client:
        assert (await click(users[0], client, "https://example.invalid")).status_code == 403
        assert (await click(users[1], client, origin)).status_code == 409
        # Start with no existing association for the first account.
        async with session() as db:
            row = await db.get(WorkerMachine, users[0].id)
            row.machine_id = row.name = None
            await db.commit()
        assert (await click(users[0], client, origin)).json()["status"] == "queued"
        async with session() as db:
            run_id = (await db.get(WorkerMachine, users[0].id)).run_id
        assert (await click(users[0], client, origin)).json()["status"] == "queued"
        async with session() as db:
            assert (await db.get(WorkerMachine, users[0].id)).run_id == run_id
        monkeypatch.setattr(machine, "identity_path", lambda: tmp_path / "1")
        assert (await click(users[0], client, origin)).status_code == 409
    assert not await workers[1].sync(True)
    assert await workers[0].sync(False)
    assert workers[0].task is None

    entered, stopped = asyncio.Event(), asyncio.Event()
    async def hold(*_args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()
    monkeypatch.setattr(machine, "benchmark", hold)
    assert await workers[0].sync(True)
    await entered.wait()
    async with session() as db:
        await api.cancel(users[0], db)
    assert not await workers[0].sync(True)
    assert stopped.is_set()
    async with session() as db:
        row = await db.get(WorkerMachine, users[0].id)
        assert row.status == "cancelled"
        row.last_seen = datetime.now(timezone.utc) - timedelta(minutes=1)
        with pytest.raises(HTTPException) as err:
            await api.start(users[0], db)
        assert err.value.status_code == 409
    engine.dispose()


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
async def test_update_render_config_endpoint():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
        WorkerMachine.__table__.create(conn)

    @asynccontextmanager
    async def session():
        with Session(engine, expire_on_commit=False) as sync:
            yield SimpleNamespace(**{
                key: AsyncMock(wraps=getattr(sync, key))
                for key in ("get", "scalars", "execute", "commit")
            })

    user = SimpleNamespace(id=uuid4())
    with Session(engine) as sync:
        sync.add(WorkerMachine(user_id=user.id, name="TestPC", status="idle"))
        sync.commit()

    async with session() as db:
        res = await api.update_render_config(api.RenderConfigRequest(encoder="h264_nvenc"), user, db)
        assert res == {"renderEncoder": "h264_nvenc"}
        status_payload = await api.status(user, db)
        assert status_payload["renderEncoder"] == "h264_nvenc"

        with pytest.raises(HTTPException) as err:
            await api.update_render_config(api.RenderConfigRequest(encoder="invalid_codec"), user, db)
        assert err.value.status_code == 422

    engine.dispose()
