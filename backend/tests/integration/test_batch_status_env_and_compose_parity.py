import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
import yaml

from backend.app.core import config as config_module
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.schemas.transvoice import (
    CreateDriveBatchRequest,
    InitUploadBatchRequest,
)
from backend.app.modules.pipeline import batch_state
from backend.app.modules.drive import drive_common
from backend.app.shared import sse_hub
from backend.app.modules.pipeline import transvoice_service
from backend.app.shared import url_validator
from backend.app import worker as worker_pkg
import backend.app.worker.__main__  # noqa: F401
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_profile() -> Profile:
    now = datetime.now(timezone.utc)
    return Profile(
        id=uuid4(),
        email="v15-test@nozvi.studio",
        full_name="V15 Tester",
        role="admin",
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_derive_batch_status_matches_unified_matrix():
    assert batch_state.derive_batch_status([]) == "queued"
    assert batch_state.derive_batch_status(["completed"]) == "completed"
    assert batch_state.derive_batch_status(["cancelled"]) == "cancelled"
    assert batch_state.derive_batch_status(["failed"]) == "failed"

    # Active processing always outranks uploading & queued
    assert batch_state.derive_batch_status(["uploading", "downloading"]) == "processing"
    assert batch_state.derive_batch_status(["uploading", "queued"]) == "uploading"
    assert batch_state.derive_batch_status(["completed", "queued"]) == "processing"
    assert batch_state.derive_batch_status(["failed", "queued"]) == "processing"
    assert batch_state.derive_batch_status(["queued", "cancelled"]) == "queued"

    # Terminal mixes: partial_failed strictly requires both failed AND completed
    assert batch_state.derive_batch_status(["completed", "cancelled"]) == "completed"
    assert batch_state.derive_batch_status(["failed", "cancelled"]) == "failed"
    assert batch_state.derive_batch_status(["failed", "completed"]) == "partial_failed"
    assert (
        batch_state.derive_batch_status(["failed", "completed", "cancelled"])
        == "partial_failed"
    )
    assert worker_pkg.derive_batch_status(["failed", "cancelled"]) == "failed"


def test_load_user_batches_applies_sql_status_filter_limit_and_offset():
    profile = _make_profile()
    now = datetime.now(timezone.utc)
    batches = [
        DubBatch(
            id=uuid4(),
            user_id=profile.id,
            total_files=1,
            output_mode="batch_root",
            default_output_folder_id=f"1FolderId_{idx:05d}",
            status="queued" if idx < 4 else "completed",
            created_at=now - timedelta(minutes=10 - idx),
            updated_at=now,
        )
        for idx in range(5)
    ]
    tasks = [
        DubTask(
            id=uuid4(),
            batch_id=b.id,
            user_id=profile.id,
            file_name=f"Video_{i}.mp4",
            file_size=1024,
            source_type="gdrive",
            source_drive_file_id=f"1DriveFile_{i:05d}",
            target_output_folder_id=b.default_output_folder_id or "1FolderId_00000",
            create_video_subfolder=True,
            status=b.status,
            progress_pct=0,
            attempts=0,
            max_attempts=3,
            next_run_at=now,
            created_at=now,
            updated_at=now,
        )
        for i, b in enumerate(batches)
    ]

    fake_db = FakeAsyncSession(batches=batches, tasks=tasks)

    async def _run_service_page():
        return await transvoice_service.load_user_batches(
            profile.id, fake_db, limit=2, offset=1, status_filter="queued"
        )

    page = asyncio.run(_run_service_page())
    assert [b.id for b in page] == [batches[2].id, batches[1].id]
    batch_sql = [s.lower() for s in fake_db.executed_sql if "from public.dub_batches" in s.lower()]
    assert batch_sql
    assert "dub_batches.status" in batch_sql[-1]
    assert "limit" in batch_sql[-1]
    assert "offset" in batch_sql[-1]

    # Verify HTTP endpoint GET /api/v1/transvoice/batches?limit=...&offset=...&status=...
    async def _override_profile():
        return profile

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_current_profile] = _override_profile
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_local_db] = _override_db
    client = TestClient(app)
    try:
        resp = client.get("/api/v1/transvoice/batches?limit=2&offset=1&status=queued")
        assert resp.status_code == 200
        body = resp.json()
        assert [item["id"] for item in body] == [str(batches[2].id), str(batches[1].id)]
    finally:
        app.dependency_overrides.clear()


