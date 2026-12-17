from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import (
    DubBatch,
    DubTask,
    DubTaskChunk,
    UserDriveCredential,
)
from backend.app.schemas.transvoice import MAX_FILE_SIZE_BYTES
from backend.app.modules.drive.drive_client import GOOGLE_DRIVE_FILE_SCOPE
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


def _make_profile(email: str = "editor@nozvi.studio") -> Profile:
    return Profile(
        id=uuid4(),
        email=email,
        full_name="Nguyen Minh Anh",
        role="admin",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _make_active_credential(profile: Profile) -> UserDriveCredential:
    now = datetime.now(timezone.utc)
    return UserDriveCredential(
        user_id=profile.id,
        google_email=profile.email,
        encrypted_refresh_token="v1:seeded-ciphertext",
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=now,
        updated_at=now,
    )


def _with_overrides(profile: Profile, fake_db: FakeAsyncSession):
    async def _override_profile():
        return profile

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_current_profile] = _override_profile
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_local_db] = _override_db


def _drive_file(idx: int, folder_override: str | None = None) -> dict:
    return {
        "fileId": f"1DriveFileIdExample_{idx:03d}",
        "fileName": f"Tap_{idx:02d}_Long_Video.mp4",
        "fileSize": 13 * 1024 * 1024 * 1024,
        "targetOutputFolderId": folder_override,
    }


def test_create_drive_batch_returns_202_immediately_for_30_files_and_allows_stacking():
    profile = _make_profile()
    fake_db = FakeAsyncSession(credentials=[_make_active_credential(profile)])
    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        payload_batch_1 = {
            "outputMode": "batch_root",
            "defaultOutputFolderId": "1RootOutputFolderId0001",
            "defaultOutputFolderName": "SRT_Output_Thang_11",
            "defaultOutputFolderLink": "https://drive.google.com/drive/folders/1RootOutputFolderId0001",
            "files": [_drive_file(i) for i in range(1, 31)],
        }
        resp1 = client.post("/api/v1/transvoice/batches/drive", json=payload_batch_1)
        assert resp1.status_code == 202
        assert resp1.json()["totalFiles"] == 30
        assert resp1.json()["status"] == "queued"

        payload_batch_2 = {
            "outputMode": "batch_root",
            "defaultOutputFolderId": "1RootOutputFolderId0002",
            "defaultOutputFolderName": "SRT_Output_Batch_2",
            "defaultOutputFolderLink": "https://drive.google.com/drive/folders/1RootOutputFolderId0002",
            "files": [_drive_file(i) for i in range(31, 36)],
        }
        resp2 = client.post("/api/v1/transvoice/batches/drive", json=payload_batch_2)
        assert resp2.status_code == 202
        assert resp2.json()["totalFiles"] == 5
        assert len(fake_db.batches) == 2
        assert len(fake_db.tasks) == 35
    finally:
        app.dependency_overrides.clear()


def test_account_asr_choice_applies_to_new_tasks_only(monkeypatch):
    profile = _make_profile()
    db = FakeAsyncSession(credentials=[_make_active_credential(profile)])
    _with_overrides(profile, db)
    client = TestClient(app)
    path = "/api/v1/auth/me/asr"
    monkeypatch.setattr(settings, "ASR_PROVIDER", "faster_whisper")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    try:
        body = client.get(path).json()
        # `ocrAvailable` (Hardsub OCR, Phase 2) depends on the host's OCR install.
        assert isinstance(body.pop("ocrAvailable"), bool)
        assert body == {"provider": "faster_whisper", "groqAvailable": False}
        assert client.put(path, json={"provider": "groq"}).status_code == 409
        monkeypatch.setattr(settings, "GROQ_API_KEY", "test")
        for index, provider in enumerate(("groq", "faster_whisper")):
            assert client.put(path, json={"provider": provider}).status_code == 200
            assert client.get(path).json()["provider"] == provider
            result = client.post("/api/v1/transvoice/batches/drive", json={
                "outputMode": "per_video", "files": [_drive_file(index)],
            })
            assert result.status_code == 202
        assert [task.asr_provider for task in db.tasks] == ["groq", "faster_whisper"]
    finally:
        app.dependency_overrides.clear()


def test_create_drive_batch_supports_batch_root_and_per_video_modes():
    profile = _make_profile()
    fake_db = FakeAsyncSession(credentials=[_make_active_credential(profile)])
    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        per_video_payload = {
            "outputMode": "per_video",
            "defaultOutputFolderId": None,
            "defaultOutputFolderName": None,
            "defaultOutputFolderLink": None,
            "files": [
                _drive_file(1, folder_override="1PerVideoFolderId0001"),
                _drive_file(2, folder_override="1PerVideoFolderId0002"),
            ],
        }
        resp = client.post("/api/v1/transvoice/batches/drive", json=per_video_payload)
        assert resp.status_code == 202
        body = resp.json()
        assert body["outputMode"] == "per_video"
        assert all(task["createVideoSubfolder"] is True for task in body["tasks"])
    finally:
        app.dependency_overrides.clear()


