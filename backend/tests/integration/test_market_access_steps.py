"""What a member can start on a video that holds a market they were not granted.

One finished video with two markets, KR (granted) and JP (not granted), on a temporary database.
"""

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.profile import Profile
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import transvoice_logs, transvoice_service
from backend.app.modules.translation import srt_jobs, srt_translator
from backend.app.shared import sse_hub

REFUSED = "Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên."
API = "/api/v1"


def _market(code):
    return Market(
        id=uuid4(), user_id=uuid4(), code=code, name=code, target_language=code, lang_notes="", previous_ids=[],
        chars_per_second=8.0, tts_speaking_rate=1.0, is_active=True, updated_at=datetime.now(timezone.utc),
    )


class _CloudDb:
    def __init__(self, markets):
        self.markets = markets

    async def get(self, model, key, **_kwargs):
        return next((m for m in self.markets if m.id == key), None) if model is Market else None

    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.markets))


class _Case:
    def __init__(self, factory, http, kr, jp, th):
        self.factory, self.http, self.kr, self.jp, self.th = factory, http, kr, jp, th
        self.task_id = uuid4()
        self.translated = []

    def sign_in(self, *granted, role="member"):
        profile = Profile(
            id=uuid4(), email="a@nozvi.test", role=role, is_active=True, allowed_market_ids=[str(m.id) for m in granted]
        )
        app.dependency_overrides[get_current_profile] = lambda: profile

    async def send(self, method, path, **kwargs):
        return await self.http.request(method, f"{API}{path}", **kwargs)

    async def task(self):
        async with self.factory() as db:
            return await db.get(DubTask, self.task_id)

    async def set_task(self, **values):
        async with self.factory() as db:
            row = await db.get(DubTask, self.task_id)
            for name, value in values.items():
                setattr(row, name, value)
            await db.commit()

    async def rendered(self):
        async with self.factory() as db:
            jobs = [await db.get(RenderJob, (self.task_id, m.id)) for m in (self.kr, self.jp)]
            return [job.market_id for job in jobs if job]


