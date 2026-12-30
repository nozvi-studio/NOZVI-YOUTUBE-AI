"""Which episode builds the character table, which ones wait, and what starts them again."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, HTTPException
import pytest
import pytest_asyncio

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import srt_router, transvoice_service
from backend.app.modules.translation import film_characters as fc
from backend.app.modules.translation import film_extraction, film_files, srt_translator, translation_state
from backend.app.schemas.transvoice import TranslateTaskRequest, UpdateTaskRequest
from backend.app.shared.srt_utils import SrtCue

LAM = {"source": "林动", "target": "Lâm Động", "gender": "male", "address": "", "isNew": False}
HOAN = {"source": "应欢欢", "target": "Ứng Hoan Hoan", "gender": "female", "address": "", "isNew": False}
SRT = "1\n00:00:01,000 --> 00:00:02,000\n林动和应欢欢\n"


@pytest.fixture
def review_first(monkeypatch):
    """The first table waits for the user's approval."""
    monkeypatch.setattr(fc, "REVIEW_FIRST_TABLE", True)


class _Chain:
    def __init__(self):
        self.spent = []

    def usage_breakdown(self):
        return self.spent


class _Case:
    def __init__(self, market, profile):
        self.market, self.profile = market, profile
        self.film_id = None
        self.reads, self.translated, self.usage, self.logs = [], [], [], []
        self.answers = []
        self.gate = None  # Set to an Event to hold every read open.
        self.hold = None  # Set to an Event to hold every translation open.
        self.offline = 0  # How many of the next cloud connections fail.
        self.batch_id = uuid4()

    async def add(self, name, *, status="queued", film=True, on_disk=True, markets=None):
        async with local_db.LocalAsyncSessionLocal() as db:
            if await db.get(DubBatch, self.batch_id) is None:
                db.add(DubBatch(id=self.batch_id, user_id=self.profile.id, total_files=1, output_mode="per_video", status="completed"))
                await db.flush()
            mids = [str(m) for m in markets or [self.market.id]]
            task = DubTask(
                id=uuid4(), batch_id=self.batch_id, user_id=self.profile.id, file_name=f"{name}.mp4", file_size=1,
                source_type="upload", target_output_folder_id=name, resolved_output_folder_id=name,
                status="completed", pipeline_steps=["srt", "translate"], target_market_id=self.market.id,
                target_market_ids=mids, market_translations={m: {"status": status, "progressPct": 0} for m in mids},
                translate_status=status, film_id=self.film_id if film else None,
            )
            db.add(task)
            await db.commit()
        if on_disk:
            folder = Path(settings.MEDIA_DATA_DIR) / name
            folder.mkdir(parents=True)
            (folder / f"{name}.srt").write_text(SRT, encoding="utf-8")
        return task.id

    async def run(self, *ids):
        await asyncio.gather(*(srt_translator.run_task_translation(i, market_id=self.market.id) for i in ids))

    async def status(self, *ids):
        async with local_db.LocalAsyncSessionLocal() as db:
            rows = [await db.get(DubTask, i) for i in ids]
        for row in rows:
            assert row.translate_status == row.market_translations[str(self.market.id)]["status"]
        return [row.translate_status for row in rows]

    async def table(self):
        return await fc.load_table(self.film_id, self.market.id)

    async def approve(self, rows=None):
        table = await self.table()
        await fc.save_table(self.film_id, self.market.id, "KR", rows or table.rows, table.version, approve=True)
        srt_translator.resume_waiting(self.film_id, self.market.id)

    async def settled(self):
        """Every resume loop has ended."""
        deadline = time.monotonic() + 10
        while running := [t for t in srt_translator._RESUMES.values() if not t.done()]:
            assert time.monotonic() < deadline, "a resume loop never ends"
            await asyncio.wait(running, timeout=1)

    async def until(self, condition):
        deadline = time.monotonic() + 10
        while not await condition():
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)

    async def patch(self, task_id, **values):
        background = BackgroundTasks()
        async with local_db.LocalAsyncSessionLocal() as db:
            await transvoice_service.update_task(
                self.profile, task_id, UpdateTaskRequest(**values), db, background_tasks=background
            )
        await background()

    async def cancel(self, task_id):
        async with local_db.LocalAsyncSessionLocal() as db:
            await srt_router.cancel_task_translation(task_id, None, self.profile, db)


