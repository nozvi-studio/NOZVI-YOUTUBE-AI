from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core import config as config_module
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import UserDriveCredential
from backend.app.modules.drive.drive_client import (
    GOOGLE_DRIVE_FILE_SCOPE,
    GOOGLE_DRIVE_OAUTH_SCOPES,
    DriveTokenRevokedError,
)
from backend.app.shared.token_crypto import (
    ENCRYPTED_TOKEN_PREFIX,
    OAUTH_TX_COOKIE_NAME,
    decrypt_refresh_token,
    encrypt_refresh_token,
    seal_oauth_transaction,
)
from backend.tests.support.fakes import FakeAsyncSession

TEST_KEY_HEX = "0123456789abcdef" * 4


def _make_profile(role: str = "member") -> Profile:
    return Profile(
        id=uuid4(),
        email="editor@nozvi.studio",
        full_name="Tran Quoc Bao",
        role=role,
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _with_overrides(profile: Profile, fake_db: FakeAsyncSession):
    async def _override_profile():
        return profile

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_current_profile] = _override_profile
    app.dependency_overrides[get_db] = _override_db


def _patch_oauth_settings(monkeypatch) -> None:
    monkeypatch.setattr(config_module.settings, "TOKEN_ENCRYPTION_KEY", TEST_KEY_HEX)
    monkeypatch.setattr(config_module.settings, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(config_module.settings, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setattr(
        config_module.settings,
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://localhost:8000/api/v1/drive/oauth/callback",
    )


def test_encrypt_and_decrypt_refresh_token_roundtrip_with_aad():
    user_id = str(uuid4())
    plaintext = "1//0g-google-refresh-token-example"

    cipher_a = encrypt_refresh_token(plaintext, user_id, TEST_KEY_HEX)
    cipher_b = encrypt_refresh_token(plaintext, user_id, TEST_KEY_HEX)

    assert cipher_a.startswith(ENCRYPTED_TOKEN_PREFIX)
    assert cipher_b.startswith(ENCRYPTED_TOKEN_PREFIX)
    assert cipher_a != cipher_b
    assert decrypt_refresh_token(cipher_a, user_id, TEST_KEY_HEX) == plaintext
    assert decrypt_refresh_token(cipher_b, user_id, TEST_KEY_HEX) == plaintext


def test_decrypt_rejects_mismatched_user_id_aad():
    owner_id = str(uuid4())
    attacker_id = str(uuid4())
    ciphertext = encrypt_refresh_token("1//0g-secret-refresh-token", owner_id, TEST_KEY_HEX)

    try:
        decrypt_refresh_token(ciphertext, attacker_id, TEST_KEY_HEX)
    except ValueError:
        return
    raise AssertionError("Expected ValueError when decrypting with mismatched AAD user_id")


def test_drive_oauth_start_requires_auth_and_sets_encrypted_cookie_with_pkce(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    client = TestClient(app)
    unauth = client.post("/api/v1/drive/oauth/start")
    assert unauth.status_code == 401

    profile = _make_profile()
    fake_db = FakeAsyncSession()
    _with_overrides(profile, fake_db)
    try:
        resp = client.post("/api/v1/drive/oauth/start")
        assert resp.status_code == 200
        body = resp.json()
        parsed = urlparse(body["authUrl"])
        query = parse_qs(parsed.query)

        assert parsed.scheme == "https"
        assert parsed.netloc == "accounts.google.com"
        # drive.readonly was added deliberately (d04e3d5) for the Drive link scanner.
        assert query["scope"] == [GOOGLE_DRIVE_OAUTH_SCOPES]
        assert query["access_type"] == ["offline"]
        assert query["prompt"] == ["consent"]
        assert query["code_challenge_method"] == ["S256"]
        assert query.get("code_challenge")
        assert query.get("state")

        set_cookie = resp.headers.get("set-cookie", "")
        assert OAUTH_TX_COOKIE_NAME in set_cookie
        assert "httponly" in set_cookie.lower()
        assert "samesite=lax" in set_cookie.lower()
    finally:
        app.dependency_overrides.clear()


def test_drive_oauth_callback_rejects_missing_or_mismatched_state_400(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    fake_db = FakeAsyncSession()

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        resp = client.get(
            "/api/v1/drive/oauth/callback",
            params={"code": "fake-code", "state": "unmatched-state"},
            follow_redirects=False,
        )
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_drive_oauth_callback_exchanges_code_fetches_email_and_encrypts_token(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    user_uuid = uuid4()
    sealed_cookie = seal_oauth_transaction(
        {
            "user_id": str(user_uuid),
            "state": "valid-csrf-state",
            "code_verifier": "valid-pkce-verifier-string",
            "exp": int(datetime.now(timezone.utc).timestamp()) + 300,
        },
        TEST_KEY_HEX,
    )

    async def _fake_exchange(**_kwargs):
        return {
            "access_token": "ya29.fake-access",
            "refresh_token": "1//0g-real-refresh-token",
            "scope": GOOGLE_DRIVE_FILE_SCOPE,
            "expires_in": 3600,
        }

    async def _fake_email(_access_token: str) -> str:
        return "editor@nozvi.studio"

    monkeypatch.setattr("backend.app.modules.drive.drive_client.exchange_oauth_code", _fake_exchange)
    monkeypatch.setattr("backend.app.modules.drive.drive_client.fetch_drive_user_email", _fake_email)

    fake_db = FakeAsyncSession()

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        client.cookies.set(OAUTH_TX_COOKIE_NAME, sealed_cookie)
        resp = client.get(
            "/api/v1/drive/oauth/callback",
            params={"code": "auth-code-123", "state": "valid-csrf-state"},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "drive_connected=1" in resp.headers.get("location", "")
        assert len(fake_db.credentials) == 1
        saved = fake_db.credentials[0]
        assert saved.user_id == user_uuid
        assert saved.google_email == "editor@nozvi.studio"
        assert saved.encrypted_refresh_token.startswith(ENCRYPTED_TOKEN_PREFIX)
        assert "1//0g-real-refresh-token" not in saved.encrypted_refresh_token
    finally:
        app.dependency_overrides.clear()


def test_picker_token_returns_short_lived_access_token_never_refresh_token(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    profile = _make_profile()
    cred = UserDriveCredential(
        user_id=profile.id,
        google_email="editor@nozvi.studio",
        encrypted_refresh_token="v1:seeded-ciphertext",
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    fake_db = FakeAsyncSession(credentials=[cred])

    monkeypatch.setattr(
        "backend.app.shared.token_crypto.decrypt_refresh_token",
        lambda _ct, _uid, _key: "1//0g-valid-refresh-token",
    )

    async def _fake_refresh(**_kwargs):
        return {"access_token": "ya29.short-lived-picker", "expires_in": 3600}

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_client.refresh_google_access_token",
        _fake_refresh,
    )

    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        resp = client.post("/api/v1/drive/picker-token")
        assert resp.status_code == 200
        body = resp.json()
        assert body["accessToken"] == "ya29.short-lived-picker"
        assert body["expiresIn"] == 3600
        assert body["googleEmail"] == "editor@nozvi.studio"
        assert "refreshToken" not in body
        assert "refresh_token" not in body
    finally:
        app.dependency_overrides.clear()


def test_picker_token_marks_revoked_and_returns_409_on_invalid_grant(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    profile = _make_profile()
    cred = UserDriveCredential(
        user_id=profile.id,
        google_email="editor@nozvi.studio",
        encrypted_refresh_token="v1:seeded-ciphertext",
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    fake_db = FakeAsyncSession(credentials=[cred])

    monkeypatch.setattr(
        "backend.app.shared.token_crypto.decrypt_refresh_token",
        lambda _ct, _uid, _key: "1//0g-revoked-refresh-token",
    )

    async def _fake_revoked(**_kwargs):
        raise DriveTokenRevokedError("invalid_grant")

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_client.refresh_google_access_token",
        _fake_revoked,
    )

    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        resp = client.post("/api/v1/drive/picker-token")
        assert resp.status_code == 409
        assert "Google Drive" in resp.json().get("detail", "")
        assert cred.status == "revoked"
    finally:
        app.dependency_overrides.clear()


def test_disconnect_revokes_google_token_and_deletes_credential(monkeypatch):
    _patch_oauth_settings(monkeypatch)
    profile = _make_profile()
    cred = UserDriveCredential(
        user_id=profile.id,
        google_email="editor@nozvi.studio",
        encrypted_refresh_token="v1:seeded-ciphertext",
        scope=GOOGLE_DRIVE_FILE_SCOPE,
        status="active",
        connected_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    fake_db = FakeAsyncSession(credentials=[cred])
    revoked_tokens: list[str] = []

    monkeypatch.setattr(
        "backend.app.shared.token_crypto.decrypt_refresh_token",
        lambda _ct, _uid, _key: "1//0g-token-to-revoke",
    )

    async def _fake_revoke(token: str) -> None:
        revoked_tokens.append(token)

    monkeypatch.setattr("backend.app.modules.drive.drive_client.revoke_google_token", _fake_revoke)

    _with_overrides(profile, fake_db)
    client = TestClient(app)
    try:
        resp = client.delete("/api/v1/drive/connection")
        assert resp.status_code == 200
        assert resp.json() == {"disconnected": True}
        assert revoked_tokens == ["1//0g-token-to-revoke"]
        assert fake_db.credentials == []
    finally:
        app.dependency_overrides.clear()