@pytest_asyncio.fixture
async def case(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    (data_dir / "phim").mkdir(parents=True)
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setattr(config_module.settings, "ANTHROPIC_API_KEY", "test-key")

    engine = local_db.create_sqlite_local_engine(tmp_path / "local.db")
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.execute(text(ddl))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    markets = [_market(code) for code in ("KR", "JP", "TH")]

    async def nothing(*_args, **_kwargs):
        return None

    async def local():
        async with factory() as db:
            yield db

    monkeypatch.setattr(sse_hub, "emit_pg_notify", nothing)
    monkeypatch.setattr(transvoice_logs, "safe_record_event_log", nothing)
    monkeypatch.setattr(local_db, "LocalAsyncSessionLocal", factory)
    app.dependency_overrides[local_db.get_local_db] = local
    app.dependency_overrides[get_db] = lambda: _CloudDb(markets)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        made = _Case(factory, http, *markets)

        async def translate(_task_id, market_ids, **_kwargs):
            made.translated.extend(market_ids)

        monkeypatch.setattr(srt_translator, "run_task_translations_for_markets", translate)
        ids = [str(made.kr.id), str(made.jp.id)]
        async with factory() as db:
            batch_id = uuid4()
            db.add(DubBatch(id=batch_id, user_id=uuid4(), total_files=1, output_mode="per_video", status="completed"))
            await db.flush()
            db.add(DubTask(
                id=made.task_id, batch_id=batch_id, user_id=uuid4(), file_name="phim.mp4", file_size=10,
                source_type="upload", target_output_folder_id="phim", resolved_output_folder_id="phim",
                status="completed", progress_pct=100, pipeline_steps=["srt", "translate"],
                target_market_id=made.kr.id, target_market_ids=ids,
                market_translations={mid: {"status": "completed", "progressPct": 100} for mid in ids},
            ))
            await db.flush()
            for market in (made.kr, made.jp):
                db.add(Narration(
                    task_id=made.task_id, market_id=market.id, volume="local", version=1, state="ready",
                    draft={"mode": "x", "lines": [{"text": "a", "start": 0, "end": 900, "speaker": 1}]},
                ))
            await db.commit()
        made.sign_in(made.kr)
        yield made
    for dependency in (local_db.get_local_db, get_db, get_current_profile):
        app.dependency_overrides.pop(dependency, None)
    await engine.dispose()


def _market_actions(case, market):
    tts = f"/tts/{case.task_id}/{market.id}"
    render = f"/render/tasks/{case.task_id}/markets/{market.id}"
    file = {"fileId": "1AbCdEfGhIjKlMnOpQrStUvWx", "fileName": "a.mp4", "fileSize": 10}
    return {
        "translate": ("POST", f"/transvoice/tasks/{case.task_id}/translate", {"marketIds": [str(market.id)]}),
        "translate one": ("POST", f"/transvoice/tasks/{case.task_id}/translate", {"marketId": str(market.id)}),
        "drive": ("POST", "/transvoice/batches/drive", {"files": [{**file, "targetMarketIds": [str(market.id)]}]}),
        "drive one": ("POST", "/transvoice/batches/drive", {"files": [{**file, "targetMarketId": str(market.id)}]}),
        "upload": (
            "POST", "/transvoice/batches/upload/init",
            {"files": [{"clientFileId": "c1", "fileName": "a.mp4", "fileSize": 10, "targetMarketIds": [str(market.id)]}]},
        ),
        "voice": ("PUT", f"{tts}/voice", {"version": 99, "speaker": 1, "voice": "male"}),
        "prepare": ("POST", f"{tts}/prepare?version=99", None),
        "save": ("PUT", tts, {"version": 99, "lines": [], "voices": {}}),
        "generate": ("POST", f"{tts}/generate", None),
        "render": ("POST", render, None),
        "reset render": ("DELETE", render, None),
    }


ACTIONS = [
    "translate", "translate one", "drive", "drive one", "upload", "voice", "prepare", "save", "generate", "render",
    "reset render",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ACTIONS)
async def test_work_on_a_market_starts_only_with_a_grant(case, monkeypatch, name):
    async def created(*_args, **_kwargs):
        raise RuntimeError("reached")

    monkeypatch.setattr(transvoice_service, "create_drive_batch", created)
    monkeypatch.setattr(transvoice_service, "init_local_upload_batch", created)

    async def outcome(market):
        method, path, body = _market_actions(case, market)[name]
        try:
            response = await case.send(method, path, json=body)
        except RuntimeError as err:
            return str(err)
        assert response.status_code != 422 or name == "generate", response.text
        return response.json().get("detail") if response.status_code == 403 else "reached"

    assert await outcome(case.jp) == REFUSED
    assert await outcome(case.kr) == "reached"
    case.sign_in(role="admin")
    assert await outcome(case.jp) == "reached"


@pytest.mark.asyncio
async def test_viewing_and_stopping_need_no_grant(case):
    tts, render = f"/tts/{case.task_id}", f"/render/tasks/{case.task_id}"
    for method, path in [
        ("GET", f"{tts}/{case.jp.id}"),
        ("POST", f"{tts}/cancel?market_id={case.jp.id}"),
        ("POST", f"{render}/cancel?market_id={case.jp.id}"),
        ("POST", f"/transvoice/tasks/{case.task_id}/translate/cancel"),
    ]:
        response = await case.send(method, path)
        assert response.status_code == 200, (path, response.text)
    for path in (f"{render}/markets/{case.jp.id}/download", f"{tts}/{case.jp.id}/audio"):
        assert (await case.send("GET", path)).status_code != 403, path


@pytest.mark.asyncio
async def test_translating_a_video_runs_only_the_granted_markets(case):
    path = f"/transvoice/tasks/{case.task_id}/translate"
    assert (await case.send("POST", path)).status_code == 200
    assert case.translated == [case.kr.id]
    task = await case.task()
    assert task.target_market_ids == [str(case.kr.id), str(case.jp.id)]
    assert task.market_translations[str(case.jp.id)]["status"] == "completed"

    case.sign_in()
    refused = await case.send("POST", path)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)


