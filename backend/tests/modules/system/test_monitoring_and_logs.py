from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient

from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubTask, TransvoiceEventLog
from backend.app.modules.pipeline import monitoring_service
from backend.app.modules.pipeline import transvoice_logs


def _make_profile(role: str = "member") -> Profile:
    return Profile(
        id=uuid.uuid4(),
        email=f"{role}@nozvi.test",
        full_name="Test User",
        role=role,
        is_active=True,
    )


def test_collect_system_resources_returns_expected_keys():
    res = monitoring_service.collect_system_resources(force_refresh=True)
    for key in (
        "cpuPercent",
        "cpuCores",
        "ramUsedBytes",
        "ramTotalBytes",
        "ramPercent",
        "diskUsedBytes",
        "diskTotalBytes",
        "diskFreeBytes",
        "diskPercent",
        "workspaceBytes",
    ):
        assert key in res
    assert res["cpuCores"] >= 1
    assert res["diskTotalBytes"] >= 0


def test_extract_active_job_metrics_maps_dub_task_phases():
    task_id = uuid.uuid4()
    transcribing_task = SimpleNamespace(
        id=task_id,
        file_name="Tap_01.mp4",
        source_type="gdrive",
        status="transcribing",
        progress_pct=65,
        file_size=123456789,
    )
    payload = monitoring_service.extract_active_job_metrics(
        transcribing_task,
        completed_chunks=3,
        total_chunks=6,
    )
    assert payload["id"] == str(task_id)
    assert payload["title"] == "Tap_01.mp4"
    assert payload["phase"] == "extracting"
    assert payload["srtProgress"] == 65
    assert payload["completedChunks"] == 3
    assert payload["totalChunks"] == 6
    assert "3/6" in payload["srtStageLabel"]


def test_record_event_log_normalizes_invalid_level():
    import asyncio

    added: list[object] = []

    class FakeSession:
        def add(self, obj: object) -> None:
            added.append(obj)

        async def flush(self) -> None:
            return None

    async def _run() -> TransvoiceEventLog:
        return await transvoice_logs.record_event_log(
            FakeSession(),  # type: ignore[arg-type]
            level="UNKNOWN",
            event_type="task_started",
            message="  Bat dau xu ly  ",
            task_id=uuid.uuid4(),
            actor_id=uuid.uuid4(),
            metadata={"source": "gdrive"},
        )

    entry = asyncio.run(_run())
    assert entry.level == "info"
    assert entry.message == "Bat dau xu ly"
    assert len(added) == 1


def test_monitoring_and_logs_endpoints_return_structured_payloads():
    profile = _make_profile(role="admin")
    task_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    fake_task = DubTask(
        id=task_id,
        batch_id=uuid.uuid4(),
        user_id=profile.id,
        file_name="Demo_Video.mp4",
        file_size=1024 * 1024 * 50,
        source_type="gdrive",
        target_output_folder_id="folder-1",
        create_video_subfolder=True,
        status="transcribing",
        progress_pct=42,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        # NOT NULL JSON columns a real insert fills with their defaults.
        target_market_ids=[],
        market_translations={},
        created_at=now,
        updated_at=now,
    )
    fake_log = TransvoiceEventLog(
        id=uuid.uuid4(),
        task_id=task_id,
        actor_id=profile.id,
        level="success",
        event_type="task_completed",
        message="Hoan tat tach phu de SRT",
        metadata_json={"chunks": 4},
        created_at=now,
    )

    class FakeResult:
        def __init__(self, scalar_val=None, rows=None, scalars_val=None):
            self._scalar = scalar_val
            self._rows = rows or []
            self._scalars = scalars_val or []

        def scalar(self):
            return self._scalar

        def all(self):
            return self._rows

        def scalars(self):
            class _Scalars:
                def __init__(self, items):
                    self._items = items

                def all(self):
                    return self._items

            return _Scalars(self._scalars)

    class FakeDb:
        def __init__(self):
            self.call_idx = 0

        async def execute(self, stmt, _params=None):
            sql = str(stmt)
            if "count(" in sql.lower() and "transvoice_event_logs" in sql.lower():
                return FakeResult(scalar_val=1)
            if "transvoice_event_logs" in sql.lower():
                return FakeResult(
                    rows=[(fake_log, "Demo_Video.mp4", profile.email, profile.full_name)]
                )
            if "dub_task_chunks" in sql.lower():
                return FakeResult(rows=[(task_id, 5, 2)])
            # Monitoring also reports translate / TTS / render stages; none are active here.
            if (
                "translate_status in (" in sql.lower()
                or "narrations" in sql.lower()
                or "render_jobs" in sql.lower()
            ):
                return FakeResult()
            return FakeResult(scalars_val=[fake_task])

        async def rollback(self):
            return None

    async def _override_db():
        yield FakeDb()

    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_db] = _override_db
    # Task/narration/render state is served from the local state DB.
    app.dependency_overrides[get_local_db] = _override_db
    try:
        client = TestClient(app)

        mon_resp = client.get("/api/v1/transvoice/monitoring")
        assert mon_resp.status_code == 200
        mon_data = mon_resp.json()
        assert mon_data["summary"]["activeCount"] == 1
        assert mon_data["summary"]["extractingCount"] == 1
        assert mon_data["activeJobs"][0]["title"] == "Demo_Video.mp4"
        assert mon_data["activeJobs"][0]["completedChunks"] == 2
        assert mon_data["activeJobs"][0]["totalChunks"] == 5

        logs_resp = client.get("/api/v1/transvoice/logs?page=1&pageSize=20&level=success")
        assert logs_resp.status_code == 200
        logs_data = logs_resp.json()
        assert logs_data["total"] == 1
        assert len(logs_data["items"]) == 1
        assert logs_data["items"][0]["videoTitle"] == "Demo_Video.mp4"
        assert logs_data["items"][0]["level"] == "success"
        assert logs_data["items"][0]["actorEmail"] == profile.email
        assert logs_data["items"][0]["actorName"] == profile.full_name
    finally:
        app.dependency_overrides.clear()


