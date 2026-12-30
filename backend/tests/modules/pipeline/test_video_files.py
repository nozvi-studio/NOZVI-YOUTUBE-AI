import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import local_data_scanner, transvoice_service, video_files
from backend.app.shared import video_activity

STEM = "Tập 1.5"
DRAFT = {"lines": [{"text": "sửa tay", "start": 0, "end": 900}]}


class _Case:
    """One finished video on a temporary SQLite DB and data folder."""

    def __init__(self, factory, data_dir, market, user_id, task_id):
        self.factory, self.data_dir, self.market = factory, data_dir, market
        self.user_id, self.task_id = user_id, task_id
        self.folder = data_dir / STEM
        self.dub = data_dir / ".narration" / str(task_id) / f"{market.id}.mp3"

    async def update(self, model, **values):
        key = self.task_id if model is DubTask else (self.task_id, self.market.id)
        async with self.factory() as db:
            row = await db.get(model, key)
            for name, value in values.items():
                setattr(row, name, value)
            await db.commit()

    async def rows(self):
        async with self.factory() as db:
            return (
                await db.get(DubTask, self.task_id),
                await db.get(Narration, (self.task_id, self.market.id)),
                await db.get(RenderJob, (self.task_id, self.market.id)),
            )

    async def add_task(self, folder_name, **values):
        """Another list row, with its own id, for a video kept in `folder_name`."""
        async with self.factory() as db:
            first = await db.get(DubTask, self.task_id)
            row = DubTask(**{
                "id": uuid4(), "batch_id": first.batch_id, "user_id": uuid4(), "file_name": first.file_name,
                "file_size": 1, "source_type": "upload", "target_output_folder_id": folder_name,
                "resolved_output_folder_id": folder_name, "status": "completed", "progress_pct": 100, **values,
            })
            db.add(row)
            await db.commit()
            return row.id

    async def busy(self):
        async with self.factory() as db:
            return await video_activity.busy_task_ids(db)

    async def list(self):
        async with self.factory() as db:
            return await video_files.list_task_files(self.user_id, self.task_id, db)

    async def delete(self, *names):
        async with self.factory() as db:
            return await video_files.delete_task_files(self.user_id, self.task_id, list(names), db)

    async def scan(self, factory=None):
        @asynccontextmanager
        async def cloud():
            yield _Markets([self.market])

        await local_data_scanner.reconcile_local_data_for_user(
            self.user_id, data_dir=self.data_dir, force=True,
            session_factory=factory or self.factory, cloud_session_factory=cloud,
        )


class _Markets:
    def __init__(self, markets):
        self.markets = markets

    async def execute(self, _stmt):
        return self

    def scalars(self):
        return self

    def all(self):
        return self.markets


def _lock_file(monkeypatch, locked):
    """Behave like Windows does for a file open in another program."""
    for method in ("unlink", "rename", "replace"):
        def guarded(path, *args, _real=getattr(Path, method), **kwargs):
            if path == locked:
                raise PermissionError("in use")
            return _real(path, *args, **kwargs)

        monkeypatch.setattr(Path, method, guarded)


