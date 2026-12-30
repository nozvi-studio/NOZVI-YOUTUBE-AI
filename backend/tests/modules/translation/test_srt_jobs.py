import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market
from backend.app.models.srt_job import SrtJob, SrtJobMarket
from backend.app.main import create_app
from backend.app.modules.translation import srt_jobs, srt_jobs_router
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue, parse_srt_cues

CUES = [
    SrtCue(1, "00:00:01,000", "00:00:02,000", "你好"),
    SrtCue(2, "00:00:03,000", "00:00:04,000", "啊"),
    SrtCue(3, "00:00:05,000", "00:00:06,000", "再见"),
]


def _market(code):
    return Market(
        id=uuid4(), user_id=uuid4(), code=code, name=f"Name {code}", target_language=code, lang_notes="",
        chars_per_second=8.0, tts_speaking_rate=1.0, is_active=True, previous_ids=[],
        updated_at=datetime.now(timezone.utc),
    )


class _Case:
    def __init__(self, factory, data_dir, markets):
        self.factory, self.data_dir, self.markets = factory, data_dir, markets
        self.user_id = uuid4()
        self.translate = self._default_translate
        self.usage = []
        self.events = []
        self.logs = []
        self.names = []  # What the AI finds, or an error.
        self.reads = 0
        self.blocks = []

    async def _default_translate(self, market, _progress, _should_pause):
        return [f"{market.code}-{cue.text}" for cue in CUES]

    async def add(self, *markets):
        async with self.factory() as db:
            job = await srt_jobs.create_job(db, user_id=self.user_id, file_name="phim.srt", cues=CUES)
            ids = await srt_jobs.queue_markets(db, job, markets)
        return job, ids

    async def run(self, job, ids):
        await srt_jobs.run_markets(job.id, ids, actor_user_id=self.user_id)

    async def cancel(self, job):
        async with self.factory() as db:
            await srt_jobs.cancel(db, job)

    async def states(self, job):
        async with self.factory() as db:
            rows = next((rows for item, rows in await srt_jobs.list_jobs(db) if item.id == job.id), [])
        return {row.market_code: (row.status, row.progress_pct) for row in rows}

    def output(self, job, code):
        return parse_srt_cues(srt_jobs.translated_path(job, code).read_text(encoding="utf-8"))