def test_env_hygiene_and_dynamic_upload_size_limit(monkeypatch: pytest.MonkeyPatch):
    cfg = config_module.Settings()
    for dead_attr in ("PORT", "SUPABASE_ANON_KEY", "ADMIN_BOOTSTRAP_EMAIL", "TUS_CHUNK_SIZE_MB"):
        assert not hasattr(cfg, dead_attr)

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    migration_0001 = (
        REPO_ROOT / "backend" / "alembic" / "versions" / "0001_create_public_profiles_and_rls.py"
    ).read_text(encoding="utf-8")

    for dead_key in ("ADMIN_BOOTSTRAP_EMAIL", "VITE_GOOGLE_CLIENT_ID", "TUS_CHUNK_SIZE_MB", "FASTAPI_PORT"):
        assert dead_key not in env_example
        assert dead_key not in dockerfile
        assert dead_key not in compose
        assert dead_key not in migration_0001

    assert "BLOCK 1: REQUIRED CONFIGURATION" in env_example
    assert "BLOCK 2: OPTIONAL TUNING & LEGACY FALLBACKS" in env_example
    block2_section = env_example.split("BLOCK 2: OPTIONAL TUNING & LEGACY FALLBACKS", 1)[1]
    assert "# JWT_LEEWAY_SECONDS=30" in block2_section

    # Dynamic MAX_UPLOAD_FILE_SIZE_GB enforcement in Pydantic schemas
    monkeypatch.setattr(config_module.settings, "MAX_UPLOAD_FILE_SIZE_GB", 2)
    two_gb = 2 * 1024 * 1024 * 1024
    ok_req = InitUploadBatchRequest(
        outputMode="batch_root",
        defaultOutputFolderId="1ValidFolderId0001",
        files=[{"fileName": "ok.mp4", "fileSize": two_gb}],
    )
    assert ok_req.files[0].file_size == two_gb

    with pytest.raises(ValidationError):
        CreateDriveBatchRequest(
            outputMode="batch_root",
            defaultOutputFolderId="1ValidFolderId0001",
            files=[
                {
                    "fileId": "1ValidDriveFileId001",
                    "fileName": "too_big.mp4",
                    "fileSize": two_gb + 1,
                }
            ],
        )

    # The "folder đích" (ADR-010) destination-folder validation was removed on purpose in
    # 9c6760b: outputs now default to the local per-video data folder, so no check remains.


def test_shared_url_validator_and_worker_facade_hooks(monkeypatch: pytest.MonkeyPatch):
    assert (
        url_validator.validate_outbound_youtube_url("https://www.youtube.com/watch?v=abc")
        == "https://www.youtube.com/watch?v=abc"
    )
    assert (
        drive_common.validate_drive_outbound_url(
            "https://www.googleapis.com/drive/v3/files/abc"
        )
        == "https://www.googleapis.com/drive/v3/files/abc"
    )
    with pytest.raises(ValueError):
        drive_common.validate_drive_outbound_url(
            "https://www.googleapis.com:8443/drive/v3/files/abc"
        )
    with pytest.raises(ValueError):
        url_validator.validate_outbound_https_url(
            "https://user:pass@www.googleapis.com/drive/v3/files/abc",
            allowed_hosts=("googleapis.com",),
        )
    with pytest.raises(ValueError):
        url_validator.validate_outbound_https_url(
            "https://[2001:db8::1]/files",
            allowed_hosts=("googleapis.com",),
        )

    assert hasattr(sse_hub, "run_asyncpg_listen_loop")
    assert hasattr(worker_pkg, "run_srt_stage")
    assert callable(worker_pkg.run_worker_loop)
    assert "backend.app.worker.__main__" in sys.modules

    # Verify semaphore monkeypatch on package facade actually resets cache in state.py
    async def _check_semaphore_reset():
        sem1 = worker_pkg._get_whisper_semaphore()
        monkeypatch.setattr("backend.app.worker._whisper_semaphore", None)
        monkeypatch.setattr("backend.app.worker._whisper_semaphore_loop", None)
        monkeypatch.setattr("backend.app.worker._whisper_semaphore_limit", 0)
        sem2 = worker_pkg._get_whisper_semaphore()
        assert sem1 is not sem2

    asyncio.run(_check_semaphore_reset())


def test_docker_compose_shared_build_args_parity():
    compose_raw = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    compose_data = yaml.safe_load(compose_raw)

    services = compose_data["services"]
    web_api = services["web-api"]
    media_worker = services["media-worker"]

    assert web_api["image"] == "nozvi-studio:latest"
    assert media_worker["image"] == "nozvi-studio:latest"
    assert web_api["build"] == media_worker["build"]

    expected_args = {
        "VITE_SUPABASE_URL",
        "VITE_SUPABASE_ANON_KEY",
        "VITE_GOOGLE_API_KEY",
        "VITE_GOOGLE_APP_ID",
    }
    assert set(web_api["build"]["args"].keys()) == expected_args
    assert set(media_worker["build"]["args"].keys()) == expected_args