@pytest_asyncio.fixture
async def case(monkeypatch):
    market = Market(
        id=uuid4(), user_id=uuid4(), code="KR", name="Hàn Quốc", target_language="Tiếng Hàn", lang_notes="",
        chars_per_second=8.0, tts_speaking_rate=1.0, is_active=True, previous_ids=[],
        updated_at=datetime.now(timezone.utc),
    )
    env = _Case(market, Profile(id=uuid4(), role="admin"))

    async def nothing(*_args, **_kwargs):
        return None

    async def config(_db):
        return SimpleNamespace(translation_prompt_template="p")

    @asynccontextmanager
    async def cloud():
        await asyncio.sleep(0)
        if env.offline:
            env.offline -= 1
            raise OSError("mất mạng")

        async def execute(_stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: market)

        yield SimpleNamespace(execute=execute, commit=nothing)

    async def extract(_cues, *, known, chain, should_stop, **_kwargs):
        chain.spent.append(spent)
        env.reads.append([row["source"] for row in known])
        if env.gate is not None:
            await env.gate.wait()
        if await should_stop():
            raise srt_translator.TranslationPausedError("stopped")
        answer = env.answers.pop(0) if env.answers else [LAM]
        if isinstance(answer, Exception):
            raise answer
        return [dict(row) for row in answer]

    async def translate(_text, _cues, *, job_id, data_dir, characters_block, **_kwargs):
        env.translated.append((job_id, characters_block))
        await asyncio.sleep(0)
        if env.hold is not None:
            await env.hold.wait()
        result = SimpleNamespace(
            cues=[SrtCue(1, "00:00:01,000", "00:00:02,000", "dịch")], cost_usd=0.0, provider_usage=[],
            input_tokens=0, output_tokens=0, model_name="m",
        )
        return SimpleNamespace(result=result, glossary_count=0, cache_root=data_dir / ".none")

    async def usage(_db, result, **values):
        if result.provider_usage:
            env.usage.append(values)

    async def log(_db, *, event_type, level, **_values):
        env.logs.append((event_type, level))

    spent = SimpleNamespace(provider="claude", model="m", cost_usd=0.01, input_tokens=1)
    monkeypatch.setattr(srt_translator, "AsyncSessionLocal", cloud)
    monkeypatch.setattr(srt_translator.market_service, "get_global_config", config)
    monkeypatch.setattr(srt_translator.market_service, "_get_or_create_global_config", config)
    monkeypatch.setattr(srt_translator.market_service, "resolve_translation_provider_configs", lambda _row: [])
    monkeypatch.setattr(srt_translator, "build_translation_chain", lambda _c: _Chain())
    monkeypatch.setattr(srt_translator, "translate_text_for_market", translate)
    monkeypatch.setattr(srt_translator, "record_translation_usage", usage)
    monkeypatch.setattr(srt_translator, "safe_record_event_log", log)
    monkeypatch.setattr(srt_translator.job_tracker, "record_job_run_milestone", nothing)
    monkeypatch.setattr(film_extraction, "extract_characters", extract)
    monkeypatch.setattr(film_extraction, "_glossary_terms", nothing)
    monkeypatch.setattr(film_extraction, "CLAIM_POLL_SECONDS", 0.02)
    monkeypatch.setattr(srt_translator, "_RESUME_POLL_SECONDS", 0.02)
    monkeypatch.setattr(translation_state.batch_state, "emit_task_update", nothing)
    monkeypatch.setattr(transvoice_service.transvoice_logs, "safe_record_event_log", nothing)
    async with local_db.LocalAsyncSessionLocal() as db:
        env.film_id = (await fc.create_film(db, "Phim")).id
    yield env
    for event in (env.gate, env.hold):
        if event is not None:
            event.set()
    await env.settled()
    srt_translator._RESUMES.clear()
    await local_db.dispose_local_engine()