@pytest_asyncio.fixture
async def case(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
    engine = local_db.create_sqlite_local_engine(tmp_path / "local.db")
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.execute(text(ddl))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    env = _Case(factory, data_dir, [_market(c) for c in ("KR", "VN", "PH", "ID", "TH")])

    async def load_setup(market_id):
        market = next((m for m in env.markets if m.id == market_id), None)
        return market, "prompt", []

    async def fake_translate(_text, cues, *, job_id, market, on_progress, should_pause, data_dir, characters_block, **_kwargs):
        env.blocks.append(characters_block)
        cache = data_dir / ".translation-cache" / str(job_id) / str(market.id)
        (cache / "hash").mkdir(parents=True, exist_ok=True)
        texts = await env.translate(market, on_progress, should_pause)
        result = SimpleNamespace(
            cues=[SrtCue(c.index, c.start, c.end, t) for c, t in zip(cues, texts)], cost_usd=0.01, provider_usage=[],
        )
        return SimpleNamespace(result=result, glossary_count=0, cache_root=cache)

    async def record_usage(_db, _result, **values):
        env.usage.append(values)

    async def read_names(_cues, *, chain, should_stop, **_kwargs):
        env.reads += 1
        if await should_stop():
            raise TranslationPausedError("paused")
        if isinstance(env.names, Exception):
            raise env.names
        if env.names:
            chain.spent.append(SimpleNamespace(cost_usd=0.5))
        return env.names

    def chain(_providers):
        spent = []
        return SimpleNamespace(spent=spent, usage_breakdown=lambda: spent)

    async def no_glossary(*_args):
        return []

    async def all_markets(_db):
        return env.markets

    async def no_log(*_args, **_kwargs):
        return None

    async def record_log(_db, *, event_type, message, **values):
        env.logs.append((event_type, message, values))

    async def capture(_db, payload, *_args):
        env.events.append(payload)

    @asynccontextmanager
    async def cloud():
        yield SimpleNamespace(commit=no_log)

    monkeypatch.setattr(srt_jobs.local_db, "LocalAsyncSessionLocal", factory)
    monkeypatch.setattr(srt_jobs, "AsyncSessionLocal", cloud)
    monkeypatch.setattr(srt_jobs, "_load_setup", load_setup)
    monkeypatch.setattr(srt_jobs, "_load_markets", all_markets)
    monkeypatch.setattr(srt_jobs, "translate_text_for_market", fake_translate)
    monkeypatch.setattr(srt_jobs, "record_translation_usage", record_usage)
    monkeypatch.setattr(srt_jobs, "build_translation_chain", chain)
    monkeypatch.setattr(srt_jobs.characters, "extract_characters", read_names)
    monkeypatch.setattr(srt_jobs.characters, "glossary_terms", no_glossary)
    monkeypatch.setattr(srt_jobs, "safe_record_event_log", record_log)
    monkeypatch.setattr(srt_jobs.sse_hub, "emit_pg_notify", capture)
    monkeypatch.setattr(srt_jobs, "_slots", asyncio.Semaphore(srt_jobs.MAX_PARALLEL_MARKETS))
    monkeypatch.setattr(srt_jobs, "_runs", {})
    yield env
    await engine.dispose()


async def _until(condition):
    # By the clock: on Windows a 10 ms sleep can return at once, so counting sleeps gives up early.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


@pytest.mark.asyncio
async def test_translates_each_market_and_keeps_every_line(case):
    kr, vn = case.markets[:2]

    async def translate(market, progress, _should_pause):
        await progress(50)
        return [f"{market.code}1", "", f"{market.code}3"]

    case.translate = translate
    job, ids = await case.add(kr, vn)
    await case.run(job, ids)
    # The provider left line 2 empty: the original stays, so later lines never move up.
    assert [c.text for c in case.output(job, "KR")] == ["KR1", "啊", "KR3"]
    assert [c.text for c in case.output(job, "VN")] == ["VN1", "啊", "VN3"]
    assert await case.states(job) == {"KR": ("completed", 100), "VN": ("completed", 100)}
    assert {u["market_id"] for u in case.usage} == {kr.id, vn.id}
    assert {(e["status"], e["progressPct"]) for e in case.events if e["marketId"] == str(kr.id)} >= {
        ("translating", 50), ("completed", 100)
    }


@pytest.mark.asyncio
async def test_one_failed_market_does_not_affect_the_other(case):
    async def translate(market, _progress, _should_pause):
        if market.code == "KR":
            raise RuntimeError("provider down")
        return ["a", "b", "c"]

    case.translate = translate
    job, ids = await case.add(*case.markets[:2])
    await case.run(job, ids)
    states = await case.states(job)
    assert states["KR"][0] == "failed" and states["VN"] == ("completed", 100)
    assert any(e["errorMessage"] == "provider down" for e in case.events)


@pytest.mark.asyncio
async def test_never_runs_more_than_three_markets_and_keeps_every_state(case):
    running, peak = 0, 0
    release = asyncio.Event()

    async def translate(_market, _progress, _should_pause):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await release.wait()
        running -= 1
        return ["a", "b", "c"]

    case.translate = translate
    job, ids = await case.add(*case.markets)
    work = asyncio.create_task(case.run(job, ids))
    await _until(lambda: running == 3)
    await asyncio.sleep(0.05)
    release.set()
    await work
    assert peak == 3
    assert set((await case.states(job)).values()) == {("completed", 100)}


@pytest.mark.asyncio
async def test_cancel_stops_running_markets_and_queued_ones_never_start(case):
    started = []

    async def translate(market, progress, should_pause):
        started.append(market.code)
        while not should_pause():
            await asyncio.sleep(0.01)
        await progress(60)
        raise TranslationPausedError("paused")

    case.translate = translate
    job, ids = await case.add(*case.markets)
    work = asyncio.create_task(case.run(job, ids))
    await _until(lambda: len(started) == 3)
    await case.cancel(job)
    await work
    assert len(started) == 3
    assert {status for status, _pct in (await case.states(job)).values()} == {"idle"}


@pytest.mark.asyncio
async def test_market_can_be_queued_again_right_after_cancel(case):
    calls = 0

    async def translate(_market, _progress, _should_pause):
        nonlocal calls
        calls += 1
        return ["a", "b", "c"]

    case.translate = translate
    market = case.markets[0]
    job, ids = await case.add(market)
    await case.cancel(job)
    async with case.factory() as db:
        again = await srt_jobs.queue_markets(db, job, [market])
        assert await srt_jobs.queue_markets(db, job, [market]) == []
    await asyncio.gather(case.run(job, ids), case.run(job, again))
    assert calls == 1
    assert await case.states(job) == {"KR": ("completed", 100)}


@pytest.mark.asyncio
async def test_delete_is_refused_while_translating_then_removes_everything(case):
    release = asyncio.Event()

    async def translate(_market, _progress, _should_pause):
        await release.wait()
        raise RuntimeError("stop here, so the cache stays")

    case.translate = translate
    job, ids = await case.add(case.markets[0])
    work = asyncio.create_task(case.run(job, ids))
    cache = case.data_dir / ".translation-cache" / str(job.id)
    await _until(cache.is_dir)
    async with case.factory() as db:
        with pytest.raises(srt_jobs.SrtJobBusyError):
            await srt_jobs.delete(db, job)
    assert srt_jobs.source_path(job).is_file()
    release.set()
    await work
    async with case.factory() as db:
        await srt_jobs.delete(db, job)
        assert await srt_jobs.list_jobs(db) == []
    assert not srt_jobs.job_dir(job).exists() and not cache.exists()


@pytest.mark.asyncio
async def test_interrupted_jobs_become_failed_on_startup(case):
    job, ids = await case.add(*case.markets[:4])
    await case.run(job, ids)
    async with case.factory() as db:
        for market, status in zip(case.markets, ("queued", "translating", "stopping", "completed")):
            await db.execute(update(SrtJobMarket).where(SrtJobMarket.market_id == market.id).values(status=status))
        await db.commit()
    assert await srt_jobs.recover_interrupted_jobs() == 3
    assert {code: status for code, (status, _p) in (await case.states(job)).items()} == {
        "KR": "failed", "VN": "failed", "PH": "idle", "ID": "completed"
    }


@pytest.mark.asyncio
async def test_retry_and_delete_work_while_the_cloud_is_slow(case, monkeypatch):
    calls = 0
    logging, release = asyncio.Event(), asyncio.Event()

    async def translate(_market, _progress, _should_pause):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("down")
        return ["a", "b", "c"]

    async def slow_log(*_args, event_type, **_kwargs):
        if event_type != "srt_job_translate_started":
            logging.set()
            await release.wait()

    case.translate = translate
    monkeypatch.setattr(srt_jobs, "safe_record_event_log", slow_log)
    monkeypatch.setattr(srt_jobs, "_slots", asyncio.Semaphore(1))
    market = case.markets[0]
    job, ids = await case.add(market)
    first = asyncio.create_task(case.run(job, ids))
    await logging.wait()
    async with case.factory() as db:
        again = await srt_jobs.queue_markets(db, job, [market])
    assert again == [market.id]
    second = asyncio.create_task(case.run(job, again))
    await _until(lambda: calls == 2 and not srt_jobs._runs)
    assert await case.states(job) == {"KR": ("completed", 100)}
    async with case.factory() as db:
        await srt_jobs.delete(db, job)
    release.set()
    await asyncio.gather(first, second)


@pytest.mark.asyncio
async def test_cancel_frees_rows_that_nothing_runs(case):
    job, _ids = await case.add(*case.markets[:2])
    srt_jobs._runs.clear()
    async with case.factory() as db:
        for market, status in zip(case.markets, ("translating", "stopping")):
            await db.execute(update(SrtJobMarket).where(SrtJobMarket.market_id == market.id).values(status=status))
        await db.commit()
    await case.cancel(job)
    assert {status for status, _pct in (await case.states(job)).values()} == {"idle"}


@pytest.mark.asyncio
async def test_cancel_during_queueing_does_not_leave_a_waiting_row(case):
    market = case.markets[0]
    async with case.factory() as db:
        job = await srt_jobs.create_job(db, user_id=case.user_id, file_name="a.srt", cues=CUES)
        commit = db.commit

        async def commit_after_cancel():
            db.commit = commit
            await case.cancel(job)
            await commit()

        db.commit = commit_after_cancel
        assert await srt_jobs.queue_markets(db, job, [market]) == []
    assert await case.states(job) == {"KR": ("idle", 0)}


@pytest.mark.asyncio
async def test_compare_pairs_lines_by_position(case):
    job, ids = await case.add(*case.markets[:2])
    await case.run(job, ids)
    async with case.factory() as db:
        view = await srt_jobs.build_compare(db, None, job, market_code="VN", all_markets=True)
    assert (view.market_code, view.file_name, view.has_translated_srt) == ("VN", "phim.srt", True)
    assert [(c.original_text, c.translated_text) for c in view.cues] == [
        ("你好", "VN-你好"), ("啊", "VN-啊"), ("再见", "VN-再见")
    ]
    assert {code: t.translated_text for code, t in view.cues[2].translations_by_market.items()} == {
        "KR": "KR-再见", "VN": "VN-再见"
    }
    assert [i.market_code for i in view.available_translations] == ["KR", "VN"]


SRT = "1\n00:00:01,000 --> 00:00:02,000\n你好\n".encode()


@pytest_asyncio.fixture
async def client(case):
    app = FastAPI()
    app.include_router(srt_jobs_router.router, prefix="/srt-jobs")

    async def local():
        async with case.factory() as db:
            yield db

    app.dependency_overrides[local_db.get_local_db] = local
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_profile] = lambda: SimpleNamespace(
        id=case.user_id, role="member", allowed_market_ids=[str(m.id) for m in case.markets]
    )

    async def translate(_market, _progress, _should_pause):
        return ["xin chào"]

    case.translate = translate
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def _finish_all():
    while srt_jobs._tasks:
        await asyncio.gather(*srt_jobs._tasks)