def test_local_data_folder_sanitization_and_srt_download_endpoint(tmp_path, monkeypatch):
    from backend.app.core import config as config_module
    from backend.app.shared import media_processor

    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))

    assert media_processor.sanitize_output_basename("CON.mp4") == "video_CON"
    assert media_processor.sanitize_output_basename("../../secret/Tap 01?.mp4") == "Tap 01"

    profile = _make_profile(role="member")
    task_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    fake_task = DubTask(
        id=task_id,
        batch_id=uuid.uuid4(),
        user_id=profile.id,
        file_name="Tap_02_Demo.mp4",
        file_size=2048,
        source_type="upload",
        target_output_folder_id="Tap_02_Demo",
        resolved_output_folder_id="Tap_02_Demo",
        create_video_subfolder=True,
        status="completed",
        progress_pct=100,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        # NOT NULL JSON columns a real insert fills with their defaults.
        target_market_ids=[],
        market_translations={},
        created_at=now,
        updated_at=now,
    )

    srt_file = tmp_path / "data" / "Tap_02_Demo" / "Tap_02_Demo.srt"
    srt_file.parent.mkdir(parents=True, exist_ok=True)
    srt_file.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chao\n", encoding="utf-8")

    class FakeSrtDb:
        async def execute(self, _stmt):
            class _Res:
                def scalar_one_or_none(self):
                    return fake_task

            return _Res()

    async def _override_db():
        yield FakeSrtDb()

    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_db] = _override_db
    # Task/narration/render state is served from the local state DB.
    app.dependency_overrides[get_local_db] = _override_db
    try:
        client = TestClient(app)
        resp = client.get(f"/api/v1/transvoice/tasks/{task_id}/srt")
        assert resp.status_code == 200
        assert "Xin chao" in resp.text
        assert "Tap_02_Demo.srt" in resp.headers.get("content-disposition", "")
    finally:
        app.dependency_overrides.clear()


