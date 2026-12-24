from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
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


def _market(code, *, active, updated, name=None):
    return Market(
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


def test_canonical_market_prefers_active_then_newest():
    paused_new = _market("KR", active=False, updated=20)
    active_old = _market("kr", active=True, updated=1)
    paused_a = _market("VI", active=False, updated=2)
    paused_b = _market("VI", active=False, updated=3)
    markets = [paused_new, active_old, paused_b, paused_a]

    assert market_lookup.canonical_markets(markets) == {"KR": active_old, "VI": paused_b}
    assert market_lookup.replaced_market_ids(markets) == {
        str(paused_new.id): str(active_old.id),
        str(paused_a.id): str(paused_b.id),
    }


async def _reconcile_one_video(tmp_path, monkeypatch, *, markets, target, files=(), narration=None):
    """Run the real scanner on a temporary SQLite DB holding one task on market `target`."""
    local_data_scanner.clear_scan_cache()
    data_dir = tmp_path / "data"
    folder = data_dir / "clip"
    folder.mkdir(parents=True)
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(data_dir))
    (folder / "clip.mp4").write_bytes(b"video")
    srt = "1\n00:00:00,000 --> 00:00:01,000\nHi\n"
    (folder / "clip.srt").write_text(srt, encoding="utf-8")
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
    paused, active = _market("KR", active=False, updated=1), _market("KR", active=True, updated=2)
    draft = {"lines": [{"text": "edited by hand"}]}
    task, narrations, renders = await _reconcile_one_video(
        tmp_path, monkeypatch, markets=[paused, active], target=paused,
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
    paused, active = _market("KR", active=False, updated=1), _market("KR", active=True, updated=2)
    task, _, _ = await _reconcile_one_video(tmp_path, monkeypatch, markets=[paused, active], target=paused)
    assert (task.target_market_id, task.target_market_ids) == (active.id, [str(active.id)])


@pytest.mark.asyncio
async def test_reconcile_keeps_a_market_whose_only_copy_is_paused(tmp_path, monkeypatch):
    paused = _market("VI", active=False, updated=1)
    task, _, _ = await _reconcile_one_video(tmp_path, monkeypatch, markets=[paused], target=paused)
    assert task.target_market_ids == [str(paused.id)]