@pytest.mark.asyncio
async def test_a_video_without_a_film_is_translated_as_before(case):
    video = await case.add("le", film=False)
    await case.run(video)
    assert await case.status(video) == ["completed"]
    assert (case.reads, case.translated, case.usage) == ([], [(video, "")], [])


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_twenty_episodes_build_one_table_and_one_approval_starts_them_all(case):
    episodes = [await case.add(f"tap {i:02}") for i in range(20)]
    await case.run(*episodes)
    await case.settled()
    assert await case.status(*episodes) == ["waiting_names"] * 20
    assert (len(case.reads), case.translated, len(case.usage)) == (1, [], 1)

    await asyncio.gather(case.approve(), return_exceptions=True)
    srt_translator.resume_waiting(case.film_id, case.market.id)
    await case.settled()
    assert await case.status(*episodes) == ["completed"] * 20
    # Each episode once, always with the table; the first one is not read again.
    assert sorted(str(i) for i, _ in case.translated) == sorted(map(str, episodes))
    assert all("Lâm Động" in block for _, block in case.translated)
    assert len(case.reads) == 20


@pytest.mark.asyncio
async def test_an_episode_read_before_is_not_read_again_unless_its_subtitles_changed(case):
    first = await case.add("tap 1")
    await case.run(first)
    await case.approve()
    await case.settled()
    await case.run(first)
    assert len(case.reads) == 1
    path = Path(settings.MEDIA_DATA_DIR) / "tap 1" / "tap 1.srt"
    path.write_text(SRT.replace("林动和", ""), encoding="utf-8")
    await case.run(first)
    assert len(case.reads) == 2


@pytest.mark.asyncio
async def test_a_later_episode_adds_its_characters_and_does_not_wait(case):
    first, second = await case.add("tap 1"), await case.add("tap 2")
    await case.run(first)
    await case.approve()
    await case.settled()
    case.answers = [[HOAN]]
    await case.run(second)
    assert await case.status(second) == ["completed"]
    assert "Ứng Hoan Hoan" in case.translated[-1][1]
    assert [row["isNew"] for row in (await case.table()).rows] == [False, True]
    assert case.reads[-1] == ["林动"]