def test_patch_and_delete_task_crud_endpoints(tmp_path, monkeypatch):
    from backend.app.core import config as config_module
    from backend.app.models.transvoice import DubBatch

    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))

    profile = _make_profile(role="member")
    now = datetime.now(timezone.utc)
    batch_id = uuid.uuid4()
    task_id = uuid.uuid4()
    batch = DubBatch(
        id=batch_id,
        user_id=profile.id,
        total_files=1,
        output_mode="per_video",
        default_output_folder_name="data",
        status="completed",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=task_id,
        batch_id=batch_id,
        user_id=profile.id,
        file_name="Old_Name.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="Old_Name",
        resolved_output_folder_id="Old_Name",
        create_video_subfolder=True,
        status="completed",
        progress_pct=100,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        # NOT NULL JSON columns a real insert fills with their defaults.
        target_market_ids=[],
        market_translations={},
        created_at=now,
        updated_at=now,
    )

    old_dir = tmp_path / "data" / "Old_Name"
    old_dir.mkdir(parents=True, exist_ok=True)
    (old_dir / "Old_Name.mp4").write_bytes(b"mp4")
    (old_dir / "Old_Name.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")

    class FakeCrudDb:
        def __init__(self):
            self.tasks = [task]
            self.batches = [batch]

        def add(self, _obj):
            return None

        async def delete(self, obj):
            if obj in self.tasks:
                self.tasks.remove(obj)
            if obj in self.batches:
                self.batches.remove(obj)

        async def flush(self):
            return None

        async def commit(self):
            return None

        async def refresh(self, _obj):
            return None

        async def get(self, model, key):
            return next((b for b in self.batches if model is DubBatch and b.id == key), None)

        async def execute(self, stmt, _params=None):
            sql = str(stmt).lower()
            if "from public.dub_batches" in sql:
                items = list(self.batches)
            elif "from public.dub_tasks" in sql:
                if "!=" in sql or "<>" in sql:
                    items = [t for t in self.tasks if t.id != task_id]
                else:
                    items = list(self.tasks)
            else:
                items = []

            class _Res:
                def all(self):
                    return items

                def scalar_one_or_none(self):
                    return items[0] if items else None

                def scalars(self):
                    class _S:
                        def all(self):
                            return items

                    return _S()

            return _Res()

    fake_db = FakeCrudDb()

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_db] = _override_db
    # Task/narration/render state is served from the local state DB.
    app.dependency_overrides[get_local_db] = _override_db
    try:
        client = TestClient(app)

        # Rename via PATCH
        patch_resp = client.patch(
            f"/api/v1/transvoice/tasks/{task_id}",
            json={"fileName": "New_Name"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["fileName"] == "New_Name.mp4"
        assert not old_dir.exists()
        assert (tmp_path / "data" / "New_Name" / "New_Name.mp4").is_file()
        assert (tmp_path / "data" / "New_Name" / "New_Name.srt").is_file()

        # Delete via DELETE
        del_resp = client.delete(f"/api/v1/transvoice/tasks/{task_id}")
        assert del_resp.status_code == 200
        del_body = del_resp.json()
        assert del_body["deleted"] is True
        assert del_body["batchDeleted"] is True
        assert not (tmp_path / "data" / "New_Name").exists()
        assert fake_db.tasks == []
        assert fake_db.batches == []
    finally:
        app.dependency_overrides.clear()


def test_live_transfer_and_srt_telemetry_roundtrip_and_expiry(tmp_path, monkeypatch):
    import time
    from backend.app.core import config as config_module

    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path / "ws"))
    task_id = uuid.uuid4()
    now_epoch = time.time()

    monitoring_service.record_task_telemetry(
        task_id,
        phase="uploading",
        speed_bps=25.5 * 1024 * 1024,
        downloaded_bytes=120 * 1024 * 1024,
        total_bytes=500 * 1024 * 1024,
        eta_seconds=15,
        now_epoch=now_epoch,
    )
    upload_task = SimpleNamespace(
        id=task_id,
        file_name="Big_Video.mp4",
        source_type="upload",
        status="uploading",
        progress_pct=5,
        file_size=500 * 1024 * 1024,
    )
    metrics = monitoring_service.extract_active_job_metrics(upload_task)
    assert metrics["phase"] == "uploading"
    assert metrics["speedBps"] > 25 * 1024 * 1024
    assert metrics["downloadedBytes"] == 120 * 1024 * 1024
    assert metrics["etaSeconds"] == 15

    # Stale telemetry (>25s) must expire cleanly
    stale = monitoring_service.read_task_telemetry(task_id, now_epoch=now_epoch + 30.0)
    assert stale is None

    # Clear removes file cleanly
    monitoring_service.clear_task_telemetry(task_id)
    assert monitoring_service.read_task_telemetry(task_id, now_epoch=now_epoch) is None


def test_parallel_range_drive_download_reassembles_exact_bytes(tmp_path, monkeypatch):
    import asyncio
    import httpx
    from backend.app.core import config as config_module
    from backend.app.modules.drive import drive_client
    from backend.app.modules.drive import drive_download

    payload = bytes((i % 251) for i in range(64 * 1024))
    seen_ranges: list[str] = []

    monkeypatch.setattr(config_module.settings, "DRIVE_DOWNLOAD_PARALLEL_STREAMS", 4)
    monkeypatch.setattr(drive_download, "_PARALLEL_DOWNLOAD_MIN_BYTES", 1024)
    monkeypatch.setattr(drive_download, "_DOWNLOAD_CHUNK_BYTES", 4096)

    class _FakeResp:
        def __init__(self, start: int, end: int):
            self.status_code = 206
            self.headers = {
                "content-length": str(end - start + 1),
                "content-range": f"bytes {start}-{end}/{len(payload)}",
            }
            self._slice = payload[start : end + 1]
            self.request = httpx.Request("GET", "https://www.googleapis.com/drive/v3/files/abc")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def aiter_bytes(self):
            for offset in range(0, len(self._slice), 2048):
                yield self._slice[offset : offset + 2048]

    class _FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        def stream(self, _method, _url, headers=None):
            rng = (headers or {}).get("Range", "")
            seen_ranges.append(rng)
            bounds = rng.replace("bytes=", "").split("-")
            return _FakeResp(int(bounds[0]), int(bounds[1]))

    monkeypatch.setattr(drive_download.httpx, "AsyncClient", _FakeClient)

    dest = tmp_path / "parallel_video.mp4"
    progress_calls: list[tuple[int, int]] = []

    async def _on_prog(done: int, total: int) -> None:
        progress_calls.append((done, total))

    asyncio.run(
        drive_client.download_drive_file_resumable(
            access_token="ya29.test",
            file_id="1DriveParallelId001",
            dest_path=dest,
            expected_size=len(payload),
            on_progress=_on_prog,
        )
    )

    assert len(seen_ranges) == 4
    assert dest.is_file()
    assert dest.read_bytes() == payload
    assert progress_calls[-1] == (len(payload), len(payload))


