import asyncio
from collections import namedtuple
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import ssl
import sys
import time
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.app.core import config as config_module
from backend.app.core.database import get_db, normalize_sqlalchemy_asyncpg_url
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import create_app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask, UserDriveCredential
from backend.app.shared import media_processor
from backend.app.shared import sse_hub
from backend.app.modules.asr.asr_provider import GroqWhisperProvider
from backend.app.modules.pipeline.disk_ledger import DiskReservationLedger
from backend.app.modules.drive.drive_client import GOOGLE_DRIVE_FILE_SCOPE
from backend.app.shared.token_crypto import encrypt_refresh_token
from backend.app.modules.pipeline.tus_uploads import (
    AsyncWorkspaceTusStorage,
    create_phase3_tus_router,
)
from backend.app.worker import process_task
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


TEST_KEY_HEX = "0123456789abcdef" * 4
DiskUsage = namedtuple("usage", ["total", "used", "free"])


def _make_profile(email: str = "ops@nozvi.studio") -> Profile:
    return Profile(
        id=uuid4(),
        email=email,
        full_name="Le Hoang Nam",
        role="admin",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_default_workspace_dir_points_outside_repo_and_tus_router_import_creates_zero_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    default_ws = Path(config_module.DEFAULT_MEDIA_WORKSPACE_DIR).resolve()
    assert not default_ws.is_relative_to(config_module.ROOT_DIR.resolve())

    monkeypatch.delenv("MEDIA_WORKSPACE_DIR", raising=False)
    fresh_settings = config_module.Settings()
    assert Path(fresh_settings.MEDIA_WORKSPACE_DIR).resolve() == default_ws

    nonexistent_ws = tmp_path / "lazy_workspace"
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(nonexistent_ws))
    router = create_phase3_tus_router()
    assert router is not None
    assert not nonexistent_ws.exists()


def test_production_settings_validation_rejects_localhost_redirect_empty_cors_and_runs_in_web_lifespan(
    monkeypatch: pytest.MonkeyPatch,
):
    base_env = {
        "APP_ENV": "production",
        "DATABASE_URL": "postgresql+asyncpg://u:p@db.example.supabase.co:5432/postgres?sslmode=require",
        "SUPABASE_URL": "https://example.supabase.co",
        "TOKEN_ENCRYPTION_KEY": TEST_KEY_HEX,
        "GOOGLE_CLIENT_ID": "google-client-id",
        "GOOGLE_CLIENT_SECRET": "google-client-secret",
        "GOOGLE_OAUTH_REDIRECT_URI": "https://studio.nozvi.vn/api/v1/drive/oauth/callback",
        "CORS_ORIGINS": "https://studio.nozvi.vn",
        "ASR_PROVIDER": "groq",
        "GROQ_API_KEY": "gsk_valid_test_key",
    }
    for k, v in base_env.items():
        monkeypatch.setenv(k, v)

    # Valid production settings pass
    config_module.Settings().validate_phase3_runtime_settings()

    # Reject localhost OAuth redirect in production
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://localhost:8000/api/v1/drive/oauth/callback",
    )
    with pytest.raises(ValueError):
        config_module.Settings().validate_phase3_runtime_settings()

    # Reject empty CORS_ORIGINS in production
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "https://studio.nozvi.vn/api/v1/drive/oauth/callback",
    )
    monkeypatch.setenv("CORS_ORIGINS", "")
    with pytest.raises(ValueError):
        config_module.Settings().validate_phase3_runtime_settings()

    # Reject missing GROQ_API_KEY in production
    monkeypatch.setenv("CORS_ORIGINS", "https://studio.nozvi.vn")
    monkeypatch.setenv("GROQ_API_KEY", "")
    invalid_prod_settings = config_module.Settings()
    with pytest.raises(ValueError):
        invalid_prod_settings.validate_phase3_runtime_settings()

    # Reject invalid FFmpeg timeout
    monkeypatch.setenv("GROQ_API_KEY", "gsk_valid_test_key")
    monkeypatch.setenv("FFPROBE_TIMEOUT_SEC", "2")
    with pytest.raises(ValueError):
        config_module.Settings().validate_phase3_runtime_settings()

    # Verify create_app lifespan invokes fail-fast validation when not in test runtime bypass
    monkeypatch.setenv("FFPROBE_TIMEOUT_SEC", "60")
    monkeypatch.setattr(sse_hub, "_is_test_runtime", lambda: False)
    prod_app = create_app(app_settings=invalid_prod_settings)
    with pytest.raises(ValueError):
        with TestClient(prod_app):
            pass


def test_sse_events_releases_db_session_before_streaming_starts():
    from starlette.requests import Request as StarletteRequest
    from backend.app.modules.pipeline.events_router import stream_transvoice_events

    class _ClosableFakeAsyncSession(FakeAsyncSession):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.closed = 0
            self.events: list[str] = []

        async def rollback(self) -> None:
            self.events.append("rollback")
            await super().rollback()

        async def close(self) -> None:
            self.events.append("close")
            self.closed += 1

    profile = _make_profile()
    now = datetime.now(timezone.utc)
    batch = DubBatch(
        id=uuid4(),
        user_id=profile.id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootFolder0001",
        status="queued",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=profile.id,
        file_name="Stream_Close_Check.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1StreamDrive0001",
        target_output_folder_id="1RootFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=0,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )

    async def _scenario() -> None:
        fake_db = _ClosableFakeAsyncSession(batches=[batch], tasks=[task])
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "path": "/api/v1/transvoice/events",
            "raw_path": b"/api/v1/transvoice/events",
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
            "scheme": "http",
        }
        req = StarletteRequest(scope)
        streaming_resp = await stream_transvoice_events(
            request=req,
            current_profile=profile,
            db=fake_db,
        )
        # DB session is rolled back and closed immediately BEFORE the stream begins yielding
        assert fake_db.events == ["rollback", "close"]
        assert fake_db.closed == 1

        first_frame = await streaming_resp.body_iterator.__anext__()
        assert "event: snapshot" in str(first_frame)
        assert "Stream_Close_Check.mp4" in str(first_frame)
        assert fake_db.closed == 1
        await streaming_resp.body_iterator.aclose()

    asyncio.run(_scenario())

    # Verify via full ASGI TestClient path as well
    http_fake_db = _ClosableFakeAsyncSession(batches=[batch], tasks=[task])
    test_app = create_app()

    async def _override_profile():
        return profile

    async def _override_db():
        yield http_fake_db

    test_app.dependency_overrides[get_current_profile] = _override_profile
    test_app.dependency_overrides[get_db] = _override_db
    test_app.dependency_overrides[get_local_db] = _override_db
    client = TestClient(test_app)
    try:
        with client.stream("GET", "/api/v1/transvoice/events") as resp:
            assert resp.status_code == 200
            body_text = resp.read().decode("utf-8")
            assert "Stream_Close_Check.mp4" in body_text
            assert http_fake_db.events == ["rollback", "close"]
            assert http_fake_db.closed == 1
    finally:
        test_app.dependency_overrides.clear()