@pytest.mark.asyncio
async def test_a_film_without_names_goes_straight_on(case):
    case.answers = [[], []]
    episodes = [await case.add("tap 1"), await case.add("tap 2")]
    await case.run(*episodes)
    await case.settled()
    assert await case.status(*episodes) == ["completed", "completed"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_when_the_first_build_fails_the_next_episode_tries(case):
    case.answers = [RuntimeError("mất mạng")]
    episodes = [await case.add("tap 1"), await case.add("tap 2")]
    await case.run(*episodes)
    await case.settled()
    assert sorted(await case.status(*episodes)) == ["failed", "waiting_names"]
    table = await case.table()
    assert (table.status, table.claimed, len(case.reads)) == ("review", False, 2)


@pytest.mark.asyncio
async def test_a_failed_later_read_does_not_stop_the_translation(case):
    first, second = await case.add("tap 1"), await case.add("tap 2")
    await case.run(first)
    await case.approve()
    await case.settled()
    case.answers = [RuntimeError("mất mạng")]
    await case.run(second)
    assert await case.status(second) == ["completed"]
    assert "Lâm Động" in case.translated[-1][1]
    assert ("film_characters_read", "warning") in case.logs
    table = await case.table()
    assert str(second) not in table.scanned and not table.claimed


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
@pytest.mark.parametrize("same_process", [True, False])
async def test_stopping_the_builder_frees_the_table_for_the_next(case, monkeypatch, same_process):
    case.gate = asyncio.Event()
    first, second = await case.add("tap 1"), await case.add("tap 2")
    running = asyncio.create_task(case.run(first))
    await case.until(lambda: _is(len(case.reads) == 1))
    await case.run(second)
    assert await case.status(second) == ["waiting_names"]
    if not same_process:
        # The other process changes only the row.
        monkeypatch.setattr(srt_translator, "request_pause_translation", lambda *_: None)
    await case.cancel(first)
    case.gate.set()
    await running
    await case.settled()
    assert await case.status(first, second) == ["idle", "waiting_names"]
    assert (await case.table()).status == "review"


async def _is(value):
    return value


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_a_builder_that_died_elsewhere_does_not_hold_the_film_for_ever(case):
    claim = await fc.try_claim(case.film_id, case.market.id, "KR")
    video = await case.add("tap 1")
    await case.run(video)
    assert await case.status(video) == ["waiting_names"]
    assert case.reads == []
    await fc._set_claim(case.film_id, case.market.id, claim, claim_until=0.0)
    await case.settled()
    assert (await case.table()).status == "review"


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_a_waiting_episode_can_be_stopped_and_stays_stopped(case):
    episodes = [await case.add("tap 1"), await case.add("tap 2")]
    await case.run(*episodes)
    await case.settled()
    await case.cancel(episodes[1])
    await case.approve()
    await case.settled()
    assert await case.status(*episodes) == ["completed", "idle"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"pipelineSteps": ["srt"]}, {"targetMarketIds": []}])
async def test_unticking_the_step_or_the_market_ends_the_waiting(case, change):
    video = await case.add("tap 1")
    await case.run(video)
    await case.patch(video, **change)
    async with local_db.LocalAsyncSessionLocal() as db:
        task = await db.get(DubTask, video)
    assert task.market_translations[str(case.market.id)]["status"] == "idle"
    assert task.translate_status == "idle"
    await case.approve()
    await case.settled()
    assert case.translated == []