@pytest.mark.asyncio
async def test_rendering_a_video_runs_only_the_granted_markets(case):
    path = f"/render/tasks/{case.task_id}/batch"
    case.sign_in()
    refused = await case.send("POST", path)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)
    case.sign_in(case.kr)
    assert (await case.send("POST", path)).status_code == 200
    assert await case.rendered() == [case.kr.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("chosen", [[], ["kr"], ["kr", "jp"], ["kr", "th"]])
async def test_changing_the_markets_of_a_video_keeps_the_ones_not_granted(case, chosen):
    case.sign_in(case.kr, case.th)
    entry = {"status": "translating", "progressPct": 40}
    before = await case.task()
    await case.set_task(market_translations={**before.market_translations, str(case.jp.id): entry})

    ids = [str(getattr(case, code).id) for code in chosen]
    response = await case.send("PATCH", f"/transvoice/tasks/{case.task_id}", json={"targetMarketIds": ids})
    assert response.status_code == 200, response.text

    task = await case.task()
    assert set(task.target_market_ids) == {*ids, str(case.jp.id)}
    assert len(task.target_market_ids) == len(set(task.target_market_ids))
    assert task.market_translations[str(case.jp.id)] == entry


@pytest.mark.asyncio
async def test_the_single_market_field_keeps_them_too(case):
    for value in (None, str(case.kr.id)):
        response = await case.send("PATCH", f"/transvoice/tasks/{case.task_id}", json={"targetMarketId": value})
        assert response.status_code == 200, response.text
        assert str(case.jp.id) in (await case.task()).target_market_ids


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["targetMarketIds", "targetMarketId"])
async def test_a_market_not_granted_cannot_be_added(case, field):
    value = str(case.th.id)
    body = {field: [str(case.kr.id), value] if field == "targetMarketIds" else value, "fileName": "ten moi.mp4"}
    refused = await case.send("PATCH", f"/transvoice/tasks/{case.task_id}", json=body)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)
    # Refused before anything changed, the folder on disk included.
    assert (await case.task()).file_name == "phim.mp4"
    assert (Path(config_module.settings.MEDIA_DATA_DIR) / "phim").is_dir()


@pytest.mark.asyncio
async def test_an_admin_can_take_any_market_off(case):
    case.sign_in(role="admin")
    body = {"targetMarketIds": [str(case.kr.id)]}
    assert (await case.send("PATCH", f"/transvoice/tasks/{case.task_id}", json=body)).status_code == 200
    assert (await case.task()).target_market_ids == [str(case.kr.id)]


@pytest.mark.asyncio
async def test_an_srt_file_is_translated_only_to_granted_markets(case, monkeypatch):
    async def markets(_db):
        return [case.kr, case.jp]

    monkeypatch.setattr(srt_jobs, "_load_markets", markets)
    monkeypatch.setattr(srt_jobs, "start_markets", lambda *_args, **_kwargs: None)
    content = "1\n00:00:01,000 --> 00:00:02,000\n你好\n".encode()
    created = await case.send("POST", "/srt-jobs", files={"files": ("a.srt", content, "application/x-subrip")})
    path = f"/srt-jobs/{created.json()['jobs'][0]['id']}/translate"

    both = await case.send("POST", path, json={"marketIds": [str(case.kr.id), str(case.jp.id)]})
    assert (both.status_code, both.json()["detail"]) == (403, REFUSED)
    assert (await case.send("POST", path, json={"marketIds": [str(case.kr.id)]})).status_code == 202
