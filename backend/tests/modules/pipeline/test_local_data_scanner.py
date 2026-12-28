from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core import local_db
from backend.app.modules.narration import router as narration_api
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.speakers import speaker_review
from backend.app.shared import market_lookup


def test_scan_local_data_folders_detects_all_steps_and_skips_dot_dirs(tmp_path):
    # Internal dot directories and files must be ignored
    (tmp_path / ".narration").mkdir()
    (tmp_path / ".narration" / "volume-id").write_text("vol-1", encoding="ascii")
    (tmp_path / ".voices").mkdir()
    (tmp_path / ".worker-machine-id").write_text("abc", encoding="ascii")

    # Video folder with all 4 step artifacts + temp file
    vdir = tmp_path / "demo_video"
    vdir.mkdir()
    (vdir / "demo_video.mp4").write_bytes(b"0" * 4096)
    (vdir / "demo_video.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
    (vdir / "demo_video.VN.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nChao\n", encoding="utf-8")
    (vdir / "demo_video.VN.mp3").write_bytes(b"1" * 2048)
    (vdir / "demo_video.VN.mp4").write_bytes(b"2" * 8192)
    (vdir / "demo_video.VN.mp4.tmp").write_bytes(b"tmp")

    folders = local_data_scanner.scan_local_data_folders(
        tmp_path, known_market_codes={"VN"}
    )
    assert len(folders) == 1
    item = next(iter(folders.values()))
    assert item.folder_name == "demo_video"
    assert item.source_video == vdir / "demo_video.mp4"
    assert item.original_srt == vdir / "demo_video.srt"
    assert item.translated_srts == {"VN": vdir / "demo_video.VN.srt"}
    assert item.narration_mp3s == {"VN": vdir / "demo_video.VN.mp3"}
    assert item.rendered_mp4s == {"VN": vdir / "demo_video.VN.mp4"}


def test_rendered_file_is_never_taken_for_the_missing_source(tmp_path):
    vdir = tmp_path / "demo"
    vdir.mkdir()
    for name in ("demo.srt", "demo.VN.srt", "demo.VN.mp4"):
        (vdir / name).write_text("x", encoding="utf-8")

    item = local_data_scanner.scan_local_data_folders(tmp_path, known_market_codes={"VN"})["demo"]
    assert item.source_video is None
    assert item.original_srt == vdir / "demo.srt"
    assert item.translated_srts == {"VN": vdir / "demo.VN.srt"}
    assert item.rendered_mp4s == {"VN": vdir / "demo.VN.mp4"}


@pytest.mark.parametrize("name", ["demo.VN.mp4", "demo.VN.srt", "demo.VN.mp3"])
def test_folder_with_only_finished_files_stays_listed(tmp_path, name):
    vdir = tmp_path / "demo"
    vdir.mkdir()
    (vdir / name).write_text("x", encoding="utf-8")

    item = local_data_scanner.scan_local_data_folders(tmp_path, known_market_codes={"VN"})["demo"]
    assert (item.source_video, item.original_srt) == (None, None)
    found = {**item.translated_srts, **item.narration_mp3s, **item.rendered_mp4s}
    assert found == {"VN": vdir / name}


def test_is_task_visible_on_local_machine_hides_remote_only_tasks(tmp_path):
    vdir = tmp_path / "local_clip"
    vdir.mkdir()
    (vdir / "local_clip.mp4").write_bytes(b"0" * 1024)
    local_folders = local_data_scanner.scan_local_data_folders(tmp_path)

    local_done = SimpleNamespace(
        file_name="local_clip.mp4",
        resolved_output_folder_id="local_clip",
        target_output_folder_id="local_clip",
        status="completed",
        volume="vol-A",
    )
    remote_done = SimpleNamespace(
        file_name="old_machine_clip.mp4",
        resolved_output_folder_id="old_machine_clip",
        target_output_folder_id="old_machine_clip",
        status="completed",
        volume="vol-OTHER",
    )
    local_queued = SimpleNamespace(
        file_name="incoming.mp4",
        resolved_output_folder_id=None,
        target_output_folder_id="incoming",
        status="queued",
        volume="vol-A",
    )
    remote_queued = SimpleNamespace(
        file_name="remote_incoming.mp4",
        resolved_output_folder_id=None,
        target_output_folder_id="remote_incoming",
        status="queued",
        volume="vol-OTHER",
    )

    assert local_data_scanner.is_task_visible_on_local_machine(
        local_done, local_folders=local_folders, local_volume="vol-A"
    )
    assert not local_data_scanner.is_task_visible_on_local_machine(
        remote_done, local_folders=local_folders, local_volume="vol-A"
    )
    assert local_data_scanner.is_task_visible_on_local_machine(
        local_queued, local_folders=local_folders, local_volume="vol-A"
    )
    assert not local_data_scanner.is_task_visible_on_local_machine(
        remote_queued, local_folders=local_folders, local_volume="vol-A"
    )


class _InMemoryReconcileSession:
    def __init__(self, markets):
        self.markets = list(markets)
        self.batches = []
        self.tasks = []
        self.narrations = {}
        self.render_jobs = {}
        self.commits = 0

    def add(self, obj):
        if isinstance(obj, DubBatch):
            if obj.id is None:
                obj.id = uuid4()
            self.batches.append(obj)
        elif isinstance(obj, DubTask):
            if obj.id is None:
                obj.id = uuid4()
            self.tasks.append(obj)
        elif isinstance(obj, Narration):
            self.narrations[(obj.task_id, obj.market_id)] = obj
        elif isinstance(obj, RenderJob):
            self.render_jobs[(obj.task_id, obj.market_id)] = obj

    async def flush(self):
        return None

    async def commit(self):
        self.commits += 1

    async def get(self, model, key):
        if model is Narration:
            return self.narrations.get(key)
        if model is RenderJob:
            return self.render_jobs.get(key)
        if model is Market:
            return next((m for m in self.markets if m.id == key), None)
        return None

    async def execute(self, stmt):
        sql = str(stmt).lower()
        if "from public.markets" in sql:
            items = list(self.markets)
        elif "from public.dub_tasks" in sql:
            items = list(self.tasks)
        else:
            items = []
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: items))