@pytest.mark.asyncio
async def test_a_waiting_episode_can_be_deleted(case):
    first, second = await case.add("tap 1"), await case.add("tap 2")
    await case.run(first, second)
    await case.settled()
    async with local_db.LocalAsyncSessionLocal() as db:
        await transvoice_service.delete_task(case.profile.id, first, db)
    await case.approve()
    await case.settled()
    assert await case.status(second) == ["completed"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_moving_a_waiting_episode_to_another_film_runs_it_again(case):
    video = await case.add("tap 1")
    await case.run(video)
    async with local_db.LocalAsyncSessionLocal() as db:
        other = await fc.create_film(db, "Phim khác")
    await case.patch(video, filmId=other.id)
    await case.settled()
    assert await case.status(video) == ["waiting_names"]
    assert (await fc.load_table(other.id, case.market.id)).status == "review"

    await case.patch(video, filmId=None)
    await case.settled()
    assert await case.status(video) == ["completed"]
    assert case.translated == [(video, "")]


@pytest.mark.asyncio
async def test_the_film_cannot_change_while_the_video_is_translated(case):
    video = await case.add("tap 1", status="translating")
    with pytest.raises(HTTPException) as error:
        await case.patch(video, filmId=None)
    assert error.value.status_code == 409
    with pytest.raises(HTTPException) as error:
        await case.patch(await case.add("tap 2", status="idle"), filmId=uuid4())
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_a_video_that_joins_a_film_gets_the_file(case):
    first, late = await case.add("tap 1"), await case.add("tap 2", status="idle", film=False)
    await case.run(first)
    copy = Path(settings.MEDIA_DATA_DIR) / "tap 2" / "tap 2.KR.csv"
    assert (Path(settings.MEDIA_DATA_DIR) / "tap 1" / "tap 1.KR.csv").is_file() and not copy.exists()
    await case.patch(late, filmId=case.film_id)
    assert film_files.parse_copy(copy.read_bytes()) == [LAM]


@pytest.mark.asyncio
async def test_renaming_a_video_renames_its_copy(case):
    video = await case.add("tap 1")
    await case.run(video)
    await case.patch(video, fileName="Tập một")
    folder = Path(settings.MEDIA_DATA_DIR) / "Tập một"
    assert [p.name for p in folder.glob("*.csv")] == ["Tập một.KR.csv"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_after_a_restart_nothing_waits_for_what_never_comes(case):
    # Closed while the first table was built: the builder was translating, the others waited.
    builder, waiting = await case.add("tap 1", status="translating"), await case.add("tap 2", status="waiting_names")
    await srt_translator.recover_orphaned_translations()
    await srt_translator.resume_all_waiting()
    await case.settled()
    assert await case.status(builder, waiting) == ["failed", "waiting_names"]
    assert (await case.table()).status == "review"

    # Under review: a restart changes nothing.
    await srt_translator.resume_all_waiting()
    await case.settled()
    assert case.translated == []

    # Closed right after the approval.
    table = await case.table()
    await fc.save_table(case.film_id, case.market.id, "KR", table.rows, table.version, approve=True)
    await srt_translator.resume_all_waiting()
    await case.settled()
    assert await case.status(waiting) == ["completed"]


@pytest.mark.asyncio
async def test_two_processes_start_an_episode_once(case):
    video = await case.add("tap 1", status="waiting_names")
    move = translation_state.move_market_status
    moved = await asyncio.gather(*(move(video, case.market.id, "waiting_names", "queued") for _ in range(5)))
    assert sorted(moved) == [False] * 4 + [True]


def test_waiting_is_shown_after_running_work_and_before_finished_work():
    derive, wait = translation_state._derive_aggregate_translation_state, {"status": "waiting_names"}
    for other, shown in (("translating", "translating"), ("queued", "queued"), ("completed", "waiting_names"), ("failed", "waiting_names")):
        assert derive(["a", "b"], {"a": wait, "b": {"status": other}})[0] == shown


async def _entries(task_id):
    async with local_db.LocalAsyncSessionLocal() as db:
        task = await db.get(DubTask, task_id)
    return {market: entry["status"] for market, entry in task.market_translations.items()}, task.translate_status


@pytest.mark.asyncio
async def test_markets_that_change_together_do_not_undo_each_other(case):
    markets = [uuid4() for _ in range(6)]
    for i in range(8):
        video = await case.add(f"tap {i}", status="idle", on_disk=False, markets=markets)
        await asyncio.gather(
            *(translation_state._update_task_market_translation(video, m, status="translating") for m in markets)
        )
        assert set((await _entries(video))[0].values()) == {"translating"}


@pytest.mark.asyncio
async def test_a_stop_or_an_unticked_market_does_not_undo_another_market(case):
    first, second, third = (uuid4() for _ in range(3))
    for i in range(12):
        video = await case.add(f"tap {i}", status="translating", on_disk=False, markets=[first, second, third])

        async def stop():
            payload = TranslateTaskRequest(marketIds=[first])
            async with local_db.LocalAsyncSessionLocal() as db:
                await srt_router.cancel_task_translation(video, payload, case.profile, db)

        moved = await asyncio.gather(
            translation_state.move_market_status(video, second, "translating", "waiting_names"),
            stop(),
            case.patch(video, targetMarketIds=[first, second]),
        )
        assert moved[0] is True
        assert await _entries(video) == (
            {str(first): "idle", str(second): "waiting_names", str(third): "idle"}, "waiting_names"
        )


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_an_approval_shows_every_episode_as_queued_and_a_stop_still_works(case):
    episodes = [await case.add(f"tap {i}") for i in range(4)]
    await case.run(*episodes)
    await case.settled()
    case.hold = asyncio.Event()
    await case.approve()
    await case.until(lambda: _is(len(case.translated) == 1))
    assert sorted(await case.status(*episodes)) == ["queued", "queued", "queued", "translating"]
    await case.cancel(episodes[-1])
    case.hold.set()
    await case.settled()
    assert await case.status(*episodes) == ["completed", "completed", "completed", "idle"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_one_lost_connection_does_not_stop_the_other_episodes(case):
    episodes = [await case.add(f"tap {i}") for i in range(4)]
    await case.run(*episodes)
    await case.settled()
    case.offline = 1
    await case.approve()
    await case.settled()
    assert await case.status(*episodes) == ["failed", "completed", "completed", "completed"]


@pytest.mark.asyncio
async def test_a_busy_database_does_not_end_the_resuming(case, monkeypatch):
    video = await case.add("tap 1")
    await case.run(video)
    load, broken = fc.load_table, [True, True]

    async def busy(*args):
        if broken:
            broken.pop()
            raise OSError("database is locked")
        return await load(*args)

    table = await case.table()
    await fc.save_table(case.film_id, case.market.id, "KR", table.rows, table.version, approve=True)
    monkeypatch.setattr(fc, "load_table", busy)
    srt_translator.resume_waiting(case.film_id, case.market.id)
    await case.settled()
    assert await case.status(video) == ["completed"]


@pytest.mark.asyncio
async def test_a_restart_goes_on_with_the_approved_episodes(case):
    first = await case.add("tap 1")
    await case.run(first)
    await case.approve()
    await case.settled()
    # Closed while the approved episodes stood in line. A video without a film fails as before.
    queued, other = await case.add("tap 2"), await case.add("le", film=False)
    await srt_translator.recover_orphaned_translations()
    await srt_translator.resume_all_waiting()
    await case.settled()
    assert await case.status(queued, other) == ["completed", "failed"]


@pytest.mark.asyncio
async def test_without_review_every_episode_is_translated_with_one_table(case):
    episodes = [await case.add(f"tap {i}") for i in range(5)]
    case.answers = [[LAM], [LAM, HOAN]]
    await case.run(*episodes)
    await case.settled()
    assert await case.status(*episodes) == ["completed"] * 5
    assert sorted(str(i) for i, _ in case.translated) == sorted(map(str, episodes))
    assert all("Lâm Động" in block for _, block in case.translated)
    # One episode built it; what a later one found was added and marked.
    table = await case.table()
    assert (table.status, case.reads[0]) == ("ready", [])
    assert [(row["target"], row["isNew"]) for row in table.rows] == [("Lâm Động", False), ("Ứng Hoan Hoan", True)]


@pytest.mark.asyncio
async def test_without_review_the_others_wait_only_while_the_table_is_built(case):
    case.gate = asyncio.Event()
    first, second = await case.add("tap 1"), await case.add("tap 2")
    running = asyncio.create_task(case.run(first))
    await case.until(lambda: _is(len(case.reads) == 1))
    await case.run(second)
    assert (await case.status(second), case.translated) == (["waiting_names"], [])
    case.gate.set()
    await running
    await case.settled()
    assert await case.status(first, second) == ["completed", "completed"]


@pytest.mark.asyncio
async def test_without_review_a_failed_build_or_a_restart_does_not_stop_the_others(case):
    case.answers = [RuntimeError("mất mạng")]
    episodes = [await case.add("tap 1"), await case.add("tap 2")]
    await case.run(*episodes)
    await case.settled()
    assert sorted(await case.status(*episodes)) == ["completed", "failed"]

    interrupted, waiting = await case.add("tap 3", status="translating"), await case.add("tap 4", status="waiting_names")
    await srt_translator.recover_orphaned_translations()
    await srt_translator.resume_all_waiting()
    await case.settled()
    assert await case.status(interrupted, waiting) == ["failed", "completed"]