@pytest_asyncio.fixture
async def case(tmp_path, monkeypatch):
    local_data_scanner.clear_scan_cache()
    data_dir = tmp_path / "data"
    folder = data_dir / STEM
    folder.mkdir(parents=True)
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path / "ws"))
    for suffix in (".mp4", ".srt", ".score.json", ".KR.srt", ".KR.mp3", ".KR.mp4", ".instrumental.m4a"):
        (folder / f"{STEM}{suffix}").write_text("0123456789", encoding="utf-8")

    engine = local_db.create_sqlite_local_engine(tmp_path / "local.db")
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.execute(text(ddl))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    market = Market(
        id=uuid4(), user_id=uuid4(), code="KR", name="KR", target_language="ko", previous_ids=[],
        chars_per_second=8.0, tts_speaking_rate=1.0, is_active=True, updated_at=datetime.now(timezone.utc),
    )

    async def markets():
        return [market]

    async def no_event_log(*_args, **_kwargs):
        return None

    events = []

    async def capture_event(_db, payload, *_args):
        events.append(payload)

    monkeypatch.setattr(video_files.batch_state.sse_hub, "emit_pg_notify", capture_event)
    monkeypatch.setattr(video_files, "_load_markets", markets)
    monkeypatch.setattr(video_files.transvoice_logs, "safe_record_event_log", no_event_log)

    user_id, batch_id, task_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    mid = str(market.id)
    async with factory() as db:
        db.add(DubBatch(id=batch_id, user_id=user_id, total_files=1, output_mode="per_video", status="completed"))
        await db.flush()
        db.add(DubTask(
            id=task_id, batch_id=batch_id, user_id=user_id, file_name=f"{STEM}.mp4", file_size=10,
            source_type="upload", target_output_folder_id=STEM, resolved_output_folder_id=STEM,
            status="completed", progress_pct=100, target_market_id=market.id, target_market_ids=[mid],
            market_translations={mid: {"status": "completed", "progressPct": 100}},
            translate_status="completed", translate_progress_pct=100, translated_srt_path=f"{STEM}/{STEM}.KR.srt",
        ))
        await db.flush()
        db.add(Narration(task_id=task_id, market_id=market.id, volume="local", version=1, state="ready", draft=DRAFT))
        db.add(RenderJob(
            task_id=task_id, market_id=market.id, state="ready", progress_pct=100, stage="done",
            output_path=str(folder / f"{STEM}.KR.mp4"), created_at=now, updated_at=now,
        ))
        await db.commit()
    made = _Case(factory, data_dir, market, user_id, task_id)
    made.events = events
    made.dub.parent.mkdir(parents=True)
    made.dub.write_text("0123456789", encoding="utf-8")
    yield made
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "values"), [
    (DubTask, {"status": "queued"}),
    (DubTask, {"status": "uploading"}),
    (DubTask, {"status": "transcribing"}),
    (DubTask, {"market_translations": {"any": {"status": "translating"}}}),
    (Narration, {"state": "running"}),
    (RenderJob, {"state": "separating"}),
])
async def test_busy_task_ids(case, model, values):
    assert await case.busy() == set()
    await case.update(model, **values)
    assert await case.busy() == {case.task_id}


@pytest.mark.asyncio
async def test_list_shows_every_finished_file_with_its_kind(case):
    (case.folder / f"{STEM}.KR.mp4.part").write_text("x")
    (case.folder / f"{STEM}.KR.1a2b.tmp.mp4").write_text("x")
    (case.folder / ".hidden").write_text("x")
    (case.folder / "sub").mkdir()
    (case.folder / f"{STEM}.inpaint.ab12.mp4").write_text("x")
    listed = await case.list()
    assert [(f.name.removeprefix(STEM), f.kind, f.market_code) for f in listed.files] == [
        (".mp4", "source", None),
        (".srt", "srt", None),
        (".KR.srt", "translation", "KR"),
        (".KR.mp3", "narration", "KR"),
        (".KR.mp4", "render", "KR"),
        (".instrumental.m4a", "stem", None),
        (".inpaint.ab12.mp4", "other", None),
        (".score.json", "other", None),
    ]
    # The narration also has an internal copy that goes away with it.
    assert next(f for f in listed.files if f.kind == "narration").size_bytes == 20
    assert listed.total_bytes == sum(f.size_bytes for f in listed.files)


@pytest.mark.asyncio
async def test_files_are_recognised_when_the_upload_name_was_cleaned_up(case):
    # An uploaded "Phim _ hay_.mp4" is stored as "Phim _ hay.*".
    await case.update(
        DubTask, file_name="Phim _ hay_.mp4", target_output_folder_id="Phim _ hay", resolved_output_folder_id="Phim _ hay"
    )
    folder = case.data_dir / "Phim _ hay"
    folder.mkdir()
    for suffix in (".mp4", ".srt", ".KR.srt"):
        (folder / f"Phim _ hay{suffix}").write_text("x")
    (folder / "Phim _ hay_.KR.mp3").write_text("x")
    assert [(f.kind, f.market_code) for f in (await case.list()).files] == [
        ("source", None), ("srt", None), ("translation", "KR"), ("narration", "KR"),
    ]


@pytest.mark.asyncio
async def test_deleting_the_source_keeps_every_step(case):
    result = await case.delete(f"{STEM}.mp4")
    assert result.deleted == [f"{STEM}.mp4"] and result.failed == [] and result.freed_bytes == 10
    task, narration, render = await case.rows()
    assert (task.status, task.translate_status, narration.state, render.state) == (
        "completed", "completed", "ready", "ready",
    )
    await case.scan()
    task, narration, render = await case.rows()
    assert task.file_name == f"{STEM}.mp4"
    assert (task.status, narration.state, render.state) == ("completed", "ready", "ready")


