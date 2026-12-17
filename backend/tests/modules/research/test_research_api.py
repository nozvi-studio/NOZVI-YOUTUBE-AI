from datetime import datetime, timezone
from uuid import UUID

from fastapi.testclient import TestClient

from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile


def _dummy_active_profile() -> Profile:
    now = datetime(2026, 11, 22, 9, 0, 0, tzinfo=timezone.utc)
    return Profile(
        id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        email="member@nozvi.studio",
        full_name="Trần Quốc Bảo",
        role="member",
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_legacy_api_status_removed():
    client = TestClient(app)
    res = client.get("/api/status")
    assert res.status_code == 404
    assert res.headers["content-type"].startswith("application/json")


def test_research_scan_empty_channels_422():
    app.dependency_overrides[get_current_profile] = _dummy_active_profile
    try:
        client = TestClient(app)
        res = client.post("/api/v1/research/scan", json={"channels": []})
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_research_scan_over_20_channels_422():
    app.dependency_overrides[get_current_profile] = _dummy_active_profile
    try:
        client = TestClient(app)
        channels = [f"https://www.youtube.com/@chan{i}" for i in range(21)]
        res = client.post("/api/v1/research/scan", json={"channels": channels})
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_research_transcript_invalid_video_id_422():
    app.dependency_overrides[get_current_profile] = _dummy_active_profile
    try:
        client = TestClient(app)
        res = client.get("/api/v1/research/transcript/bad_id")
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()