async def _upload(client, *files):
    return await client.post(
        "/srt-jobs", files=[("files", (name, content, "application/x-subrip")) for name, content in files]
    )


async def _translate(client, job, *markets):
    return await client.post(f"/srt-jobs/{job['id']}/translate", json={"marketIds": [str(m.id) for m in markets]})


@pytest.mark.asyncio
async def test_upload_accepts_good_files_and_names_bad_ones(case, client):
    big = SRT + b"x" * (5 * 1024 * 1024)
    response = await _upload(client, ("good.srt", SRT), ("bad.srt", b"hello"), ("big.srt", big), ("a.txt", SRT))
    assert response.status_code == 201
    body = response.json()
    # The file waits in the list until its markets are chosen there.
    assert [(j["fileName"], j["cueCount"], j["markets"]) for j in body["jobs"]] == [("good.srt", 1, [])]
    assert [r["fileName"] for r in body["rejected"]] == ["bad.srt", "big.srt", "a.txt"]
    view = (await client.get(f"/srt-jobs/{body['jobs'][0]['id']}/compare")).json()
    assert (view["marketCode"], view["cues"][0]["originalText"]) == (None, "你好")
    assert (await _translate(client, body["jobs"][0], *case.markets[:2])).status_code == 202
    await _finish_all()
    listed = (await client.get("/srt-jobs")).json()
    assert [(m["marketCode"], m["status"]) for m in listed[0]["markets"]] == [("KR", "completed"), ("VN", "completed")]