def test_create_drive_batch_rejects_invalid_drive_id_or_over_15gb_422():
    profile = _make_profile()
    fake_db = FakeAsyncSession(credentials=[_make_active_credential(profile)])
    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        bad_id_resp = client.post(
            "/api/v1/transvoice/batches/drive",
            json={
                "outputMode": "batch_root",
                "defaultOutputFolderId": "1RootOutputFolderId0001",
                "files": [
                    {
                        "fileId": "../etc/passwd",
                        "fileName": "bad.mp4",
                        "fileSize": 1024,
                    }
                ],
            },
        )
        assert bad_id_resp.status_code == 422

        oversize_resp = client.post(
            "/api/v1/transvoice/batches/drive",
            json={
                "outputMode": "batch_root",
                "defaultOutputFolderId": "1RootOutputFolderId0001",
                "files": [
                    {
                        "fileId": "1ValidDriveFileId12345",
                        "fileName": "huge.mp4",
                        "fileSize": MAX_FILE_SIZE_BYTES + 1,
                    }
                ],
            },
        )
        assert oversize_resp.status_code == 422

        valid_boundary_resp = client.post(
            "/api/v1/transvoice/batches/drive",
            json={
                "outputMode": "batch_root",
                "defaultOutputFolderId": "1RootOutputFolderId0001",
                "files": [
                    {
                        "fileId": "1ValidDriveFileId12345",
                        "fileName": "exact_15gb.mp4",
                        "fileSize": MAX_FILE_SIZE_BYTES,
                    }
                ],
            },
        )
        assert valid_boundary_resp.status_code == 202
    finally:
        app.dependency_overrides.clear()


def test_batch_and_task_endpoints_enforce_strict_user_isolation_404():
    owner_a = _make_profile(email="owner-a@nozvi.studio")
    user_b = _make_profile(email="user-b@nozvi.studio")
    now = datetime.now(timezone.utc)
    batch_a = DubBatch(
        id=uuid4(),
        user_id=owner_a.id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolderId0001",
        status="queued",
        created_at=now,
        updated_at=now,
    )
    task_a = DubTask(
        id=uuid4(),
        batch_id=batch_a.id,
        user_id=owner_a.id,
        file_name="OwnerA_Video.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1OwnerADriveFile0001",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        status="failed",
        progress_pct=20,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch_a], tasks=[task_a])
    _with_overrides(user_b, fake_db)
    client = TestClient(app)
    try:
        assert client.get(f"/api/v1/transvoice/batches/{batch_a.id}").status_code == 404
        assert client.post(f"/api/v1/transvoice/tasks/{task_a.id}/cancel").status_code == 404
        assert client.post(f"/api/v1/transvoice/tasks/{task_a.id}/retry").status_code == 404
        assert (
            client.post(f"/api/v1/transvoice/batches/{batch_a.id}/retry-failed").status_code
            == 404
        )
    finally:
        app.dependency_overrides.clear()


def test_retry_task_and_retry_failed_batch_preserve_completed_chunks_and_resolved_folder():
    profile = _make_profile()
    now = datetime.now(timezone.utc)
    batch = DubBatch(
        id=uuid4(),
        user_id=profile.id,
        total_files=2,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolderId0001",
        status="partial_failed",
        created_at=now,
        updated_at=now,
    )
    task_1 = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=profile.id,
        file_name="Failed_01.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1FailedDriveFile0001",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        resolved_output_folder_id="1ResolvedSubFolder001",
        status="failed",
        progress_pct=40,
        attempts=3,
        max_attempts=3,
        error_code="whisper_failed",
        error_message="Loi tam thoi",
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    task_2 = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=profile.id,
        file_name="Failed_02.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1FailedDriveFile0002",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        resolved_output_folder_id="1ResolvedSubFolder002",
        status="failed",
        progress_pct=15,
        attempts=2,
        max_attempts=3,
        error_code="whisper_failed",
        error_message="Loi tam thoi",
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    completed_chunk = DubTaskChunk(
        id=uuid4(),
        task_id=task_1.id,
        chunk_index=0,
        start_ms=0,
        end_ms=900_000,
        status="completed",
        transcript_json={"segments": [{"start": 0.0, "end": 1.0, "text": "ok"}]},
        updated_at=now,
    )
    fake_db = FakeAsyncSession(
        credentials=[_make_active_credential(profile)],
        batches=[batch],
        tasks=[task_1, task_2],
        chunks=[completed_chunk],
    )
    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        retry_single = client.post(f"/api/v1/transvoice/tasks/{task_1.id}/retry")
        assert retry_single.status_code == 202
        body = retry_single.json()
        assert body["status"] == "queued"
        assert body["attempts"] == 0
        assert body["resolvedOutputFolderId"] == "1ResolvedSubFolder001"
        assert len(fake_db.chunks) == 1

        retry_batch = client.post(f"/api/v1/transvoice/batches/{batch.id}/retry-failed")
        assert retry_batch.status_code == 202
        assert retry_batch.json()["retriedCount"] == 1
        assert task_2.status == "queued"
    finally:
        app.dependency_overrides.clear()


def test_cancel_completed_task_returns_409():
    profile = _make_profile()
    now = datetime.now(timezone.utc)
    batch = DubBatch(
        id=uuid4(),
        user_id=profile.id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolderId0001",
        status="completed",
        created_at=now,
        updated_at=now,
    )
    completed_task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=profile.id,
        file_name="Done.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1DoneDriveFile00001",
        target_output_folder_id="1RootOutputFolderId0001",
        create_video_subfolder=True,
        status="completed",
        progress_pct=100,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[completed_task])
    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        resp = client.post(f"/api/v1/transvoice/tasks/{completed_task.id}/cancel")
        assert resp.status_code == 409
    finally:
        app.dependency_overrides.clear()