@pytest.mark.asyncio
async def test_reconcile_local_data_imports_copied_folder_idempotently(tmp_path, monkeypatch):
    local_data_scanner.clear_scan_cache()
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))

    user_id = uuid4()
    market_id = uuid4()
    market = Market(
        id=market_id,
        user_id=user_id,
        code="VN",
        name="Vietnam",
        target_language="Vietnamese",
        chars_per_second=15.0,
        tts_speaking_rate=1.0,
        is_active=True,
    )
    store = _InMemoryReconcileSession([market])

    @asynccontextmanager
    async def session():
        yield store

    # Simulate a folder copied from another machine into /data
    vdir = tmp_path / "copied_vid"
    vdir.mkdir()
    (vdir / "copied_vid.mp4").write_bytes(b"0" * 4096)
    (vdir / "copied_vid.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
    (vdir / "copied_vid.VN.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nXin chao\n", encoding="utf-8")
    (vdir / "copied_vid.VN.mp3").write_bytes(b"1" * 2048)
    (vdir / "copied_vid.VN.mp4").write_bytes(b"2" * 8192)

    await local_data_scanner.reconcile_local_data_for_user(
        user_id, data_dir=tmp_path, force=True, session_factory=session
    )
    assert store.commits == 1
    # Run a second time to verify idempotency (no duplicate rows or extra commit)
    await local_data_scanner.reconcile_local_data_for_user(
        user_id, data_dir=tmp_path, force=True, session_factory=session
    )
    assert store.commits == 1

    assert len(store.tasks) == 1
    task = store.tasks[0]
    assert task.file_name == "copied_vid.mp4"
    assert task.status == "completed"
    assert task.translate_status == "completed"
    assert str(market_id) in task.market_translations
    assert task.market_translations[str(market_id)]["status"] == "completed"

    narr = store.narrations.get((task.id, market_id))
    assert narr is not None
    assert narr.state == "ready"

    rjob = store.render_jobs.get((task.id, market_id))
    assert rjob is not None
    assert rjob.state == "ready"
    assert rjob.output_path == str(vdir / "copied_vid.VN.mp4")

    # Verify Step 3 audio endpoint serves the exported MP3 for reconciled Narration(draft={})
    resp = await narration_api.audio((store, task, market))
    assert str(resp.path) == str(vdir / "copied_vid.VN.mp3")


def test_deduplicate_visible_tasks_hides_superseded_cancelled_duplicate_folder(tmp_path):
    from datetime import datetime, timezone

    vdir = tmp_path / "TT012410"
    vdir.mkdir()
    (vdir / "TT012410.mp4").write_bytes(b"0" * 1024)
    local_folders = local_data_scanner.scan_local_data_folders(tmp_path)

    cancelled_old = SimpleNamespace(
        id="t-cancelled",
        file_name="TT012410.mp4",
        resolved_output_folder_id="TT012410",
        target_output_folder_id="TT012410",
        status="cancelled",
        created_at=datetime(2026, 12, 11, 9, 45, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 11, 9, 45, tzinfo=timezone.utc),
    )
    completed_new = SimpleNamespace(
        id="t-completed",
        file_name="TT012410.mp4",
        resolved_output_folder_id="TT012410",
        target_output_folder_id="TT012410",
        status="completed",
        created_at=datetime(2026, 12, 11, 9, 46, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 11, 9, 54, tzinfo=timezone.utc),
    )
    unrelated_active = SimpleNamespace(
        id="t-uploading",
        file_name="other_new.mp4",
        resolved_output_folder_id=None,
        target_output_folder_id="other_new",
        status="uploading",
        created_at=datetime(2026, 12, 11, 9, 55, tzinfo=timezone.utc),
        updated_at=datetime(2026, 12, 11, 9, 55, tzinfo=timezone.utc),
    )

    result = local_data_scanner.deduplicate_visible_tasks(
        [cancelled_old, completed_new, unrelated_active],
        local_folders=local_folders,
    )
    assert [t.id for t in result] == ["t-completed", "t-uploading"]


def _market(code, *, active=True, updated=1, name=None, previous=()):
    return Market(
        previous_ids=[str(market.id) for market in previous],
        id=uuid4(),
        user_id=uuid4(),
        code=code,
        name=name or code,
        target_language=code,
        chars_per_second=8.0,
        tts_speaking_rate=1.0,
        is_active=active,
        updated_at=datetime(2026, 12, updated, tzinfo=timezone.utc),
    )


def test_previous_ids_point_to_the_market_in_use():
    merged = [_market("KR"), _market("KR")]
    kr, vi = _market("KR", previous=merged), _market("VI", active=False)
    markets = [kr, vi]

    assert market_lookup.canonical_markets(markets) == {"KR": kr, "VI": vi}
    assert market_lookup.replaced_market_ids(markets) == {str(old.id): str(kr.id) for old in merged}


async def _reconcile_one_video(tmp_path, monkeypatch, *, markets, target, files=(), narration=None, originals=True):
    """Run the real scanner on a temporary SQLite DB holding one task on market `target`."""
    local_data_scanner.clear_scan_cache()
    data_dir = tmp_path / "data"
    folder = data_dir / "clip"
    folder.mkdir(parents=True)
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(data_dir))
    (folder / "clip.mp4").write_bytes(b"video")
    srt = "1\n00:00:00,000 --> 00:00:01,000\nHi\n"
    (folder / "clip.srt").write_text(srt, encoding="utf-8")
    if not originals:
        (folder / "clip.mp4").unlink()
        (folder / "clip.srt").unlink()
    for name in files:
        (folder / name).write_text(srt, encoding="utf-8")

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'local.db').as_posix()}",
        execution_options={"schema_translate_map": {"public": None}},
    )
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.execute(text(ddl))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    @asynccontextmanager
    async def cloud():
        yield _InMemoryReconcileSession(markets)

    user_id, batch_id, task_id = uuid4(), uuid4(), uuid4()
    async with factory() as db:
        db.add(DubBatch(id=batch_id, user_id=user_id, total_files=1, output_mode="per_video", status="completed"))
        db.add(
            DubTask(
                id=task_id,
                batch_id=batch_id,
                user_id=user_id,
                file_name="clip.mp4",
                file_size=5,
                source_type="upload",
                target_output_folder_id="clip",
                resolved_output_folder_id="clip",
                status="completed",
                progress_pct=100,
                target_market_id=target.id,
                target_market_ids=[str(target.id)],
                market_translations={str(target.id): {"status": "completed", "note": "kept"}} if files else {},
            )
        )
        if narration is not None:
            now = datetime.now(timezone.utc)
            db.add(Narration(task_id=task_id, market_id=target.id, volume="local", version=3, **narration))
            db.add(
                RenderJob(
                    task_id=task_id, market_id=target.id, state="failed", progress_pct=0,
                    stage="done", created_at=now, updated_at=now,
                )
            )
        await db.commit()

    await local_data_scanner.reconcile_local_data_for_user(
        user_id, data_dir=data_dir, force=True, session_factory=factory, cloud_session_factory=cloud
    )
    async with factory() as db:
        task = await db.get(DubTask, task_id)
        narrations = list((await db.execute(select(Narration))).scalars().all())
        renders = list((await db.execute(select(RenderJob))).scalars().all())
    await engine.dispose()
    return task, narrations, renders