@pytest.mark.asyncio
async def test_files_translated_together_do_not_wait_for_each_other(case, client):
    running = 0
    release = asyncio.Event()

    async def translate(_market, _progress, _should_pause):
        nonlocal running
        running += 1
        await release.wait()
        return ["xin chào"]

    case.translate = translate
    for job in (await _upload(client, ("a.srt", SRT), ("b.srt", SRT))).json()["jobs"]:
        await _translate(client, job, case.markets[0])
    await _until(lambda: running == 2)
    release.set()
    await _finish_all()


@pytest.mark.asyncio
async def test_upload_takes_at_most_twenty_files(case, client):
    assert (await _upload(client, *[("a.srt", SRT)] * 21)).status_code == 422
    assert (await client.get("/srt-jobs")).json() == []


@pytest.mark.asyncio
async def test_translating_needs_active_markets(case, client):
    job = (await _upload(client, ("a.srt", SRT))).json()["jobs"][0]
    assert (await _translate(client, job)).status_code == 422
    case.markets[0].is_active = False
    assert (await _translate(client, job, *case.markets[:2])).status_code == 422
    assert (await client.get("/srt-jobs")).json()[0]["markets"] == []


@pytest.mark.asyncio
async def test_upload_name_cannot_leave_the_job_folder(case, client):
    job = (await _upload(client, ("..\\../x.srt", SRT))).json()["jobs"][0]
    assert job["fileName"] == "x.srt"
    await _translate(client, job, case.markets[0])
    await _finish_all()
    files = [p.relative_to(case.data_dir).as_posix() for p in case.data_dir.rglob("*.srt")]
    assert sorted(files) == ["_SRT/x/x.KR.srt", "_SRT/x/x.srt"]
    assert {p.name for p in case.data_dir.iterdir()} == {"_SRT", ".translation-cache"}


