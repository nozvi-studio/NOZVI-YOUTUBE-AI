from datetime import datetime, timezone
from uuid import UUID
import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.shared.url_validator import validate_outbound_youtube_url


class _FakeResult:
    def __init__(self, profile: Profile | None) -> None:
        self._profile = profile

    def scalar_one_or_none(self) -> Profile | None:
        return self._profile


class _FakeAsyncSession:
    def __init__(self, profile: Profile | None) -> None:
        self._profile = profile

    async def execute(self, stmt, *args, **kwargs) -> _FakeResult:
        return _FakeResult(self._profile)


def _make_profile(*, is_active: bool = True) -> Profile:
    now = datetime(2026, 11, 22, 9, 0, 0, tzinfo=timezone.utc)
    return Profile(
        id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        email="member@nozvi.studio",
        full_name="Trần Quốc Bảo",
        role="member",
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


def test_research_endpoints_require_authentication_401():
    async def _override_get_db():
        yield _FakeAsyncSession(None)

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        assert client.get("/api/v1/research/status").status_code == 401
        assert (
            client.post("/api/v1/research/scan", json={"channels": ["@MrBeast"]}).status_code
            == 401
        )
        assert client.get("/api/v1/research/transcript/dQw4w9WgXcQ").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_research_endpoints_block_inactive_profile_403(monkeypatch: pytest.MonkeyPatch):
    inactive = _make_profile(is_active=False)
    monkeypatch.setattr(
        "backend.app.core.security.decode_supabase_jwt",
        lambda token: {
            "sub": "550e8400-e29b-41d4-a716-446655440000",
            "email": "member@nozvi.studio",
        },
    )

    async def _override_get_db():
        yield _FakeAsyncSession(inactive)

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        res = client.get(
            "/api/v1/research/status",
            headers={"Authorization": "Bearer valid-supabase-token"},
        )
        assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_legacy_api_routes_completely_removed_404():
    client = TestClient(app)
    for method, url in (
        ("GET", "/api/status"),
        ("POST", "/api/scan"),
        ("GET", "/api/transcript/dQw4w9WgXcQ"),
    ):
        res = client.request(method, url)
        assert res.status_code == 404
        assert res.headers["content-type"].startswith("application/json")


def test_transcript_video_id_regex_validation_422(monkeypatch: pytest.MonkeyPatch):
    active = _make_profile(is_active=True)
    app.dependency_overrides[get_current_profile] = lambda: active

    async def _fake_transcript(**kwargs):
        return {
            "videoId": "dQw4w9WgXcQ",
            "language": "English",
            "languageCode": "en",
            "isGenerated": False,
            "plainText": "ok",
            "segments": [],
        }

    monkeypatch.setattr(
        "backend.app.modules.research.transcript.fetch_video_transcript",
        _fake_transcript,
    )
    try:
        client = TestClient(app)
        assert client.get("/api/v1/research/transcript/short").status_code == 422
        assert client.get("/api/v1/research/transcript/too_long_video_id_123").status_code == 422
        assert client.get("/api/v1/research/transcript/abc$def!123").status_code == 422
        valid_res = client.get("/api/v1/research/transcript/dQw4w9WgXcQ")
        assert valid_res.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_scan_channels_max_length_validation_422(monkeypatch: pytest.MonkeyPatch):
    active = _make_profile(is_active=True)
    app.dependency_overrides[get_current_profile] = lambda: active
    monkeypatch.setattr("backend.app.core.config.settings.YOUTUBE_API_KEY", "test-yt-key")

    async def _fake_scan(**kwargs):
        return {
            "inputUrl": kwargs.get("raw_input", ""),
            "channelId": "UC123",
            "channelTitle": "Test",
            "videos": [],
            "error": None,
        }

    monkeypatch.setattr(
        "backend.app.modules.research.youtube.fetch_channel_top_videos",
        _fake_scan,
    )
    try:
        client = TestClient(app)
        too_many = [f"https://www.youtube.com/@chan{i}" for i in range(21)]
        assert (
            client.post("/api/v1/research/scan", json={"channels": too_many}).status_code
            == 422
        )
        ok_res = client.post(
            "/api/v1/research/scan",
            json={"channels": ["https://www.youtube.com/@chan1"]},
        )
        assert ok_res.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_outbound_url_validator_allows_youtube_and_googlevideo_https():
    yt_url = "https://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ"
    gv_url = "https://rr1---sn-8xgp1vo-xfgl.googlevideo.com/videoplayback?id=1"
    assert validate_outbound_youtube_url(yt_url) == yt_url
    assert validate_outbound_youtube_url(gv_url) == gv_url


def test_outbound_url_validator_blocks_ssrf_targets():
    blocked = [
        "http://www.youtube.com/api/timedtext?v=dQw4w9WgXcQ",
        "https://evilyoutube.com/api/timedtext",
        "https://127.0.0.1/admin",
        "https://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ]
    for bad_url in blocked:
        with pytest.raises(ValueError):
            validate_outbound_youtube_url(bad_url)


def test_research_500_does_not_leak_raw_exception_string(
    monkeypatch: pytest.MonkeyPatch,
):
    active = _make_profile(is_active=True)
    app.dependency_overrides[get_current_profile] = lambda: active

    async def _explode(**kwargs):
        raise RuntimeError("secret-db-dsn-xyz")

    monkeypatch.setattr(
        "backend.app.modules.research.transcript.fetch_video_transcript",
        _explode,
    )
    try:
        client = TestClient(app)
        res = client.get("/api/v1/research/transcript/dQw4w9WgXcQ")
        assert res.status_code == 500
        assert "secret-db-dsn-xyz" not in res.text
    finally:
        app.dependency_overrides.clear()