def test_disk_ledger_persists_across_separate_instances_without_double_counting_written_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: DiskUsage(
            total=200 * 1024**3,
            used=100 * 1024**3,
            free=100 * 1024**3,
        ),
    )

    ledger_web = DiskReservationLedger(workspace_dir=tmp_path, min_free_disk_gb=40)
    ledger_worker = DiskReservationLedger(workspace_dir=tmp_path, min_free_disk_gb=40)
    task_id = uuid4()

    ledger_web.reserve(task_id, 1000)
    assert ledger_worker.get_reserved_bytes() == 1000

    # Partial file already written to uploads/{task_id}.mp4 is subtracted from virtual reservation
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / f"{task_id}.mp4").write_bytes(b"x" * 400)
    assert ledger_worker.get_reserved_bytes() == 600

    # Release from worker instance immediately clears web instance view
    ledger_worker.release(task_id)
    assert ledger_web.get_reserved_bytes() == 0

    # Expired orphan reservation beyond TTL is automatically pruned
    orphan_id = uuid4()
    res_dir = tmp_path / ".reservations"
    res_dir.mkdir(parents=True, exist_ok=True)
    stale_ts = time.time() - (config_module.settings.TUS_UPLOAD_TTL_HOURS * 3600 + 120)
    (res_dir / f"{orphan_id}.json").write_text(
        json.dumps({"bytes": 5000, "updated_at": stale_ts}),
        encoding="utf-8",
    )
    assert ledger_web.get_reserved_bytes() == 0
    assert not (res_dir / f"{orphan_id}.json").exists()


def test_database_and_asyncpg_ssl_url_normalizers_accept_both_sslmode_and_ssl():
    url_sslmode, args_sslmode = normalize_sqlalchemy_asyncpg_url(
        "postgresql+asyncpg://user:pass%21@db.example.supabase.co:5432/postgres?sslmode=require"
    )
    assert url_sslmode == "postgresql+asyncpg://user:pass%21@db.example.supabase.co:5432/postgres"
    assert "sslmode" not in url_sslmode
    assert isinstance(args_sslmode.get("ssl"), ssl.SSLContext)

    url_ssl, args_ssl = normalize_sqlalchemy_asyncpg_url(
        "postgres://user:pass%21@db.example.supabase.co:5432/postgres?ssl=require"
    )
    assert url_ssl == "postgresql+asyncpg://user:pass%21@db.example.supabase.co:5432/postgres"
    assert isinstance(args_ssl.get("ssl"), ssl.SSLContext)

    _url_disable, args_disable = normalize_sqlalchemy_asyncpg_url(
        "postgresql://user:pass@localhost:5432/postgres?sslmode=disable"
    )
    assert args_disable.get("ssl") is False

    assert (
        sse_hub._normalize_asyncpg_dsn(
            "postgresql+asyncpg://user:pass@db.example.supabase.co:5432/postgres?ssl=require"
        )
        == "postgresql://user:pass@db.example.supabase.co:5432/postgres?sslmode=require"
    )
    assert (
        sse_hub._normalize_asyncpg_dsn(
            "postgresql+asyncpg://user:pass@db.example.supabase.co:5432/postgres?sslmode=require"
        )
        == "postgresql://user:pass@db.example.supabase.co:5432/postgres?sslmode=require"
    )


def test_async_workspace_tus_storage_overwrites_info_on_windows_and_blocks_unauthorized_patch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    storage = AsyncWorkspaceTusStorage()

    async def _exercise_storage() -> None:
        await storage.create("uid-overwrite-test")
        await storage.write_info("uid-overwrite-test", {"offset": 0, "size": 100})
        await storage.write_info("uid-overwrite-test", {"offset": 50, "size": 100})
        loaded = await storage.read_info("uid-overwrite-test")
        assert loaded is not None
        assert loaded["offset"] == 50

    asyncio.run(_exercise_storage())
    assert Path(storage.files_dir).resolve() == (tmp_path / "tus_staging").resolve()

    owner = _make_profile("owner@nozvi.studio")
    attacker = _make_profile("attacker@nozvi.studio")
    now = datetime.now(timezone.utc)
    upload_uid = "a" * 32
    task = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=owner.id,
        file_name="Owner_Upload.mp4",
        file_size=10,
        source_type="upload",
        tus_upload_id=upload_uid,
        target_output_folder_id="1RootFolder0001",
        create_video_subfolder=True,
        status="uploading",
        progress_pct=0,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )

    staging_file = tmp_path / "tus_staging" / upload_uid
    staging_file.parent.mkdir(parents=True, exist_ok=True)
    staging_file.write_bytes(b"")
    (tmp_path / "tus_staging" / f"{upload_uid}.info").write_text(
        json.dumps(
            {
                "size": 10,
                "offset": 0,
                "upload_part": 0,
                "defer_length": False,
                "is_partial": False,
                "is_final": False,
                "metadata": {"taskId": str(task.id), "filename": "Owner_Upload.mp4", "filetype": "video/mp4"},
            }
        ),
        encoding="utf-8",
    )

    fake_db = FakeAsyncSession(tasks=[task])
    test_app = create_app()

    async def _override_attacker():
        return attacker

    async def _override_db():
        yield fake_db

    test_app.dependency_overrides[get_current_profile] = _override_attacker
    test_app.dependency_overrides[get_db] = _override_db
    test_app.dependency_overrides[get_local_db] = _override_db
    client = TestClient(test_app)
    try:
        resp = client.patch(
            f"/api/v1/transvoice/uploads/{upload_uid}",
            headers={
                "Tus-Resumable": "1.0.0",
                "Upload-Offset": "0",
                "Content-Type": "application/offset+octet-stream",
            },
            content=b"0123456789",
        )
        assert resp.status_code == 403
        assert staging_file.read_bytes() == b""
    finally:
        test_app.dependency_overrides.clear()