@pytest.mark.asyncio
async def test_download_translate_again_and_delete(case, client):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    await _translate(client, job, case.markets[0])
    await _finish_all()
    url = f"/srt-jobs/{job['id']}"
    done = await client.get(f"{url}/download", params={"marketCode": "KR"})
    assert "xin chào" in done.text and "phim.KR.srt" in done.headers["content-disposition"]
    assert "你好" in (await client.get(f"{url}/download")).text
    for code in ("VN", "../source", "source"):
        assert (await client.get(f"{url}/download", params={"marketCode": code})).status_code == 404

    assert (await _translate(client, job, case.markets[1])).status_code == 202
    await _finish_all()
    view = (await client.get(f"{url}/compare", params={"marketCode": "VN", "allMarkets": True})).json()
    assert view["marketCode"] == "VN" and view["cues"][0]["translatedText"] == "xin chào"

    assert (await client.delete(url)).status_code == 204
    assert (await client.delete(url)).status_code == 404


def test_endpoints_require_login():
    routes = [
        (method, route.path.replace("{job_id}", str(uuid4())))
        for route in srt_jobs_router.router.routes
        for method in route.methods
    ]
    assert len(routes) == 7

    async def call():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return [(await http.request(m, f"/api/v1/srt-jobs{path}")).status_code for m, path in routes]

    assert set(asyncio.run(call())) == {401}


@pytest.mark.asyncio
async def test_finished_file_stays_downloadable_after_stopping_a_new_run(case, client):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    assert (await _translate(client, job, case.markets[0])).json()["markets"][0]["hasOutput"] is False
    await _finish_all()

    async def translate(_market, _progress, should_pause):
        while not should_pause():
            await asyncio.sleep(0.01)
        raise TranslationPausedError("paused")

    case.translate = translate
    url = f"/srt-jobs/{job['id']}"
    await _translate(client, job, case.markets[0])
    await client.post(f"{url}/cancel")
    await _finish_all()
    listed = (await client.get("/srt-jobs")).json()[0]["markets"][0]
    assert (listed["status"], listed["hasOutput"]) == ("idle", True)
    assert case.events[-1]["hasOutput"] is True


@pytest.mark.asyncio
async def test_cost_adds_up_over_runs_and_is_recorded_apart_from_videos(case, client):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    for _ in range(2):
        await _translate(client, job, case.markets[0])
        await _finish_all()
    market = (await client.get("/srt-jobs")).json()[0]["markets"][0]
    assert market["costUsd"] == pytest.approx(0.02)
    assert case.events[-1]["costUsd"] == pytest.approx(0.02)
    assert [u["service_type"] for u in case.usage] == ["srt_translation"] * 2


