from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.schemas.transvoice import (
    CreateDriveBatchFileInput,
    UpdateTaskRequest,
)
from backend.app.modules.drive import drive_client
from backend.app.modules.drive import drive_provider


def _make_profile() -> Profile:
    return Profile(
        id=uuid.uuid4(),
        email="scanner@nozvi.test",
        full_name="Scanner User",
        role="member",
        is_active=True,
    )


def test_parse_google_drive_url_supports_folder_file_and_rejects_invalid():
    kind, drive_id = drive_client.parse_google_drive_url(
        "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWx?usp=sharing"
    )
    assert kind == "folder"
    assert drive_id == "1AbCdEfGhIjKlMnOpQrStUvWx"

    kind2, drive_id2 = drive_client.parse_google_drive_url(
        "https://drive.google.com/file/d/9ZyXwVuTsRqPoNmLkJiHgFeDc/view"
    )
    assert kind2 == "file"
    assert drive_id2 == "9ZyXwVuTsRqPoNmLkJiHgFeDc"

    kind3, drive_id3 = drive_client.parse_google_drive_url(
        "https://drive.google.com/open?id=1234567890abcdef"
    )
    assert kind3 == "unknown"
    assert drive_id3 == "1234567890abcdef"

    with pytest.raises(ValueError):
        drive_client.parse_google_drive_url("https://evil.example.com/drive/folders/1234567890abcd")

    with pytest.raises(ValueError):
        drive_client.parse_google_drive_url("https://drive.google.com/drive/folders/bad'quote")


def test_has_drive_read_scope_checks_readonly_and_full_scopes():
    assert drive_client.has_drive_read_scope(drive_client.GOOGLE_DRIVE_FILE_SCOPE) is False
    assert drive_client.has_drive_read_scope(drive_client.GOOGLE_DRIVE_OAUTH_SCOPES) is True
    assert drive_client.has_drive_read_scope("https://www.googleapis.com/auth/drive") is True
    assert drive_client.has_drive_read_scope(None) is False


def test_pipeline_steps_schema_normalization_and_validation():
    item = CreateDriveBatchFileInput(
        fileId="1AbCdEfGhIjKlMnOpQrStUvWx",
        fileName="Tap_01.mp4",
        fileSize=1024,
        pipelineSteps=["tts", "srt"],
    )
    # Steps cascade: choosing TTS also runs translate and render (render merged into the TTS step).
    assert item.pipeline_steps == ["srt", "translate", "tts", "render"]

    default_item = CreateDriveBatchFileInput(
        fileId="1AbCdEfGhIjKlMnOpQrStUvWx",
        fileName="Tap_02.mp4",
        fileSize=1024,
    )
    assert default_item.pipeline_steps == ["srt"]

    patch = UpdateTaskRequest(pipelineSteps=["translate", "tts"])
    assert patch.file_name is None
    assert patch.pipeline_steps == ["srt", "translate", "tts", "render"]

    with pytest.raises(ValueError):
        CreateDriveBatchFileInput(
            fileId="1AbCdEfGhIjKlMnOpQrStUvWx",
            fileName="Tap_03.mp4",
            fileSize=1024,
            pipelineSteps=["invalid_step"],
        )


def test_scan_drive_link_endpoint_requires_read_scope_and_returns_videos(monkeypatch):
    profile = _make_profile()
    cred_state = {"scope": drive_client.GOOGLE_DRIVE_FILE_SCOPE}

    async def _fake_get_cred(self, user_id, db):
        return (
            SimpleNamespace(
                google_email="scanner@gmail.com",
                scope=cred_state["scope"],
                status="active",
            ),
            "ya29.fake_access_token",
            3600,
        )

    async def _fake_scan(access_token: str, raw_url: str):
        return {
            "source_kind": "folder",
            "source_id": "1AbCdEfGhIjKlMnOpQrStUvWx",
            "source_name": "Phim Bo 01",
            "videos": [
                {
                    "file_id": "1VideoFileId000001",
                    "file_name": "Tap_01.mp4",
                    "file_size": 52428800,
                    "mime_type": "video/mp4",
                }
            ],
            "skipped_count": 1,
            "truncated": False,
        }

    monkeypatch.setattr(
        drive_provider.PersonalOAuthDriveProvider,
        "get_credential_and_token",
        _fake_get_cred,
    )
    monkeypatch.setattr(drive_client, "scan_drive_link", _fake_scan)

    async def _override_db():
        yield SimpleNamespace()

    async def _override_profile():
        return profile

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_profile] = _override_profile
    try:
        client = TestClient(app)

        # 1. Without drive.readonly scope -> 409 prompting reconnect
        res_409 = client.post(
            "/api/v1/drive/scan-link",
            json={"url": "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWx"},
        )
        assert res_409.status_code == 409

        # 2. With drive.readonly scope -> 200 with scanned videos
        cred_state["scope"] = drive_client.GOOGLE_DRIVE_OAUTH_SCOPES
        res_200 = client.post(
            "/api/v1/drive/scan-link",
            json={"url": "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWx"},
        )
        assert res_200.status_code == 200, res_200.text
        body = res_200.json()
        assert body["sourceKind"] == "folder"
        assert body["sourceName"] == "Phim Bo 01"
        assert body["skippedCount"] == 1
        assert len(body["videos"]) == 1
        assert body["videos"][0]["fileId"] == "1VideoFileId000001"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_profile, None)