def test_groq_whisper_streams_bytesio_from_offset_zero_on_each_retry_and_releases_semaphore_during_sleep(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    audio_a = tmp_path / "chunk_a.mp3"
    audio_b = tmp_path / "chunk_b.mp3"
    payload_a = b"ID3-stream-bytes-task-a"
    payload_b = b"ID3-stream-bytes-task-b"
    audio_a.write_bytes(payload_a)
    audio_b.write_bytes(payload_b)

    observed_files: list[dict[str, Any]] = []
    attempts_for_a = 0
    sleep_entered = asyncio.Event()
    allow_sleep_exit = asyncio.Event()
    task_b_finished_during_a_sleep = False

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_for_a
        body = await request.aread()
        if b"chunk_a.mp3" in body:
            attempts_for_a += 1
            assert payload_a in body
            if attempts_for_a == 1:
                return httpx.Response(status_code=503, text="temporary busy")
        else:
            assert payload_b in body
        return httpx.Response(
            status_code=200,
            json={"language": "vi", "segments": [{"start": 0.0, "end": 1.0, "text": "Ok"}]},
        )

    transport = httpx.MockTransport(_mock_handler)
    real_async_client = httpx.AsyncClient

    class _SpyAsyncClient(real_async_client):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

        async def post(self, url: str, *args: Any, **kwargs: Any) -> httpx.Response:
            file_tuple = (kwargs.get("files") or {}).get("file")
            if file_tuple is not None:
                filename, stream_obj, _mime = file_tuple
                observed_files.append(
                    {
                        "filename": filename,
                        "is_bytesio": isinstance(stream_obj, io.BytesIO),
                        "tell": stream_obj.tell() if hasattr(stream_obj, "tell") else -1,
                    }
                )
            return await super().post(url, *args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _SpyAsyncClient)

    async def _controlled_sleep(_sec: float) -> None:
        sleep_entered.set()
        await allow_sleep_exit.wait()

    monkeypatch.setattr(asyncio, "sleep", _controlled_sleep)

    async def _scenario() -> None:
        nonlocal task_b_finished_during_a_sleep
        shared_sem = asyncio.Semaphore(1)
        provider_a = GroqWhisperProvider(
            api_key="gsk_test", max_concurrent_calls=1, semaphore=shared_sem
        )
        provider_b = GroqWhisperProvider(
            api_key="gsk_test", max_concurrent_calls=1, semaphore=shared_sem
        )

        task_a = asyncio.create_task(provider_a.transcribe_chunk(audio_a, language="vi"))
        await asyncio.wait_for(sleep_entered.wait(), timeout=2.0)

        # Task B must acquire semaphore while Task A is sleeping in retry backoff
        res_b = await asyncio.wait_for(
            provider_b.transcribe_chunk(audio_b, language="vi"),
            timeout=2.0,
        )
        assert res_b["language"] == "vi"
        task_b_finished_during_a_sleep = True

        allow_sleep_exit.set()
        res_a = await asyncio.wait_for(task_a, timeout=2.0)
        assert res_a["language"] == "vi"

    asyncio.run(_scenario())
    assert task_b_finished_during_a_sleep is True
    chunk_a_posts = [item for item in observed_files if item["filename"] == "chunk_a.mp3"]
    assert len(chunk_a_posts) == 2
    assert all(item["is_bytesio"] and item["tell"] == 0 for item in chunk_a_posts)


def test_drive_401_refreshes_token_once_without_marking_account_revoked_unlike_invalid_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "TOKEN_ENCRYPTION_KEY", TEST_KEY_HEX)
    monkeypatch.setattr(config_module.settings, "GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(config_module.settings, "GOOGLE_CLIENT_SECRET", "sec")
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(config_module.settings, "GROQ_API_KEY", "gsk_test")

    now = datetime.now(timezone.utc)
    user_id = uuid4()
    cred = UserDriveCredential(
        user_id=user_id,
        google_email="editor@nozvi.studio",
        encrypted_refresh_token=encrypt_refresh_token(
            "1//0g-valid-refresh", str(user_id), TEST_KEY_HEX
        ),
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=now,
        updated_at=now,
    )
    batch = DubBatch(
        id=uuid4(),
        user_id=user_id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    worker_id = uuid4()
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Drive_Token_Refresh.mp4",
        file_size=1,
        source_type="gdrive",
        source_drive_file_id="1DriveVideoSource001",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="downloading",
        progress_pct=0,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(credentials=[cred], batches=[batch], tasks=[task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    oauth_mode = {"revoked": False, "issue_count": 0}

    async def _drive_mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        auth = request.headers.get("authorization", "")

        if url.startswith("https://oauth2.googleapis.com/token"):
            if oauth_mode["revoked"]:
                return httpx.Response(status_code=400, json={"error": "invalid_grant"})
            oauth_mode["issue_count"] += 1
            tok = (
                "ya29.expired-initial"
                if oauth_mode["issue_count"] == 1
                else "ya29.fresh-renewed"
            )
            return httpx.Response(
                status_code=200,
                json={"access_token": tok, "expires_in": 3600},
            )

        if "alt=media" in url:
            if auth != "Bearer ya29.fresh-renewed":
                return httpx.Response(status_code=401, json={"error": "unauthorized"})
            return httpx.Response(status_code=200, content=b"fake-video-payload")

        if url.startswith("https://www.googleapis.com/drive/v3/files/1DriveVideoSource001"):
            if auth != "Bearer ya29.fresh-renewed":
                return httpx.Response(status_code=401, json={"error": "unauthorized"})
            return httpx.Response(
                status_code=200,
                json={"id": "1DriveVideoSource001", "name": "Drive_Token_Refresh.mp4", "size": "18"},
            )

        if url.startswith("https://www.googleapis.com/drive/v3/files") and request.method == "POST":
            if auth != "Bearer ya29.fresh-renewed":
                return httpx.Response(status_code=401, json={"error": "unauthorized"})
            return httpx.Response(
                status_code=200,
                json={"id": "1SubFolderCreated", "webViewLink": "https://drive.google.com/drive/folders/1SubFolderCreated"},
            )

        if url.startswith("https://www.googleapis.com/upload/drive/v3/files"):
            if auth != "Bearer ya29.fresh-renewed":
                return httpx.Response(status_code=401, json={"error": "unauthorized"})
            return httpx.Response(
                status_code=200,
                headers={"location": "https://www.googleapis.com/upload/drive/v3/session/abc"},
            )

        if url.startswith("https://www.googleapis.com/upload/drive/v3/session/abc"):
            return httpx.Response(
                status_code=200,
                json={"id": "1UploadedSrt001", "webViewLink": "https://drive.google.com/file/d/1UploadedSrt001"},
            )

        if url.startswith("https://api.groq.com/"):
            return httpx.Response(
                status_code=200,
                json={"language": "vi", "segments": [{"start": 0.0, "end": 1.5, "text": "Xin chao."}]},
            )

        raise AssertionError(f"Unexpected HTTP call in test: {request.method} {url}")

    transport = httpx.MockTransport(_drive_mock_handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(*args, **{**kwargs, "transport": transport}),
    )

    async def _fake_probe(_src: Path):
        return media_processor.MediaProbeResult(format_name="mp4", duration_sec=60.0, has_audio=True)

    async def _fake_extract(_src: Path, output_dir: Path, segment_time_sec: int = 600):
        _ = segment_time_sec
        output_dir.mkdir(parents=True, exist_ok=True)
        seg = output_dir / "chunk_000.mp3"
        seg.write_bytes(b"mp3-audio")
        (output_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,60.0\n", encoding="utf-8")
        return [
            media_processor.AudioSegmentSpec(
                chunk_index=0, audio_path=seg, start_ms=0, end_ms=60_000
            )
        ]

    monkeypatch.setattr(media_processor, "probe_media", _fake_probe)
    monkeypatch.setattr(media_processor, "extract_audio_segments", _fake_extract)

    asyncio.run(process_task(task_id=task.id, worker_id=worker_id))
    assert task.status == "completed"
    assert cred.status == "active"
    assert oauth_mode["issue_count"] >= 2

    # Part B: real invalid_grant marks credential revoked
    oauth_mode["revoked"] = True
    task_revoked = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Revoked_Grant.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1DriveVideoSource002",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="downloading",
        progress_pct=0,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db_revoked = FakeAsyncSession(
        credentials=[cred], batches=[batch], tasks=[task_revoked]
    )
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db_revoked)
    asyncio.run(process_task(task_id=task_revoked.id, worker_id=worker_id))
    assert task_revoked.status == "failed"
    assert task_revoked.error_code == "drive_revoked"
    assert cred.status == "revoked"


def test_worker_defers_task_without_consuming_attempts_on_busy_scratch_and_requeues_cleanly_on_sigterm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(config_module.settings, "MIN_FREE_DISK_GB", 40)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(config_module.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: DiskUsage(
            total=500 * 1024**3,
            used=480 * 1024**3,
            free=20 * 1024**3,
        ),
    )

    now = datetime.now(timezone.utc)
    worker_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=uuid4(),
        total_files=2,
        output_mode="batch_root",
        default_output_folder_id="1RootFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    busy_task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=batch.user_id,
        file_name="Busy_Scratch_10GB.mp4",
        file_size=10 * 1024**3,
        source_type="gdrive",
        source_drive_file_id="1BusyDriveFile001",
        target_output_folder_id="1RootFolder0001",
        create_video_subfolder=True,
        status="downloading",
        progress_pct=0,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[busy_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-token"

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )

    asyncio.run(process_task(task_id=busy_task.id, worker_id=worker_id))
    assert busy_task.status == "queued"
    assert busy_task.attempts == 0
    assert busy_task.locked_by is None
    assert busy_task.error_code is None
    assert busy_task.next_run_at > now + timedelta(seconds=20)

    # Part B: Graceful worker shutdown preserves .extracted segments and returns task to queued without burning attempts
    shutdown_task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=batch.user_id,
        file_name="Shutdown_Resume.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1ShutdownDrive001",
        target_output_folder_id="1RootFolder0001",
        create_video_subfolder=True,
        status="transcribing",
        progress_pct=40,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    seg_dir = tmp_path / "tasks" / str(shutdown_task.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    (seg_dir / "chunk_000.mp3").write_bytes(b"preserved-mp3")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,60.0\n", encoding="utf-8")
    media_processor.mark_audio_segments_complete(seg_dir)
    fake_db_shutdown = FakeAsyncSession(batches=[batch], tasks=[shutdown_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db_shutdown)

    transcribe_started = asyncio.Event()

    async def _blocking_transcribe(_self, _audio_path: Path, language: str | None = None):
        _ = language
        transcribe_started.set()
        await asyncio.sleep(30)
        return {"language": "vi", "segments": []}

    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(
        "backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk",
        _blocking_transcribe,
    )

    async def _run_shutdown() -> None:
        cancel_ev = asyncio.Event()
        stop_ev = asyncio.Event()
        runner = asyncio.create_task(
            process_task(
                task_id=shutdown_task.id,
                worker_id=worker_id,
                cancel_event=cancel_ev,
                worker_stop_event=stop_ev,
            )
        )
        await asyncio.wait_for(transcribe_started.wait(), timeout=2.0)
        stop_ev.set()
        cancel_ev.set()
        await asyncio.wait_for(runner, timeout=2.0)

    asyncio.run(_run_shutdown())
    assert shutdown_task.status == "queued"
    assert shutdown_task.attempts == 0
    assert shutdown_task.locked_by is None
    assert (seg_dir / media_processor.SEGMENTS_COMPLETE_SENTINEL).is_file()


def test_spa_cache_headers_and_missing_hashed_asset_404_plus_ffmpeg_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text("<html><body>NOZVI</body></html>", encoding="utf-8")
    (dist_dir / "favicon.ico").write_bytes(b"ico")
    (assets_dir / "index-abc123.js").write_text("console.log('ok');", encoding="utf-8")

    spa_app = create_app(static_dir=dist_dir)
    client = TestClient(spa_app)

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.headers.get("cache-control") == "no-cache, no-store, must-revalidate"

    asset_resp = client.get("/assets/index-abc123.js")
    assert asset_resp.status_code == 200
    assert asset_resp.headers.get("cache-control") == "public, max-age=31536000, immutable"

    favicon_resp = client.get("/favicon.ico")
    assert favicon_resp.status_code == 200
    assert favicon_resp.headers.get("cache-control") == "public, max-age=3600"

    missing_asset = client.get("/assets/deleted-old-hash.js")
    assert missing_asset.status_code == 404
    assert missing_asset.headers["content-type"].startswith("application/json")
    assert missing_asset.headers.get("cache-control") == "no-store"

    spa_route = client.get("/dashboard/transvoice")
    assert spa_route.status_code == 200
    assert "text/html" in spa_route.headers["content-type"]
    assert spa_route.headers.get("cache-control") == "no-cache, no-store, must-revalidate"

    # Subprocess timeout kills child and raises MediaPipelineError("media_timeout", ...)
    fake_video = tmp_path / "slow.mp4"
    fake_video.write_bytes(b"placeholder")
    spawned_procs: list[asyncio.subprocess.Process] = []
    real_create_subprocess_exec = asyncio.create_subprocess_exec

    async def _slow_subprocess(*_args: Any, **kwargs: Any) -> asyncio.subprocess.Process:
        proc = await real_create_subprocess_exec(
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
            **kwargs,
        )
        spawned_procs.append(proc)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _slow_subprocess)

    with pytest.raises(media_processor.MediaPipelineError) as probe_exc:
        asyncio.run(media_processor.probe_media(fake_video, timeout_sec=0.05))
    assert probe_exc.value.code == "media_timeout"

    with pytest.raises(media_processor.MediaPipelineError) as extract_exc:
        asyncio.run(
            media_processor.extract_audio_segments(
                fake_video, tmp_path / "segs", timeout_sec=0.05
            )
        )
    assert extract_exc.value.code == "media_timeout"
    assert len(spawned_procs) == 2
    assert all(p.returncode is not None for p in spawned_procs)


def test_sse_events_unsubscribes_cleanly_after_session_rollback_detaches_profile(
    monkeypatch: pytest.MonkeyPatch,
):
    from sqlalchemy.exc import MissingGreenlet
    from sqlalchemy.orm.exc import DetachedInstanceError
    from starlette.requests import Request as StarletteRequest

    from backend.app.modules.pipeline.events_router import stream_transvoice_events
    from backend.app.modules.pipeline import transvoice_service

    class _DetachableProfile:
        def __init__(self, user_id) -> None:
            self._user_id = user_id
            self.expired = False
            self.detached = False

        @property
        def id(self):
            if self.detached:
                raise DetachedInstanceError(
                    "Instance <Profile> is not bound to a Session; attribute refresh operation cannot proceed"
                )
            if self.expired:
                raise MissingGreenlet("greenlet_spawn has not been called")
            return self._user_id

        @property
        def role(self):
            # The endpoint also reads `role` (admin SSE fan-out) before the rollback.
            if self.detached:
                raise DetachedInstanceError(
                    "Instance <Profile> is not bound to a Session; attribute refresh operation cannot proceed"
                )
            if self.expired:
                raise MissingGreenlet("greenlet_spawn has not been called")
            return "member"

    class _ExpiringSession(FakeAsyncSession):
        def __init__(self, profile_obj: _DetachableProfile, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._profile_obj = profile_obj
            self.closed = 0

        async def rollback(self) -> None:
            self._profile_obj.expired = True
            await super().rollback()

        async def close(self) -> None:
            self._profile_obj.detached = True
            self.closed += 1

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": "/api/v1/transvoice/events",
        "raw_path": b"/api/v1/transvoice/events",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 51000),
        "server": ("testserver", 80),
        "scheme": "http",
    }

    async def _scenario_disconnect_and_cancel() -> None:
        uid = uuid4()
        profile = _DetachableProfile(uid)
        db = _ExpiringSession(profile)

        async def _stay_connected() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": True}

        req = StarletteRequest(scope, receive=_stay_connected)

        streaming_resp = await stream_transvoice_events(
            request=req,
            current_profile=profile,  # type: ignore[arg-type]
            db=db,
        )
        assert profile.expired is True
        assert profile.detached is True
        assert db.closed == 1
        assert len(sse_hub.notification_hub._subscribers.get(uid, set())) == 1

        gen = streaming_resp.body_iterator
        first_frame = await gen.__anext__()
        assert "event: snapshot" in str(first_frame)

        # Simulate uvicorn cancelling event_generator while awaiting queue.get()
        waiting_task = asyncio.create_task(gen.__anext__())
        await asyncio.sleep(0.02)
        waiting_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting_task

        # Unsubscribe must have succeeded without DetachedInstanceError and left zero leaked queues
        assert not sse_hub.notification_hub._subscribers.get(uid)

    asyncio.run(_scenario_disconnect_and_cancel())

    # Part B: Snapshot query failure after subscribe must also unsubscribe cleanly using cached scalar user_id
    async def _failing_load_user_batches(*_args: Any, **_kwargs: Any):
        raise RuntimeError("snapshot query exploded")

    monkeypatch.setattr(transvoice_service, "load_user_batches", _failing_load_user_batches)

    async def _scenario_snapshot_error() -> None:
        uid = uuid4()
        profile = _DetachableProfile(uid)
        db = _ExpiringSession(profile)
        req = StarletteRequest(scope)
        with pytest.raises(RuntimeError, match="snapshot query exploded"):
            await stream_transvoice_events(
                request=req,
                current_profile=profile,  # type: ignore[arg-type]
                db=db,
            )
        assert profile.detached is True
        assert not sse_hub.notification_hub._subscribers.get(uid)

    asyncio.run(_scenario_snapshot_error())


def test_fenced_update_task_raises_lease_lost_not_missing_greenlet_after_rollback():
    from sqlalchemy.exc import MissingGreenlet

    from backend.app.worker import TaskLeaseLostError, _fenced_update_task

    class _ExpirableTask:
        def __init__(self, task_id) -> None:
            self._task_id = task_id
            self.expired = False

        @property
        def id(self):
            if self.expired:
                raise MissingGreenlet("greenlet_spawn has not been called")
            return self._task_id

    class _ZeroRowcountExpiringSession:
        def __init__(self, task_obj: _ExpirableTask) -> None:
            self._task_obj = task_obj
            self.rolled_back = 0

        async def execute(self, _stmt: Any) -> Any:
            return type("_Res", (), {"rowcount": 0})()

        async def rollback(self) -> None:
            self.rolled_back += 1
            self._task_obj.expired = True

    async def _scenario() -> None:
        tid = uuid4()
        task_obj = _ExpirableTask(tid)
        session = _ZeroRowcountExpiringSession(task_obj)
        lost_ev = asyncio.Event()

        with pytest.raises(TaskLeaseLostError, match=str(tid)):
            await _fenced_update_task(
                session,  # type: ignore[arg-type]
                task_obj,  # type: ignore[arg-type]
                worker_id=uuid4(),
                attempts=1,
                lost_lease_event=lost_ev,
                values={"progress_pct": 10},
                emit_sse=False,
            )
        assert session.rolled_back == 1
        assert task_obj.expired is True
        assert lost_ev.is_set()

    asyncio.run(_scenario())


def test_worker_smart_claim_admission_limits_concurrent_gdrive_downloads_and_overlaps_pipeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from backend.app.worker import claim_next_task, run_worker_loop
    from backend.app.worker import runner as worker_runner

    monkeypatch.setattr(config_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(config_module.settings, "DATABASE_URL", "postgresql+asyncpg://localhost:5432/test")
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_MEDIA_JOBS", 2)
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_DRIVE_DOWNLOADS", 1)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(config_module.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(config_module.settings, "WORKER_HEARTBEAT_SEC", 30)
    monkeypatch.setattr(config_module.settings, "WORKER_LEASE_TIMEOUT_SEC", 90)
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: DiskUsage(
            total=500 * 1024**3,
            used=100 * 1024**3,
            free=400 * 1024**3,
        ),
    )

    now = datetime.now(timezone.utc)
    user_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=user_id,
        total_files=3,
        output_mode="batch_root",
        default_output_folder_id="1RootFolder0001",
        status="queued",
        created_at=now,
        updated_at=now,
    )

    def _make_task(
        name: str,
        *,
        source_type: str,
        drive_id: str | None,
        offset_sec: int,
    ) -> DubTask:
        return DubTask(
            id=uuid4(),
            batch_id=batch.id,
            user_id=user_id,
            file_name=name,
            file_size=1024 * 1024,
            source_type=source_type,
            source_drive_file_id=drive_id,
            target_output_folder_id="1RootFolder0001",
            create_video_subfolder=True,
            status="queued",
            progress_pct=0,
            attempts=0,
            max_attempts=3,
            next_run_at=now + timedelta(seconds=offset_sec),
            created_at=now + timedelta(seconds=offset_sec),
            updated_at=now,
        )

    # Part A: Direct unit check on claim_next_task(allow_gdrive=False)
    a_gdrive = _make_task("Drive_A.mp4", source_type="gdrive", drive_id="1DriveFileA001", offset_sec=-30)
    a_upload = _make_task("Upload_A.mp4", source_type="upload", drive_id=None, offset_sec=-20)
    a_db = FakeAsyncSession(batches=[batch], tasks=[a_gdrive, a_upload])
    a_worker = uuid4()

    async def _scenario_claim_filter() -> None:
        claimed_upload = await claim_next_task(a_db, a_worker, allow_gdrive=False)
        assert claimed_upload is not None
        assert claimed_upload.id == a_upload.id
        assert a_gdrive.status == "queued"

        claimed_none = await claim_next_task(a_db, a_worker, allow_gdrive=False)
        assert claimed_none is None
        assert a_gdrive.status == "queued"

        claimed_drive = await claim_next_task(a_db, a_worker, allow_gdrive=True)
        assert claimed_drive is not None
        assert claimed_drive.id == a_gdrive.id
        assert claimed_drive.status == "downloading"

    asyncio.run(_scenario_claim_filter())

    # Part B: End-to-end run_worker_loop Smart Claim Admission + Pipeline Overlapping
    g1 = _make_task("Drive_1.mp4", source_type="gdrive", drive_id="1DriveFile0001", offset_sec=-30)
    g2 = _make_task("Drive_2.mp4", source_type="gdrive", drive_id="1DriveFile0002", offset_sec=-20)
    u1 = _make_task("Local_1.mp4", source_type="upload", drive_id=None, offset_sec=-10)
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / f"{u1.id}.mp4").write_bytes(b"local-upload-mp4")

    loop_db = FakeAsyncSession(batches=[batch], tasks=[g1, g2, u1])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: loop_db)

    async def _noop_cancel_listener(_events, _stop):
        return None

    monkeypatch.setattr(worker_runner, "_cancel_listener_loop", _noop_cancel_listener)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.test-token"

    g1_dl_started = asyncio.Event()
    g1_dl_release = asyncio.Event()
    g1_extract_started = asyncio.Event()
    g1_extract_release = asyncio.Event()
    g2_dl_started = asyncio.Event()
    u1_completed = asyncio.Event()

    async def _fake_download(
        _token: str,
        file_id: str,
        dest_path: Path,
        _expected_size: int,
        on_progress: Any = None,
        **_kwargs: Any,
    ) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"drive-video-bytes")
        if file_id == g1.source_drive_file_id:
            g1_dl_started.set()
            await g1_dl_release.wait()
        elif file_id == g2.source_drive_file_id:
            g2_dl_started.set()
        if on_progress is not None:
            await on_progress(1024 * 1024, 1024 * 1024)
        return dest_path

    async def _fake_probe(_source_path: Path):
        return media_processor.MediaProbeResult(
            format_name="mov,mp4", duration_sec=120.0, has_audio=True
        )

    async def _fake_extract(source_path: Path, segments_dir: Path):
        segments_dir.mkdir(parents=True, exist_ok=True)
        seg_file = segments_dir / "chunk_000.mp3"
        seg_file.write_bytes(b"mp3-bytes")
        if "Drive_1" in str(source_path) or str(g1.id) in str(source_path):
            g1_extract_started.set()
            await g1_extract_release.wait()
        return [
            media_processor.AudioSegmentSpec(
                chunk_index=0,
                audio_path=seg_file,
                start_ms=0,
                end_ms=60_000,
            )
        ]

    async def _fake_transcribe(_self, audio_path: Path, language: str | None = None):
        _ = language
        if str(u1.id) in str(audio_path):
            u1_completed.set()
        return {"language": "vi", "segments": [{"start": 0.0, "end": 2.0, "text": "Xin chao."}]}

    async def _fake_ensure_subfolder(_token: str, parent_id: str, folder_name: str):
        return (f"sub_{folder_name}", f"https://drive.google.com/drive/folders/sub_{folder_name}")

    async def _fake_upload_srt(_token: str, folder_id: str, file_name: str, _srt_path: Path):
        if file_name.startswith("Local_1"):
            u1_completed.set()
        return (f"srt_{file_name}", f"https://drive.google.com/drive/folders/{folder_id}")

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr(
        "backend.app.modules.drive.drive_client.download_drive_file_resumable",
        _fake_download,
    )
    monkeypatch.setattr("backend.app.shared.media_processor.probe_media", _fake_probe)
    monkeypatch.setattr("backend.app.shared.media_processor.extract_audio_segments", _fake_extract)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(
        "backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk",
        _fake_transcribe,
    )
    monkeypatch.setattr(
        "backend.app.modules.drive.drive_upload.ensure_output_subfolder",
        _fake_ensure_subfolder,
    )
    monkeypatch.setattr(
        "backend.app.modules.drive.drive_upload.upload_srt_to_drive",
        _fake_upload_srt,
    )

    async def _scenario_worker_loop() -> None:
        stop_ev = asyncio.Event()
        loop_task = asyncio.create_task(run_worker_loop(stop_event=stop_ev))
        try:
            # 1. G1 enters download; U1 is claimed concurrently in job slot #2 and completes;
            #    meanwhile G2 stays queued (never prematurely marked downloading at 0%)
            await asyncio.wait_for(g1_dl_started.wait(), timeout=3.0)
            await asyncio.wait_for(u1_completed.wait(), timeout=3.0)
            await asyncio.sleep(0.05)

            assert g1.status == "downloading"
            assert g2.status == "queued"
            assert g2.locked_by is None
            assert not (tmp_path / ".reservations" / f"{g2.id}.json").exists()

            # 2. Release G1 download -> G1 enters extraction; G2 is immediately claimed for download in parallel
            g1_dl_release.set()
            await asyncio.wait_for(g1_extract_started.wait(), timeout=3.0)
            await asyncio.wait_for(g2_dl_started.wait(), timeout=3.0)
            assert g1.status == "extracting"
            assert g2.status in {"downloading", "extracting", "transcribing", "uploading_output", "completed"}

            # 3. Release G1 extraction and wait for all 3 tasks to finish cleanly
            g1_extract_release.set()
            deadline = time.monotonic() + 5.0
            while any(t.status != "completed" for t in (g1, g2, u1)):
                if time.monotonic() > deadline:
                    raise AssertionError(
                        f"Timed out waiting for tasks to complete: {(g1.status, g2.status, u1.status)}"
                    )
                await asyncio.sleep(0.05)

            assert batch.status == "completed"
        finally:
            stop_ev.set()
            await asyncio.wait_for(loop_task, timeout=3.0)

    asyncio.run(_scenario_worker_loop())