@pytest.mark.asyncio
async def test_every_step_is_logged_with_the_file_name(case, client):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    url = f"/srt-jobs/{job['id']}"
    await _translate(client, job, case.markets[0])
    await _finish_all()

    async def fail(*_args):
        raise RuntimeError("down")

    case.translate = fail
    await _translate(client, job, case.markets[1])
    await _finish_all()
    await client.post(f"{url}/cancel")  # Nothing runs, so nothing is logged.

    async def wait_for_stop(_market, _progress, should_pause):
        while not should_pause():
            await asyncio.sleep(0.01)
        raise TranslationPausedError("paused")

    case.translate = wait_for_stop
    await _translate(client, job, case.markets[1])
    await client.post(f"{url}/cancel")
    await _finish_all()
    await client.delete(url)
    await _finish_all()

    kinds = [kind for kind, _message, _values in case.logs]
    assert set(kinds) == {
        "srt_job_added", "srt_job_translate_started", "srt_job_translate_completed",
        "srt_job_translate_failed", "srt_job_stopped", "srt_job_deleted",
    }
    assert kinds.count("srt_job_stopped") == 1
    assert all("phim.srt" in message for _kind, message, _values in case.logs)
    assert all(v["metadata"]["fileName"] == "phim.srt" and v["actor_id"] == case.user_id for _k, _m, v in case.logs)


@pytest.mark.asyncio
async def test_same_name_gets_its_own_folder(case, client):
    jobs = (await _upload(client, ("phim.srt", SRT), ("PHIM.srt", SRT), ("a.KR.srt", SRT))).json()["jobs"]
    for job in jobs:
        await _translate(client, job, case.markets[0])
    await _finish_all()
    root = case.data_dir / "_SRT"
    assert sorted(p.name for p in root.iterdir()) == ["PHIM (2)", "a.KR", "phim"]
    assert sorted(p.name for p in (root / "PHIM (2)").iterdir()) == ["PHIM (2).KR.srt", "PHIM (2).srt"]
    assert sorted(p.name for p in (root / "a.KR").iterdir()) == ["a.KR.KR.srt", "a.KR.srt"]


@pytest.mark.asyncio
async def test_long_names_still_fit_in_a_windows_path(case, client):
    job = (await _upload(client, (f"{'x' * 230}.srt", SRT))).json()["jobs"][0]
    assert job["fileName"] == f"{'x' * 230}.srt"
    [source] = (case.data_dir / "_SRT").rglob("*.srt")
    assert len(source.parent.name) <= 60 and len(source.name) <= 64


@pytest.mark.asyncio
async def test_delete_keeps_files_the_user_added(case, client):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    await _translate(client, job, case.markets[0])
    await _finish_all()
    note = case.data_dir / "_SRT" / "phim" / "ghi chu.txt"
    note.write_text("x", encoding="utf-8")
    assert (await client.delete(f"/srt-jobs/{job['id']}")).status_code == 204
    assert [p.name for p in note.parent.iterdir()] == ["ghi chu.txt"]


@pytest.mark.asyncio
async def test_file_open_elsewhere_is_reported_and_kept(case, client, monkeypatch):
    job = (await _upload(client, ("phim.srt", SRT))).json()["jobs"][0]
    await _translate(client, job, case.markets[0])
    await _finish_all()
    real_unlink, real_replace = Path.unlink, srt_jobs.os.replace

    def locked_unlink(path, *args, **kwargs):
        if path.name == "phim.KR.srt":
            raise PermissionError(13, "in use")
        return real_unlink(path, *args, **kwargs)

    def locked_replace(source, target):
        if Path(target).name == "phim.KR.srt":
            raise PermissionError(13, "in use")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "unlink", locked_unlink)
    monkeypatch.setattr(srt_jobs.os, "replace", locked_replace)
    refused = await client.delete(f"/srt-jobs/{job['id']}")
    assert refused.status_code == 409 and "phim.KR.srt" in refused.json()["detail"]
    await _translate(client, job, case.markets[0])
    await _finish_all()
    [listed] = (await client.get("/srt-jobs")).json()
    assert "phim.KR.srt" in listed["markets"][0]["errorMessage"]
    assert (case.data_dir / "_SRT" / "phim" / "phim.srt").is_file()