def test_retry_completed_task_requeues_for_srt_reextraction(tmp_path, monkeypatch):
    from backend.app.core import config as config_module
    from backend.app.models.transvoice import DubBatch

    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))

    profile = _make_profile(role="member")
    now = datetime.now(timezone.utc)
    batch_id = uuid.uuid4()
    task_id = uuid.uuid4()
    batch = DubBatch(
        id=batch_id,
        user_id=profile.id,
        total_files=1,
        output_mode="per_video",
        default_output_folder_name="data",
        status="completed",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=task_id,
        batch_id=batch_id,
        user_id=profile.id,
        file_name="Done_Clip.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="Done_Clip",
        resolved_output_folder_id="Done_Clip",
        create_video_subfolder=True,
        status="completed",
        progress_pct=100,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        # NOT NULL JSON columns a real insert fills with their defaults.
        target_market_ids=[],
        market_translations={},
        created_at=now,
        updated_at=now,
    )
    saved_video = tmp_path / "data" / "Done_Clip" / "Done_Clip.mp4"
    saved_video.parent.mkdir(parents=True, exist_ok=True)
    saved_video.write_bytes(b"mp4-bytes")

    class FakeRetryDb:
        def add(self, _obj):
            return None

        async def flush(self):
            return None

        async def commit(self):
            return None

        async def execute(self, stmt, _params=None):
            sql = str(stmt).lower()
            items = [batch] if "from public.dub_batches" in sql else [task]

            class _Res:
                def scalar_one_or_none(self):
                    return items[0] if items else None

                def scalars(self):
                    class _S:
                        def all(self):
                            return items

                    return _S()

            return _Res()

    async def _override_db():
        yield FakeRetryDb()

    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_db] = _override_db
    # Task/narration/render state is served from the local state DB.
    app.dependency_overrides[get_local_db] = _override_db
    try:
        client = TestClient(app)
        resp = client.post(f"/api/v1/transvoice/tasks/{task_id}/retry")
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "queued"
        assert body["progressPct"] == 0
    finally:
        app.dependency_overrides.clear()


def test_srt_file_events_show_their_file_name_and_have_their_own_filter():
    profile = _make_profile(role="admin")
    statements = []
    entry = TransvoiceEventLog(
        id=uuid.uuid4(), task_id=uuid.uuid4(), actor_id=profile.id, level="success",
        event_type="srt_job_translate_completed", message="done", metadata_json={"fileName": "phim.srt"},
        created_at=datetime.now(timezone.utc),
    )

    class FakeDb:
        async def execute(self, stmt):
            statements.append(str(stmt.compile(compile_kwargs={"literal_binds": True})))

            class _Res:
                def scalar(self):
                    return 1

                def all(self):
                    return [(entry, None, None, None)]

            return _Res()

    async def _override_db():
        yield FakeDb()

    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        body = client.get("/api/v1/transvoice/logs?step=srt_file").json()
        assert body["items"][0]["videoTitle"] == "phim.srt"
        assert " LIKE 'srt_job_%'" in statements[-1] and "NOT LIKE 'srt_job_%'" not in statements[-1]
        client.get("/api/v1/transvoice/logs?step=srt")
        assert "NOT LIKE 'srt_job_%'" in statements[-1]
        # Sign-ins are not part of a video's first step.
        assert "NOT LIKE 'auth_%'" in statements[-1]
        assert "NOT LIKE 'market_%'" in statements[-1]
        client.get("/api/v1/transvoice/logs?step=auth")
        assert " LIKE 'auth_%'" in statements[-1] and "NOT LIKE 'auth_%'" not in statements[-1]
        client.get("/api/v1/transvoice/logs?step=market")
        assert " LIKE 'market_%'" in statements[-1] and "NOT LIKE 'market_%'" not in statements[-1]
    finally:
        app.dependency_overrides.clear()
