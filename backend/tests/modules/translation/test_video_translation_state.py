"""Translating a video for several markets at once: its character tables and its shared status row."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import BackgroundTasks
import pytest
import pytest_asyncio

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import srt_router, transvoice_service
from backend.app.modules.translation import characters, characters_csv, srt_translator, translation_state
from backend.app.schemas.transvoice import TranslateTaskRequest, UpdateTaskRequest
from backend.app.shared.srt_utils import SrtCue

LAM = {"source": "林动", "target": "Lâm Động", "gender": "male", "address": ""}
PROFILE = Profile(id=uuid4(), role="admin")


async def _add(markets, status="queued"):
    ids = [str(getattr(m, "id", m)) for m in markets]
    async with local_db.LocalAsyncSessionLocal() as db:
        batch = DubBatch(id=uuid4(), user_id=PROFILE.id, total_files=1, output_mode="per_video", status="completed")
        db.add(batch)
        await db.flush()
        task = DubTask(
            id=uuid4(), batch_id=batch.id, user_id=PROFILE.id, file_name="Tap 1.mp4", file_size=1,
            source_type="upload", target_output_folder_id="Tap 1", resolved_output_folder_id="Tap 1",
            status="completed", pipeline_steps=["srt", "translate"], target_market_ids=ids,
            market_translations={m: {"status": status, "progressPct": 0} for m in ids}, translate_status=status,
        )
        db.add(task)
        await db.commit()
    return task.id


async def _statuses(task_id):
    async with local_db.LocalAsyncSessionLocal() as db:
        task = await db.get(DubTask, task_id)
    return {market: entry["status"] for market, entry in task.market_translations.items()}, task.translate_status


async def _patch(task_id, **values):
    background = BackgroundTasks()
    async with local_db.LocalAsyncSessionLocal() as db:
        await transvoice_service.update_task(
            PROFILE, task_id, UpdateTaskRequest(**values), db, background_tasks=background
        )
    await background()


@pytest_asyncio.fixture
async def case(monkeypatch):
    markets = [
        Market(
            id=uuid4(), user_id=uuid4(), code=code, name=code, target_language=code, lang_notes="", chars_per_second=8.0,
            tts_speaking_rate=1.0, is_active=True, previous_ids=[], updated_at=datetime.now(timezone.utc),
        )
        for code in ("KR", "VN")
    ]
    env = SimpleNamespace(markets=markets, blocks={}, reads=0, usage=[], logs=[], fail=False)

    async def nothing(*_args, **_kwargs):
        return None

    async def config(_db):
        return SimpleNamespace(translation_prompt_template="p")

    @asynccontextmanager
    async def cloud():
        async def execute(stmt):
            wanted = next(iter(stmt.compile().params.values()))
            return SimpleNamespace(scalar_one_or_none=lambda: next(m for m in markets if m.id == wanted))

        yield SimpleNamespace(execute=execute, commit=nothing)

    async def read(_cues, *, chain, **_kwargs):
        env.reads += 1
        if env.fail:
            raise RuntimeError("down")
        chain.spent.append(SimpleNamespace(cost_usd=0.5))
        return [dict(LAM)]

    def chain(_configs):
        spent = []
        return SimpleNamespace(spent=spent, usage_breakdown=lambda: spent)

    async def translate(_text, _cues, *, market, data_dir, characters_block, **_kwargs):
        env.blocks[market.code] = characters_block
        result = SimpleNamespace(
            cues=[SrtCue(1, "00:00:01,000", "00:00:02,000", "dịch")], cost_usd=0.0, provider_usage=[],
            input_tokens=0, output_tokens=0, model_name="m",
        )
        return SimpleNamespace(result=result, glossary_count=0, cache_root=data_dir / ".none")

    async def usage(_db, result, **_values):
        env.usage.extend(result.provider_usage)

    async def log(_db, *, event_type, **_values):
        env.logs.append(event_type)

    async def no_glossary(*_args):
        return []

    service = srt_translator.market_service
    monkeypatch.setattr(srt_translator, "AsyncSessionLocal", cloud)
    monkeypatch.setattr(service, "get_global_config", config)
    monkeypatch.setattr(service, "_get_or_create_global_config", config)
    monkeypatch.setattr(service, "resolve_translation_provider_configs", lambda _row: [])
    monkeypatch.setattr(srt_translator, "build_translation_chain", chain)
    monkeypatch.setattr(srt_translator, "translate_text_for_market", translate)
    monkeypatch.setattr(srt_translator, "record_translation_usage", usage)
    monkeypatch.setattr(srt_translator, "safe_record_event_log", log)
    monkeypatch.setattr(srt_translator.job_tracker, "record_job_run_milestone", nothing)
    monkeypatch.setattr(characters, "extract_characters", read)
    monkeypatch.setattr(characters, "glossary_terms", no_glossary)
    monkeypatch.setattr(transvoice_service.transvoice_logs, "safe_record_event_log", nothing)
    env.folder = Path(settings.MEDIA_DATA_DIR) / "Tap 1"
    env.folder.mkdir(parents=True)
    (env.folder / "Tap 1.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n林动来了\n", encoding="utf-8")
    yield env
    await local_db.dispose_local_engine()


@pytest.mark.asyncio
async def test_every_market_of_a_video_gets_its_table_and_finishes(case):
    video, ids = await _add(case.markets), [m.id for m in case.markets]
    await srt_translator.run_task_translations_for_markets(video, ids)
    assert set((await _statuses(video))[0].values()) == {"completed"}
    assert all('"林动" => "Lâm Động"' in case.blocks[code] for code in ("KR", "VN"))
    assert characters_csv.parse_table((case.folder / "Tap 1.VN.csv").read_bytes()) == [LAM]
    assert (case.reads, len(case.usage)) == (2, 2)
    # Translated again: the tables are there, nothing is read or paid again.
    await srt_translator.run_task_translations_for_markets(video, ids)
    assert (case.reads, len(case.usage)) == (2, 2)

    await _patch(video, fileName="Tập một")
    folder = case.folder.with_name("Tập một")
    assert sorted(p.name for p in folder.glob("*.csv")) == ["Tập một.KR.csv", "Tập một.VN.csv"]


@pytest.mark.asyncio
async def test_a_video_is_translated_when_its_names_cannot_be_read(case):
    case.fail = True
    video = await _add(case.markets[:1])
    await srt_translator.run_task_translation(video, market_id=case.markets[0].id)
    assert (await _statuses(video))[1] == "completed"
    assert case.blocks == {"KR": ""} and "task_characters_skipped" in case.logs


@pytest.mark.asyncio
async def test_markets_that_change_together_do_not_undo_each_other(case):
    markets = [uuid4() for _ in range(6)]
    for _ in range(8):
        video = await _add(markets, status="idle")
        await asyncio.gather(
            *(translation_state._update_task_market_translation(video, m, status="translating") for m in markets)
        )
        assert set((await _statuses(video))[0].values()) == {"translating"}


@pytest.mark.asyncio
async def test_a_stop_or_an_unticked_market_does_not_undo_another_market(case):
    first, second, third = (uuid4() for _ in range(3))
    for _ in range(12):
        video = await _add([first, second, third], status="translating")

        async def stop():
            async with local_db.LocalAsyncSessionLocal() as db:
                await srt_router.cancel_task_translation(video, TranslateTaskRequest(marketIds=[first]), PROFILE, db)

        await asyncio.gather(
            translation_state._update_task_market_translation(video, second, status="completed"),
            stop(),
            _patch(video, targetMarketIds=[first, second]),
        )
        assert (await _statuses(video))[0] == {str(first): "idle", str(second): "completed", str(third): "idle"}


@pytest.mark.asyncio
async def test_a_status_of_the_test_version_does_not_stay_forever(case):
    video = await _add(case.markets[:1], status="waiting_names")
    await srt_translator.recover_orphaned_translations()
    assert await _statuses(video) == ({str(case.markets[0].id): "failed"}, "failed")