@pytest.mark.asyncio
async def test_reconcile_moves_video_and_edited_draft_to_canonical_market(tmp_path, monkeypatch):
    merged = _market("KR")
    active = _market("KR", previous=[merged])
    draft = {"lines": [{"text": "edited by hand"}]}
    task, narrations, renders = await _reconcile_one_video(
        tmp_path, monkeypatch, markets=[active], target=merged,
        files=["clip.KR.srt"], narration={"state": "review", "draft": draft},
    )
    assert task.target_market_id == active.id
    assert task.target_market_ids == [str(active.id)]
    assert task.market_translations == {str(active.id): {"status": "completed", "note": "kept"}}
    assert [(n.market_id, n.state, n.version, n.draft) for n in narrations] == [
        (active.id, "review", 3, draft)
    ]
    assert [r.market_id for r in renders] == [active.id]


@pytest.mark.asyncio
async def test_reconcile_keeps_target_of_video_without_files(tmp_path, monkeypatch):
    merged = _market("KR")
    active = _market("KR", previous=[merged])
    task, _, _ = await _reconcile_one_video(tmp_path, monkeypatch, markets=[active], target=merged)
    assert (task.target_market_id, task.target_market_ids) == (active.id, [str(active.id)])


@pytest.mark.asyncio
async def test_reconcile_keeps_a_market_whose_only_copy_is_paused(tmp_path, monkeypatch):
    paused = _market("VI", active=False, updated=1)
    task, _, _ = await _reconcile_one_video(tmp_path, monkeypatch, markets=[paused], target=paused)
    assert task.target_market_ids == [str(paused.id)]