def test_worker_reclaim_same_task_slot_token_prevents_premature_drive_slot_release(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from backend.app.worker import runner as worker_runner

    monkeypatch.setattr(config_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(config_module.settings, "DATABASE_URL", "postgresql+asyncpg://localhost:5432/test")
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_MEDIA_JOBS", 2)
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_DRIVE_DOWNLOADS", 1)

    now = datetime.now(timezone.utc)
    user_id = uuid4()
    batch_id = uuid4()
    g1_id = uuid4()
    g2_id = uuid4()

    def _stub_task(tid, status: str, attempts: int) -> DubTask:
        return DubTask(
            id=tid,
            batch_id=batch_id,
            user_id=user_id,
            file_name=f"{tid}.mp4",
            file_size=1024,
            source_type="gdrive",
            source_drive_file_id=f"drive_{tid}",
            target_output_folder_id="1RootFolder0001",
            create_video_subfolder=True,
            status=status,
            progress_pct=0,
            attempts=attempts,
            max_attempts=3,
            next_run_at=now,
            created_at=now,
            updated_at=now,
        )

    class _NoopSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: _NoopSession())

    async def _noop_cancel_listener(_events, _stop):
        return None

    async def _noop_reclaim(*_args, **_kwargs):
        return 0

    async def _noop_cleanup_tus(*_args, **_kwargs):
        return 0

    monkeypatch.setattr(worker_runner, "_cancel_listener_loop", _noop_cancel_listener)
    monkeypatch.setattr(worker_runner, "reclaim_expired_leases", _noop_reclaim)
    monkeypatch.setattr(worker_runner.tus_uploads, "cleanup_abandoned_tus_uploads", _noop_cleanup_tus)

    r1_started = asyncio.Event()
    r1_release = asyncio.Event()
    r2_started = asyncio.Event()
    r2_dl_release = asyncio.Event()
    g2_started = asyncio.Event()
    r3_transcribing_started = asyncio.Event()
    r3_transcribing_release = asyncio.Event()
    allow_gdrive_history: list[bool] = []
    claim_step = 0
    g2_claimed = False

    async def _fake_claim_next_task(*, db, worker_id, lease_timeout_sec=90, allow_gdrive=True):
        _ = db, worker_id, lease_timeout_sec
        nonlocal claim_step, g2_claimed
        allow_gdrive_history.append(allow_gdrive)
        if not allow_gdrive:
            return None
        claim_step += 1
        if claim_step == 1:
            return _stub_task(g1_id, "downloading", attempts=1)
        if claim_step == 2:
            # Reclaim same G1 while runner_1 is still unwinding
            return _stub_task(g1_id, "downloading", attempts=2)
        if claim_step == 3:
            g2_claimed = True
            return _stub_task(g2_id, "downloading", attempts=1)
        if claim_step == 4:
            # Subsequent claim in transcribing branch (no download slot acquired)
            return _stub_task(g1_id, "transcribing", attempts=3)
        return None

    monkeypatch.setattr(worker_runner, "claim_next_task", _fake_claim_next_task)

    g1_runs = 0

    async def _fake_process_task(
        task_id,
        worker_id,
        *,
        cancel_event=None,
        worker_stop_event=None,
        on_download_finished=None,
        on_schedule_translate=None,
        on_srt_completed=None,
    ) -> None:
        _ = worker_id, cancel_event, worker_stop_event, on_schedule_translate, on_srt_completed
        nonlocal g1_runs
        if task_id == g1_id:
            g1_runs += 1
            run_no = g1_runs
            if run_no == 1:
                r1_started.set()
                # Finish download phase and enter FFmpeg/cleanup while runner_1 is still unwinding
                if on_download_finished is not None:
                    on_download_finished()
                await r1_release.wait()
                return
            if run_no == 2:
                r2_started.set()
                await r2_dl_release.wait()
                if on_download_finished is not None:
                    on_download_finished()
                return
            r3_transcribing_started.set()
            await r3_transcribing_release.wait()
            if on_download_finished is not None:
                on_download_finished()
            return
        if task_id == g2_id:
            g2_started.set()
            if on_download_finished is not None:
                on_download_finished()

    monkeypatch.setattr(worker_runner, "process_task", _fake_process_task)

    async def _scenario() -> None:
        stop_ev = asyncio.Event()
        loop_task = asyncio.create_task(worker_runner.run_worker_loop(stop_event=stop_ev))
        try:
            # Runner 1 finishes Drive download (releasing token_1), then unwinds FFmpeg/cleanup;
            # Runner 2 reclaims G1 (acquiring token_2) and waits on previous_runner=Runner 1.
            await asyncio.wait_for(r1_started.wait(), timeout=2.0)
            deadline = time.monotonic() + 2.0
            while claim_step < 2:
                if time.monotonic() > deadline:
                    raise AssertionError(f"Timed out waiting for G1 reclaim, claim_step={claim_step}")
                await asyncio.sleep(0.02)
            assert not g2_started.is_set()

            # Release Runner 1 -> Runner 1's finally runs _release_gdrive_download_slot(g1_id, token_1)
            # Runner 2 must KEEP G1's token_2 active, so G2 MUST NOT be claimed yet
            r1_release.set()
            await asyncio.wait_for(r2_started.wait(), timeout=2.0)
            await asyncio.sleep(0.05)
            assert not g2_started.is_set()
            assert g2_claimed is False

            # Release Runner 2 download -> slot opens and G2 is immediately claimed alongside transcribing G1
            r2_dl_release.set()
            await asyncio.wait_for(g2_started.wait(), timeout=2.0)
            await asyncio.wait_for(r3_transcribing_started.wait(), timeout=2.0)
            r3_transcribing_release.set()
            await asyncio.sleep(0.05)
        finally:
            stop_ev.set()
            r1_release.set()
            r2_dl_release.set()
            r3_transcribing_release.set()
            await asyncio.wait_for(loop_task, timeout=2.0)

    asyncio.run(_scenario())


def test_acquire_media_source_metadata_error_boundaries_and_no_duplicate_downloading_sse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    from sqlalchemy.exc import SQLAlchemyError

    from backend.app.modules.pipeline import batch_state
    from backend.app.modules.drive import drive_client
    from backend.app.modules.drive import drive_provider
    from backend.app.worker.stages import download_stage

    monkeypatch.setattr(config_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_DRIVE_DOWNLOADS", 1)

    now = datetime.now(timezone.utc)
    user_id = uuid4()
    batch_id = uuid4()

    def _make_drive_task(status: str = "downloading", file_size: int = 0) -> DubTask:
        return DubTask(
            id=uuid4(),
            batch_id=batch_id,
            user_id=user_id,
            file_name="clip.mp4",
            file_size=file_size,
            source_type="gdrive",
            source_drive_file_id="1DriveClip001",
            target_output_folder_id="1RootFolder0001",
            create_video_subfolder=True,
            status=status,
            progress_pct=0,
            attempts=1,
            max_attempts=3,
            next_run_at=now,
            created_at=now,
            updated_at=now,
        )

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.test-token"

    monkeypatch.setattr(drive_provider.PersonalOAuthDriveProvider, "get_access_token", _fake_get_token)

    async def _run_acquire(task: DubTask, db: FakeAsyncSession) -> Path:
        return await download_stage._acquire_media_source(
            db=db,  # type: ignore[arg-type]
            task=task,
            worker_id=uuid4(),
            attempts=1,
            workspace_dir=tmp_path,
            task_dir=tmp_path / "tasks" / str(task.id),
            lost_lease_event=asyncio.Event(),
            reserved_state={"reserved": False},
            provider=drive_provider.PersonalOAuthDriveProvider(),
        )

    # 1. DB error while persisting fallback file_size must propagate (not swallowed by metadata except)
    task_db_err = _make_drive_task(status="downloading", file_size=0)
    db_err_session = FakeAsyncSession(tasks=[task_db_err])

    async def _meta_with_size(_tok: str, _fid: str) -> dict[str, Any]:
        return {"size": "2048"}

    async def _failing_fenced_update(*_args: Any, **_kwargs: Any) -> None:
        raise SQLAlchemyError("simulated db failure on file_size persist")

    monkeypatch.setattr(drive_client, "fetch_drive_file_metadata", _meta_with_size)
    monkeypatch.setattr(download_stage, "_fenced_update_task", _failing_fenced_update)

    with pytest.raises(SQLAlchemyError, match="simulated db failure"):
        asyncio.run(_run_acquire(task_db_err, db_err_session))

    # 2. Non-retryable Drive errors (DriveQuotaExceededError, FileNotFoundError) from metadata must propagate
    for exc_cls, msg in (
        (drive_client.DriveQuotaExceededError, "quota hit"),
        (FileNotFoundError, "missing on drive"),
    ):
        task_non_retry = _make_drive_task(status="downloading", file_size=0)
        session_non_retry = FakeAsyncSession(tasks=[task_non_retry])

        async def _raising_meta(_tok: str, _fid: str, _cls=exc_cls, _m=msg):
            raise _cls(_m)

        monkeypatch.setattr(drive_client, "fetch_drive_file_metadata", _raising_meta)
        with pytest.raises(exc_cls, match=msg):
            asyncio.run(_run_acquire(task_non_retry, session_non_retry))

    # 3. Transient metadata error logs warning & continues; already-downloading task skips duplicate SSE
    from backend.app.worker.job_queue import _fenced_update_task as real_fenced_update

    monkeypatch.setattr(download_stage, "_fenced_update_task", real_fenced_update)
    emitted_statuses: list[str] = []

    async def _spy_emit_task_update(_db: Any, t: DubTask) -> None:
        emitted_statuses.append(t.status)

    monkeypatch.setattr(batch_state, "emit_task_update", _spy_emit_task_update)

    async def _transient_meta_err(_tok: str, _fid: str) -> dict[str, Any]:
        raise RuntimeError("temporary drive metadata timeout")

    async def _fake_download(_tok: str, _fid: str, dest: Path, _size: int, **_kwargs: Any) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"ok")
        return dest

    monkeypatch.setattr(drive_client, "fetch_drive_file_metadata", _transient_meta_err)
    monkeypatch.setattr(drive_client, "download_drive_file_resumable", _fake_download)

    worker_id = uuid4()
    task_already_dl = _make_drive_task(status="downloading", file_size=0)
    task_already_dl.locked_by = worker_id
    db_ok = FakeAsyncSession(tasks=[task_already_dl])

    async def _run_with_worker() -> None:
        await download_stage._acquire_media_source(
            db=db_ok,  # type: ignore[arg-type]
            task=task_already_dl,
            worker_id=worker_id,
            attempts=1,
            workspace_dir=tmp_path,
            task_dir=tmp_path / "tasks" / str(task_already_dl.id),
            lost_lease_event=asyncio.Event(),
            reserved_state={"reserved": False},
            provider=drive_provider.PersonalOAuthDriveProvider(),
        )

    caplog.clear()
    with caplog.at_level("WARNING"):
        asyncio.run(_run_with_worker())

    assert "Failed to fetch Drive metadata fallback" in caplog.text
    assert emitted_statuses == []

    # 4. Calling _acquire_media_source on a non-downloading task DOES emit downloading SSE
    task_queued = _make_drive_task(status="queued", file_size=1024)
    task_queued.file_name = "Queued_Separate_Video.mp4"
    task_queued.locked_by = worker_id
    db_queued = FakeAsyncSession(tasks=[task_queued])

    async def _run_queued() -> None:
        await download_stage._acquire_media_source(
            db=db_queued,  # type: ignore[arg-type]
            task=task_queued,
            worker_id=worker_id,
            attempts=1,
            workspace_dir=tmp_path,
            task_dir=tmp_path / "tasks" / str(task_queued.id),
            lost_lease_event=asyncio.Event(),
            reserved_state={"reserved": False},
            provider=drive_provider.PersonalOAuthDriveProvider(),
        )

    asyncio.run(_run_queued())
    assert emitted_statuses == ["downloading"]

