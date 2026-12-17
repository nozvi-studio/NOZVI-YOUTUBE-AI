from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings, parse_cors_origins
from backend.app.main import app, create_app, resolve_spa_file_path


def test_health_endpoint_remains_public_200():
    client = TestClient(app)
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_security_headers_present_on_api_responses():
    client = TestClient(app)
    res = client.get("/api/v1/health")
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert (
        res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    )


def test_docs_and_openapi_disabled_in_production_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")
    prod_settings = Settings()
    prod_app = create_app(app_settings=prod_settings)
    client = TestClient(prod_app)

    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/api/v1/openapi.json").status_code == 404


def test_dynamic_cors_origins_loaded_from_env(monkeypatch: pytest.MonkeyPatch):
    origins = parse_cors_origins("https://studio.nozvi.vn, https://app.nozvi.vn ")
    assert origins == ["https://studio.nozvi.vn", "https://app.nozvi.vn"]

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://studio.nozvi.vn")
    prod_settings = Settings()
    prod_app = create_app(app_settings=prod_settings)
    client = TestClient(prod_app)

    allowed = client.get(
        "/api/v1/health",
        headers={"Origin": "https://studio.nozvi.vn"},
    )
    assert allowed.headers.get("access-control-allow-origin") == "https://studio.nozvi.vn"

    blocked = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_unknown_api_route_returns_json_404_not_spa_html(tmp_path: Path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")

    spa_app = create_app(static_dir=dist_dir)
    client = TestClient(spa_app)

    res_v1 = client.get("/api/v1/non-existent")
    assert res_v1.status_code == 404
    assert res_v1.headers["content-type"].startswith("application/json")

    res_legacy = client.get("/api/unknown")
    assert res_legacy.status_code == 404
    assert res_legacy.headers["content-type"].startswith("application/json")

    res_ui = client.get("/dashboard/transvoice")
    assert res_ui.status_code == 200
    assert "text/html" in res_ui.headers["content-type"]


def test_spa_fallback_serves_index_and_blocks_path_traversal(tmp_path: Path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    index_file = dist_dir / "index.html"
    index_file.write_text("<html><body>NOZVI SPA</body></html>", encoding="utf-8")

    resolved_index = resolve_spa_file_path(dist_dir, "/dashboard/transvoice")
    assert resolved_index.resolve() == index_file.resolve()

    with pytest.raises(ValueError):
        resolve_spa_file_path(dist_dir, "../../etc/passwd")

    spa_app = create_app(static_dir=dist_dir)
    client = TestClient(spa_app)
    res = client.get("/..%2F..%2Fetc%2Fpasswd")
    assert res.status_code in (400, 404)
    assert "root:" not in res.text