@pytest.mark.asyncio
async def test_reconcile_keeps_video_that_only_has_its_rendered_file(tmp_path, monkeypatch):
    kr = _market("KR")
    task, _, renders = await _reconcile_one_video(
        tmp_path, monkeypatch, markets=[kr], target=kr, files=["clip.KR.mp4"], originals=False
    )
    assert task is not None and task.file_name == "clip.mp4"
    assert [(r.market_id, r.state) for r in renders] == [(kr.id, "ready")]


class _MergedMarketCase:
    """One video on a temporary SQLite DB whose rows sit on old copies of KR."""

    def __init__(self, factory, data_dir, markets, task_id, user_id):
        self.factory, self.data_dir, self.markets = factory, data_dir, markets
        self.task_id, self.user_id = task_id, user_id
        self.audio_dir = data_dir / ".narration" / str(task_id)

    async def add(self, *rows):
        async with self.factory() as db:
            db.add_all(rows)
            await db.commit()

    def narration(self, market, state, draft):
        return Narration(
            task_id=self.task_id, market_id=market.id, volume="local", version=1, state=state, draft=draft
        )

    def render(self, market, state):
        now = datetime.now(timezone.utc)
        return RenderJob(
            task_id=self.task_id, market_id=market.id, state=state, progress_pct=0,
            stage="done", created_at=now, updated_at=now,
        )

    async def set(self, model, market, **values):
        async with self.factory() as db:
            row = await db.get(model, (self.task_id, market.id))
            for name, value in values.items():
                setattr(row, name, value)
            await db.commit()

    async def set_task(self, **values):
        async with self.factory() as db:
            task = await db.get(DubTask, self.task_id)
            for name, value in values.items():
                setattr(task, name, value)
            await db.commit()

    async def scan(self):
        @asynccontextmanager
        async def cloud():
            yield _InMemoryReconcileSession(self.markets[-1:])

        await local_data_scanner.reconcile_local_data_for_user(
            self.user_id, data_dir=self.data_dir, force=True,
            session_factory=self.factory, cloud_session_factory=cloud,
        )
        async with self.factory() as db:
            task = await db.get(DubTask, self.task_id)
            narrations = {n.market_id: n for n in (await db.execute(select(Narration))).scalars().all()}
            renders = {r.market_id: r for r in (await db.execute(select(RenderJob))).scalars().all()}
        return task, narrations, renders


