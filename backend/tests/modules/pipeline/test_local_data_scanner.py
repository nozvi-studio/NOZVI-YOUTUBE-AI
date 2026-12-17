from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import router as narration_api
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.speakers import speaker_review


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
