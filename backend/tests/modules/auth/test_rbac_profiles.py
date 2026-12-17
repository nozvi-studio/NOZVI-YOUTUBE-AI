import asyncio
from datetime import datetime, timezone
from uuid import UUID
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.core.database import get_db
from backend.app.core.security import require_admin
from backend.app.main import app
from backend.app.models.profile import Profile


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


def _make_profile(
    *,
    user_id: str = "550e8400-e29b-41d4-a716-446655440000",
    email: str = "minh@nozvi.studio",
    full_name: str = "Nguyễn Minh",
    role: str = "admin",
    is_active: bool = True,
) -> Profile:
    now = datetime(2026, 11, 22, 9, 0, 0, tzinfo=timezone.utc)
    return Profile(
        id=UUID(user_id),
        email=email,
        full_name=full_name,
        role=role,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


def _run_with_mock_db(
    monkeypatch: pytest.MonkeyPatch,
    profile: Profile | None,
    jwt_role: str = "authenticated",
):
    monkeypatch.setattr(
        "backend.app.core.security.decode_supabase_jwt",
        lambda token: {
            "sub": "550e8400-e29b-41d4-a716-446655440000",
            "email": "minh@nozvi.studio",
            "role": jwt_role,
        },
    )

    async def _override_get_db():
        yield _FakeAsyncSession(profile)

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def test_auth_me_returns_camel_case_profile_from_db(monkeypatch: pytest.MonkeyPatch):
    profile = _make_profile(role="admin", is_active=True)
    try:
        client = _run_with_mock_db(monkeypatch, profile)
        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer valid-supabase-token"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == "550e8400-e29b-41d4-a716-446655440000"
        assert data["email"] == "minh@nozvi.studio"
        assert data["fullName"] == "Nguyễn Minh"
        assert data["role"] == "admin"
        assert data["isActive"] is True
        assert "createdAt" in data
        assert "avatar_url" not in data
        assert "avatarUrl" not in data
    finally:
        app.dependency_overrides.clear()


def test_auth_me_uses_db_role_ignoring_jwt_role(monkeypatch: pytest.MonkeyPatch):
    profile = _make_profile(role="member", is_active=True)
    try:
        client = _run_with_mock_db(monkeypatch, profile, jwt_role="admin")
        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer valid-supabase-token"},
        )
        assert res.status_code == 200
        assert res.json()["role"] == "member"
    finally:
        app.dependency_overrides.clear()


def test_auth_me_fail_closed_403_when_profile_missing(monkeypatch: pytest.MonkeyPatch):
    try:
        client = _run_with_mock_db(monkeypatch, None)
        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer valid-supabase-token"},
        )
        assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_auth_me_fail_closed_403_when_user_inactive(monkeypatch: pytest.MonkeyPatch):
    inactive_profile = _make_profile(role="member", is_active=False)
    try:
        client = _run_with_mock_db(monkeypatch, inactive_profile)
        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer valid-supabase-token"},
        )
        assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_auth_me_rejects_missing_bearer_token_401():
    async def _override_get_db():
        yield _FakeAsyncSession(None)

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        res = client.get("/api/v1/auth/me")
        assert res.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_require_admin_allows_admin_and_blocks_member_403():
    admin_profile = _make_profile(role="admin", is_active=True)
    member_profile = _make_profile(role="member", is_active=True)

    allowed = asyncio.run(require_admin(current_profile=admin_profile))
    assert allowed.role == "admin"

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(require_admin(current_profile=member_profile))
    assert exc_info.value.status_code == 403


def test_legacy_verify_token_endpoint_deleted_404():
    client = TestClient(app)
    res = client.post("/api/v1/auth/verify-token", json={"token": "anything"})
    assert res.status_code == 404