@pytest_asyncio.fixture
async def kr_case(tmp_path, monkeypatch):
    local_data_scanner.clear_scan_cache()
    data_dir = tmp_path / "data"
    folder = data_dir / "clip"
    folder.mkdir(parents=True)
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(data_dir))
    srt = "1\n00:00:00,000 --> 00:00:01,000\nHi\n"
    for name in ("clip.srt", "clip.KR.srt"):
        (folder / name).write_text(srt, encoding="utf-8")
    for name in ("clip.mp4", "clip.KR.mp3"):
        (folder / name).write_bytes(b"exported")
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'local.db').as_posix()}",
        execution_options={"schema_translate_map": {"public": None}},
    )
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.execute(text(ddl))
    # Two old copies, then the market they were merged into: the only one left in the cloud.
    markets = [_market("KR"), _market("KR")]
    markets.append(_market("KR", previous=markets))
    old = markets[0]
    batch_id = uuid4()
    case = _MergedMarketCase(
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False),
        data_dir, markets, uuid4(), uuid4(),
    )
    await case.add(
        DubBatch(id=batch_id, user_id=case.user_id, total_files=1, output_mode="per_video", status="completed")
    )
    await case.add(
        DubTask(
            id=case.task_id, batch_id=batch_id, user_id=case.user_id, file_name="clip.mp4", file_size=5,
            source_type="upload", target_output_folder_id="clip", resolved_output_folder_id="clip",
            status="completed", progress_pct=100, target_market_id=old.id, target_market_ids=[str(old.id)],
            market_translations={str(old.id): {"status": "completed"}},
        )
    )
    yield case
    await engine.dispose()


_EDITED = {"lines": [{"text": "edited by hand"}]}


@pytest.mark.asyncio
async def test_edited_draft_survives_scans_while_its_audio_is_generated(kr_case):
    old, _, used = kr_case.markets
    await kr_case.add(kr_case.narration(old, "running", _EDITED))
    task, narrations, _ = await kr_case.scan()
    assert set(narrations) == {old.id}
    assert task.target_market_ids == [str(old.id)]

    await kr_case.set(Narration, old, state="ready")
    task, narrations, _ = await kr_case.scan()
    assert {k: v.draft for k, v in narrations.items()} == {used.id: _EDITED}
    assert (task.target_market_id, task.target_market_ids) == (used.id, [str(used.id)])


