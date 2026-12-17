from fastapi.testclient import TestClient

from backend.app.core.database import get_db
from backend.app.main import app


class _DummySession:
    pass


async def _override_get_db():
    yield _DummySession()


def test_verify_token_endpoint_permanently_removed():
    client = TestClient(app)
    res = client.post("/api/v1/auth/verify-token", json={"token": "mock-jwt-token-test"})
    assert res.status_code == 404


def test_auth_me_does_not_accept_mock_jwt_backdoor():
    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer mock-jwt-token-12345"},
        )
        assert res.status_code != 200
    finally:
        app.dependency_overrides.clear()