@pytest.mark.asyncio
async def test_deleting_the_original_subtitle_lets_it_be_read_again(case):
    await case.delete(f"{STEM}.srt")
    assert not (case.folder / f"{STEM}.score.json").exists()
    await case.scan()
    task, narration, _ = await case.rows()
    assert (task.status, task.progress_pct, task.srt_quality) == ("cancelled", 0, None)
    assert (task.translate_status, narration.state) == ("completed", "ready")


@pytest.mark.asyncio
async def test_deleting_a_translation_marks_that_market_untranslated(case):
    await case.delete(f"{STEM}.KR.srt")
    await case.scan()
    task, narration, render = await case.rows()
    assert task.market_translations == {}
    assert (task.translate_status, task.translate_progress_pct, task.translated_srt_path) == ("idle", 0, None)
    assert task.target_market_ids == [str(case.market.id)]
    assert (narration.state, render.state) == ("ready", "ready")


@pytest.mark.asyncio
async def test_deleting_the_narration_keeps_the_edited_lines(case):
    result = await case.delete(f"{STEM}.KR.mp3")
    assert result.freed_bytes == 20 and not case.dub.exists()
    await case.scan()
    _, narration, render = await case.rows()
    assert (narration.state, narration.draft) == ("review", DRAFT)
    assert render.state == "ready"


@pytest.mark.asyncio
async def test_deleting_a_narration_without_lines_forgets_it(case):
    await case.update(Narration, draft={})
    await case.delete(f"{STEM}.KR.mp3")
    _, narration, _ = await case.rows()
    assert narration is None
    assert [e["state"] for e in case.events if e["event"] == "narration_update"] == ["new"]


@pytest.mark.asyncio
async def test_open_screens_are_told_which_steps_changed(case):
    await case.delete(f"{STEM}.KR.mp3", f"{STEM}.KR.mp4")
    told = {(e["event"], e.get("marketId"), e.get("state")) for e in case.events}
    mid = str(case.market.id)
    assert {("narration_update", mid, "review"), ("render_update", mid, "deleted")} <= told


@pytest.mark.asyncio
async def test_deleting_the_rendered_video_allows_a_new_render(case):
    await case.delete(f"{STEM}.KR.mp4")
    await case.scan()
    _, narration, render = await case.rows()
    assert render is None and narration.state == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["../x.txt", "sub/a.srt", "sub", ".hidden", "gone.srt", "", "."])
async def test_only_listed_files_can_be_deleted(case, name):
    (case.data_dir / "x.txt").write_text("keep")
    (case.folder / "sub").mkdir()
    (case.folder / "sub" / "a.srt").write_text("keep")
    (case.folder / ".hidden").write_text("keep")
    before = sorted(p for p in case.data_dir.rglob("*"))
    with pytest.raises(HTTPException) as err:
        await case.delete(f"{STEM}.KR.mp4", name)
    assert err.value.status_code == 409
    assert sorted(p for p in case.data_dir.rglob("*")) == before


@pytest.mark.asyncio
async def test_busy_video_is_refused(case):
    await case.update(RenderJob, state="mixing")
    with pytest.raises(HTTPException) as err:
        await case.delete(f"{STEM}.mp4")
    assert err.value.status_code == 409 and (case.folder / f"{STEM}.mp4").exists()


@pytest.mark.asyncio
async def test_file_in_use_is_reported_and_keeps_its_state(case, monkeypatch):
    _lock_file(monkeypatch, case.folder / f"{STEM}.KR.mp4")
    result = await case.delete(f"{STEM}.KR.mp4", f"{STEM}.KR.srt")
    assert (result.deleted, result.failed) == ([f"{STEM}.KR.srt"], [f"{STEM}.KR.mp4"])
    task, _, render = await case.rows()
    assert render.state == "ready" and task.translate_status == "idle"


@pytest.mark.asyncio
async def test_market_list_is_required_only_for_market_files(case, monkeypatch):
    async def offline():
        raise OSError("offline")

    monkeypatch.setattr(video_files, "_load_markets", offline)
    assert len((await case.list()).files) == 7
    with pytest.raises(HTTPException) as err:
        await case.delete(f"{STEM}.KR.srt", f"{STEM}.mp4")
    assert err.value.status_code == 503 and (case.folder / f"{STEM}.mp4").exists()
    assert (await case.delete(f"{STEM}.mp4")).deleted == [f"{STEM}.mp4"]