@pytest.mark.asyncio
async def test_edited_draft_wins_over_empty_copies(kr_case):
    old, newer, used = kr_case.markets
    await kr_case.add(
        kr_case.narration(old, "ready", {}),
        kr_case.narration(newer, "review", _EDITED),
        kr_case.narration(used, "ready", {}),
    )
    _, narrations, _ = await kr_case.scan()
    assert {k: v.draft for k, v in narrations.items()} == {used.id: _EDITED}


@pytest.mark.asyncio
async def test_two_edited_drafts_are_both_kept(kr_case):
    old, _, used = kr_case.markets
    other = {"lines": [{"text": "edited by someone else"}]}
    await kr_case.add(kr_case.narration(old, "review", other), kr_case.narration(used, "review", _EDITED))
    await kr_case.scan()
    _, narrations, _ = await kr_case.scan()
    assert {k: v.draft for k, v in narrations.items()} == {old.id: other, used.id: _EDITED}


@pytest.mark.asyncio
async def test_queued_render_keeps_its_narration(kr_case):
    old, _, used = kr_case.markets
    await kr_case.add(kr_case.narration(old, "ready", _EDITED), kr_case.render(old, "queued"))
    _, narrations, renders = await kr_case.scan()
    assert (set(narrations), set(renders)) == ({old.id}, {old.id})

    await kr_case.set(RenderJob, old, state="ready")
    _, narrations, renders = await kr_case.scan()
    assert (set(narrations), set(renders)) == ({used.id}, {used.id})


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", ["translation", "video"])
async def test_target_market_is_stable_while_the_video_is_processed(kr_case, busy):
    old, _, used = kr_case.markets
    if busy == "translation":
        await kr_case.set_task(market_translations={str(old.id): {"status": "translating"}})
    else:
        await kr_case.set_task(status="transcribing")
    task, _, _ = await kr_case.scan()
    assert (task.target_market_id, task.target_market_ids) == (old.id, [str(old.id)])
    assert list(task.market_translations) == [str(old.id)]

    await kr_case.set_task(status="completed", market_translations={str(old.id): {"status": "completed"}})
    task, _, _ = await kr_case.scan()
    assert task.target_market_ids == list(task.market_translations) == [str(used.id)]


@pytest.mark.asyncio
async def test_audio_files_follow_the_moved_narration(kr_case):
    old, _, used = kr_case.markets
    audio = kr_case.audio_dir
    for market, content in ((old, b"fresh"), (used, b"stale")):
        cache = audio / ".cache" / str(market.id)
        cache.mkdir(parents=True)
        (audio / f"{market.id}.mp3").write_bytes(content)
        (cache / "qc_report.json").write_bytes(content)
    (audio / ".cache" / str(old.id) / "cue.flac").write_bytes(b"cue")
    await kr_case.add(kr_case.narration(old, "ready", _EDITED))
    await kr_case.scan()
    cache = audio / ".cache" / str(used.id)
    assert (audio / f"{used.id}.mp3").read_bytes() == b"fresh"
    assert (cache / "qc_report.json").read_bytes() == b"fresh"
    assert (cache / "cue.flac").read_bytes() == b"cue"
    assert not (audio / f"{old.id}.mp3").exists()


@pytest.mark.asyncio
async def test_stale_audio_is_not_served_when_the_moved_narration_has_no_file(kr_case):
    old, _, used = kr_case.markets
    kr_case.audio_dir.mkdir(parents=True)
    (kr_case.audio_dir / f"{used.id}.mp3").write_bytes(b"stale")
    await kr_case.add(kr_case.narration(old, "ready", _EDITED))
    await kr_case.scan()
    # Playback falls back to the exported clip.KR.mp3, the file render uses.
    assert not (kr_case.audio_dir / f"{used.id}.mp3").exists()


def test_folder_of_standalone_srt_files_is_never_a_video(tmp_path):
    root = tmp_path / "_SRT"
    (root / "phim").mkdir(parents=True)
    (root / "phim" / "phim.srt").write_text("x", encoding="utf-8")
    # Even with a video dropped in by mistake: deleting that "video" would delete every SRT file.
    (root / "_SRT.mp4").write_bytes(b"x")
    assert local_data_scanner.scan_local_data_folders(tmp_path) == {}