@pytest.mark.asyncio
async def test_files_from_the_hidden_folder_are_moved_once(case):
    job, _ids = await case.add(case.markets[0])
    srt_jobs._runs.clear()
    # The state left by the previous version: no folder name, files under the job id.
    old = case.data_dir / ".srt-jobs" / str(job.id)
    old.mkdir(parents=True)
    srt_jobs.source_path(job).replace(old / "source.srt")
    srt_jobs.job_dir(job).rmdir()
    (old / "KR.srt").write_text("dịch", encoding="utf-8")
    async with case.factory() as db:
        await db.execute(update(SrtJob).values(folder_name=""))
        await db.commit()
    for _ in range(2):
        await srt_jobs.recover_interrupted_jobs()
    files = [p.relative_to(case.data_dir).as_posix() for p in case.data_dir.rglob("*.srt")]
    assert sorted(files) == ["_SRT/phim/phim.KR.srt", "_SRT/phim/phim.srt"]
    assert not (case.data_dir / ".srt-jobs").exists()
    async with case.factory() as db:
        [(moved, _rows)] = await srt_jobs.list_jobs(db)
    assert srt_jobs.has_output(moved, "KR")


@pytest.mark.asyncio
async def test_job_without_a_folder_never_points_at_the_shared_one(case):
    with pytest.raises(ValueError):
        srt_jobs.job_dir(SrtJob(id=uuid4(), user_id=uuid4(), file_name="a.srt", cue_count=1, folder_name=""))


NAMES = [{"source": "你好", "target": "Ni Hao", "gender": "male", "address": "xưng ta"}]


@pytest.mark.asyncio
async def test_the_characters_of_a_file_are_read_once_and_used_by_every_run(case):
    case.names = NAMES
    job, ids = await case.add(*case.markets[:2])
    await case.run(job, ids)
    await _finish_all()
    assert await case.states(job) == {"KR": ("completed", 100), "VN": ("completed", 100)}
    assert case.reads == 2 and all('"你好" => "Ni Hao"' in block for block in case.blocks)
    async with case.factory() as db:
        assert [row.cost_usd for row in await srt_jobs.job_markets(db, job.id)] == pytest.approx([0.51, 0.51])
    assert len(case.usage) == 4 and {u["service_type"] for u in case.usage} == {"srt_translation"}

    # Corrected in Excel, then translated again: not read again, and the correction counts.
    table = srt_jobs.characters_path(job, "KR")
    table.write_bytes(table.read_bytes().replace("Ni Hao".encode(), "Nhĩ Hảo".encode()))
    async with case.factory() as db:
        again = await srt_jobs.queue_markets(db, job, case.markets[:1])
    await case.run(job, again)
    assert case.reads == 2 and "Nhĩ Hảo" in case.blocks[-1]


@pytest.mark.asyncio
async def test_a_file_is_still_translated_when_its_characters_cannot_be_read(case):
    case.names = RuntimeError("down")
    job, ids = await case.add(case.markets[0])
    await case.run(job, ids)
    await _finish_all()
    assert (await case.states(job))["KR"] == ("completed", 100)
    assert case.blocks == [""] and not srt_jobs.characters_path(job, "KR").exists()
    assert "srt_job_characters_skipped" in [kind for kind, _message, _values in case.logs]


@pytest.mark.asyncio
async def test_a_damaged_table_stops_the_file_and_is_not_overwritten(case):
    job, ids = await case.add(case.markets[0])
    table = srt_jobs.characters_path(job, "KR")
    table.write_bytes(b"a,b\n1,2\n")
    await case.run(job, ids)
    async with case.factory() as db:
        [row] = await srt_jobs.job_markets(db, job.id)
    assert row.status == "failed" and "phim.KR.csv" in row.error_message
    assert table.read_bytes() == b"a,b\n1,2\n" and case.blocks == []


@pytest.mark.asyncio
async def test_deleting_a_file_deletes_its_character_table(case):
    case.names = NAMES
    job, ids = await case.add(case.markets[0])
    await case.run(job, ids)
    async with case.factory() as db:
        await srt_jobs.delete(db, job)
    assert not srt_jobs.job_dir(job).exists()