@pytest.mark.asyncio
async def test_copied_folder_never_touches_the_original(case):
    copy = case.data_dir / "Ban sao"
    copy.mkdir()
    (copy / f"{STEM}.mp4").write_text("copy")
    copy_id = await case.add_task("Ban sao")
    before = sorted(case.folder.iterdir())
    async with case.factory() as db:
        listed = await video_files.list_task_files(case.user_id, copy_id, db)
        assert [(f.name, f.kind, f.size_bytes) for f in listed.files] == [(f"{STEM}.mp4", "source", 4)]
        await video_files.delete_task_files(case.user_id, copy_id, [f"{STEM}.mp4"], db)
    assert sorted(case.folder.iterdir()) == before and list(copy.iterdir()) == []


@pytest.mark.asyncio
async def test_rows_sharing_a_folder_are_checked_and_reset_together(case):
    sibling = await case.add_task(STEM, status="transcribing")
    with pytest.raises(HTTPException) as err:
        await case.delete(f"{STEM}.srt")
    assert err.value.status_code == 409 and (case.folder / f"{STEM}.srt").exists()
    async with case.factory() as db:
        (await db.get(DubTask, sibling)).status = "completed"
        await db.commit()
    await case.delete(f"{STEM}.srt")
    async with case.factory() as db:
        assert (await db.get(DubTask, sibling)).status == "cancelled"


@pytest.mark.asyncio
async def test_work_started_during_the_market_lookup_is_seen(case, monkeypatch):
    async def slow_markets():
        await case.update(RenderJob, state="mixing")
        return [case.market]

    monkeypatch.setattr(video_files, "_load_markets", slow_markets)
    with pytest.raises(HTTPException) as err:
        await case.delete(f"{STEM}.KR.mp4")
    assert err.value.status_code == 409 and (case.folder / f"{STEM}.KR.mp4").exists()


@pytest.mark.asyncio
async def test_a_refresh_during_deletion_does_not_bring_steps_back(case, monkeypatch):
    real = local_data_scanner.scan_local_data_folders
    normal_factory = case.factory
    deletions = []

    def scan(*args, **kwargs):
        found = real(*args, **kwargs)
        if kwargs.get("known_market_codes") and not deletions:
            deletions.append(asyncio.ensure_future(case.delete(f"{STEM}.KR.mp4", f"{STEM}.KR.srt")))
        return found

    class SlowSession(AsyncSession):
        async def execute(self, *args, **kwargs):
            # Give the deletion every chance to finish between the scan and the writes.
            if deletions and not deletions[0].done():
                await asyncio.wait(deletions, timeout=0.5)
            return await super().execute(*args, **kwargs)

    monkeypatch.setattr(local_data_scanner, "scan_local_data_folders", scan)
    scanner_factory = async_sessionmaker(normal_factory.kw["bind"], class_=SlowSession, expire_on_commit=False)
    await case.scan(scanner_factory)
    await deletions[0]
    await case.scan()
    task, _, render = await case.rows()
    assert render is None and task.translate_status == "idle"


@pytest.mark.asyncio
async def test_files_come_back_when_the_new_state_cannot_be_saved(case, monkeypatch):
    before = sorted(p.name for p in case.folder.iterdir())

    async def broken(*_args):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(video_files, "_reset_step", broken)
    with pytest.raises(RuntimeError):
        await case.delete(f"{STEM}.KR.mp4", f"{STEM}.KR.mp3")
    assert sorted(p.name for p in case.folder.iterdir()) == before and case.dub.exists()
    _, narration, render = await case.rows()
    assert (narration.state, render.state) == ("ready", "ready")


@pytest.mark.asyncio
async def test_narration_whose_internal_copy_is_in_use_is_not_deleted(case, monkeypatch):
    _lock_file(monkeypatch, case.dub)
    result = await case.delete(f"{STEM}.KR.mp3")
    assert (result.deleted, result.failed) == ([], [f"{STEM}.KR.mp3"])
    assert (case.folder / f"{STEM}.KR.mp3").exists() and case.dub.exists()
    assert (await case.rows())[1].state == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("left", [f"{STEM}.instrumental.m4a", "ghi chú.txt"])
async def test_edited_lines_survive_while_any_file_is_left(case, left):
    (case.folder / left).write_text("x")
    (case.data_dir / "other").mkdir()
    (case.data_dir / "other" / "other.mp4").write_text("x")
    await case.delete(*[f.name for f in (await case.list()).files if f.name != left])
    await case.scan()
    task, narration, _ = await case.rows()
    assert task is not None and (narration.state, narration.draft) == ("review", DRAFT)


