import asyncio
from collections import namedtuple
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from backend.app.core import config as config_module
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import create_app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask, UserDriveCredential
from backend.app.modules.drive.drive_client import GOOGLE_DRIVE_FILE_SCOPE
from backend.app.modules.pipeline.tus_uploads import (
    TUS_CORS_EXPOSE_HEADERS,
    cleanup_abandoned_tus_uploads,
    create_phase3_tus_router,
    handle_tus_upload_complete,
    verify_tus_upload_ownership,
)
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


def _make_profile(email: str = "editor@nozvi.studio") -> Profile:
    return Profile(
        id=uuid4(),
        email=email,
        full_name="Tran Quoc Bao",
        role="member",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_tus_endpoints_require_bearer_auth_401():
    test_app = create_app()
    client = TestClient(test_app)

    assert client.post("/api/v1/transvoice/uploads").status_code == 401
    assert client.head("/api/v1/transvoice/uploads/upload-abc").status_code == 401
    assert client.patch("/api/v1/transvoice/uploads/upload-abc").status_code == 401
    assert client.delete("/api/v1/transvoice/uploads/upload-abc").status_code == 401


def test_init_local_upload_batch_rejects_507_when_disk_ledger_insufficient(monkeypatch):
    monkeypatch.setattr(config_module.settings, "MIN_FREE_DISK_GB", 40)
    test_app = create_app()
    profile = _make_profile()
    now = datetime.now(timezone.utc)
    cred = UserDriveCredential(
        user_id=profile.id,
        google_email=profile.email,
        encrypted_refresh_token="v1:seeded-ciphertext",
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(credentials=[cred])

    DiskUsage = namedtuple("usage", ["total", "used", "free"])
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _path: DiskUsage(
            total=100 * 1024**3,
            used=80 * 1024**3,
            free=20 * 1024**3,
        ),
    )

    async def _override_profile():
        return profile

    async def _override_db():
        yield fake_db

    test_app.dependency_overrides[get_current_profile] = _override_profile
    test_app.dependency_overrides[get_db] = _override_db
    test_app.dependency_overrides[get_local_db] = _override_db
    client = TestClient(test_app)
    try:
        resp = client.post(
            "/api/v1/transvoice/batches/upload/init",
            json={
                "outputMode": "batch_root",
                "defaultOutputFolderId": "1RootOutputFolderId0001",
                "defaultOutputFolderName": "SRT_Output_Local",
                "files": [
                    {
                        "fileName": "Local_Video_14GB.mp4",
                        "fileSize": 14 * 1024 * 1024 * 1024,
                    }
                ],
            },
        )
        assert resp.status_code == 507
    finally:
        test_app.dependency_overrides.clear()


def test_tus_enforces_per_upload_ownership_on_head_patch_delete_403_or_404():
    owner_a = _make_profile(email="owner@nozvi.studio")
    other_profile = _make_profile(email="attacker@nozvi.studio")
    now = datetime.now(timezone.utc)
    task = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=owner_a.id,
        file_name="Private.mp4",
        file_size=1024,
        source_type="upload",
        tus_upload_id="upload-owned-by-user-a",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        status="uploading",
        progress_pct=10,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(tasks=[task])

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            verify_tus_upload_ownership(
                upload_id="upload-owned-by-user-a",
                current_profile=other_profile,
                db=fake_db,
            )
        )
    assert exc_info.value.status_code in (403, 404)


def test_tus_upload_complete_moves_file_and_queues_task(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))
    uploaded = tmp_path / "raw-tus-file"
    uploaded.write_bytes(b"fake-mp4-bytes")

    now = datetime.now(timezone.utc)
    batch_id = uuid4()
    task_id = uuid4()
    batch = DubBatch(
        id=batch_id,
        user_id=uuid4(),
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolderId0001",
        status="uploading",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=task_id,
        batch_id=batch_id,
        user_id=batch.user_id,
        file_name="Local_Video.mp4",
        file_size=14,
        source_type="upload",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        status="uploading",
        progress_pct=90,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[task])

    asyncio.run(
        handle_tus_upload_complete(
            file_location=str(uploaded),
            metadata={"taskId": str(task_id), "filename": "Local_Video.mp4"},
            db=fake_db,
        )
    )
    target_path = tmp_path / "data" / "Local_Video" / "Local_Video.mp4"
    assert target_path.is_file()
    assert target_path.read_bytes() == b"fake-mp4-bytes"
    assert task.resolved_output_folder_id == "Local_Video"
    assert task.status == "queued"
    assert task.progress_pct == 90


def test_tus_upload_complete_sets_monotonic_30_pct_from_zero(tmp_path: Path, monkeypatch):
    import json

    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    uploaded = tmp_path / "raw-tus-file-zero"
    uploaded.write_bytes(b"fake-mp4-bytes-zero")

    now = datetime.now(timezone.utc)
    batch_id = uuid4()
    task_id = uuid4()
    batch = DubBatch(
        id=batch_id,
        user_id=uuid4(),
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="uploading",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=task_id,
        batch_id=batch_id,
        user_id=batch.user_id,
        file_name="Local_Zero_Start.mp4",
        file_size=19,
        source_type="upload",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="uploading",
        progress_pct=0,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[task])

    asyncio.run(
        handle_tus_upload_complete(
            file_location=str(uploaded),
            metadata={"taskId": str(task_id), "filename": "Local_Zero_Start.mp4"},
            db=fake_db,
        )
    )
    assert task.status == "queued"
    assert task.progress_pct == 30
    task_events = [
        json.loads(payload)
        for _channel, payload in fake_db.notifications
        if '"task_update"' in payload
    ]
    assert task_events
    assert task_events[-1]["progressPct"] == 30


def test_abandoned_tus_janitor_removes_stale_uploads_after_ttl(tmp_path: Path):
    tus_dir = tmp_path / "tus_staging"
    tus_dir.mkdir(parents=True, exist_ok=True)

    stale_file = tus_dir / "abandoned-upload-1"
    fresh_file = tus_dir / "active-upload-2"
    stale_file.write_bytes(b"stale-data")
    fresh_file.write_bytes(b"fresh-data")

    old_ts = (datetime.now(timezone.utc) - timedelta(hours=10)).timestamp()
    os.utime(stale_file, (old_ts, old_ts))

    fake_db = FakeAsyncSession()
    removed = asyncio.run(
        cleanup_abandoned_tus_uploads(
            workspace_dir=tmp_path,
            db=fake_db,
            ttl_hours=6,
        )
    )
    assert removed >= 1
    assert not stale_file.exists()
    assert fresh_file.exists()


def test_cors_exposes_required_tus_headers():
    tus_router = create_phase3_tus_router()
    assert tus_router is not None

    test_app = create_app()
    client = TestClient(test_app)
    resp = client.post(
        "/api/v1/transvoice/uploads",
        headers={"Origin": "http://localhost:5173"},
    )
    exposed = resp.headers.get("access-control-expose-headers", "")
    for header_name in TUS_CORS_EXPOSE_HEADERS:
        assert header_name.lower() in exposed.lower()