@pytest.mark.asyncio
async def test_folder_with_unrelated_files_is_not_adopted_as_a_video(case):
    (case.data_dir / "ghi chep").mkdir()
    (case.data_dir / "ghi chep" / "a.txt").write_text("x")
    await case.scan()
    async with case.factory() as db:
        assert len((await db.execute(select(DubTask))).scalars().all()) == 1


def test_inpaint_cache_is_never_taken_for_the_source(tmp_path):
    folder = tmp_path / "X"
    folder.mkdir()
    for name in ("X.inpaint.ab12.mp4", "X.srt", "X.KR.mp4"):
        (folder / name).write_text("x")
    item = local_data_scanner.scan_local_data_folders(tmp_path, known_market_codes={"KR"})["x"]
    assert item.source_video is None and item.original_srt == folder / "X.srt" and set(item.rendered_mp4s) == {"KR"}


async def _delete_video(case, task_id=None, user_id=None):
    async with case.factory() as db:
        return await transvoice_service.delete_task(user_id or case.user_id, task_id or case.task_id, db)


async def _task_ids(case):
    async with case.factory() as db:
        return set((await db.execute(select(DubTask.id))).scalars().all())


@pytest.mark.asyncio
async def test_deleting_a_copied_video_keeps_the_original(case):
    copy = case.data_dir / "Ban sao"
    copy.mkdir()
    (copy / f"{STEM}.mp4").write_text("copy")
    copy_id = await case.add_task("Ban sao")
    before = sorted(case.folder.iterdir())
    await _delete_video(case, copy_id)
    assert sorted(case.folder.iterdir()) == before and not copy.exists()
    assert await _task_ids(case) == {case.task_id}


@pytest.mark.asyncio
async def test_deleting_a_video_removes_files_and_hidden_duplicate_rows(case):
    await case.add_task(STEM, status="failed")
    result = await _delete_video(case)
    assert result.deleted and result.batch_deleted
    assert not case.folder.exists() and not case.dub.parent.exists()
    assert await _task_ids(case) == set() and (await case.rows())[1:] == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "values"), [
    (DubTask, {"status": "transcribing"}),
    (DubTask, {"translate_status": "translating"}),
    (Narration, {"state": "running"}),
    (RenderJob, {"state": "mixing"}),
])
async def test_video_being_processed_cannot_be_deleted(case, model, values):
    await case.update(model, **values)
    with pytest.raises(HTTPException) as err:
        await _delete_video(case)
    assert err.value.status_code == 409 and len(list(case.folder.iterdir())) == 7
    assert await _task_ids(case) == {case.task_id}


@pytest.mark.asyncio
async def test_waiting_video_can_be_removed(case):
    await case.update(DubTask, status="queued")
    await _delete_video(case)
    assert not case.folder.exists() and await _task_ids(case) == set()


@pytest.mark.asyncio
async def test_dropping_an_upload_keeps_the_finished_video_of_the_same_name(case):
    upload = await case.add_task(STEM, status="uploading")
    await _delete_video(case, upload)
    assert len(list(case.folder.iterdir())) == 7 and await _task_ids(case) == {case.task_id}


@pytest.mark.asyncio
async def test_files_stay_when_removing_the_row_fails(case, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(AsyncSession, "commit", broken)
    with pytest.raises(RuntimeError):
        await _delete_video(case)
    assert len(list(case.folder.iterdir())) == 7 and case.dub.exists()


@pytest.mark.asyncio
async def test_a_scan_does_not_end_the_wait_for_the_character_table(case):
    # Translated before, then put into a film: the old subtitle file is still on the disk.
    mid = str(case.market.id)
    await case.update(
        DubTask, translate_status="waiting_names", market_translations={mid: {"status": "waiting_names"}}
    )
    await case.scan()
    task, _narration, _render = await case.rows()
    assert (task.translate_status, task.market_translations[mid]["status"]) == ("waiting_names", "waiting_names")


@pytest.mark.asyncio
async def test_the_character_file_is_listed_and_can_be_deleted(case):
    name = f"{STEM}.KR.csv"
    (case.folder / name).write_text("x", encoding="utf-8")
    assert name in [item.name for item in (await case.list()).files]
    await case.delete(name)
    assert not (case.folder / name).exists()
