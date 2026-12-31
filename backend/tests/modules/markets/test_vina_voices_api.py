"""Choosing the voice provider of this machine, and the built-in vina-tts voices."""

from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.modules.markets import market_service, router as markets_router
from backend.app.modules.tts import tts_vina
from backend.app.modules.tts.tts_common import TtsEngineError
from backend.app.shared import machine_settings

KR, PH = uuid4(), uuid4()


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(machine_settings.settings, "MEDIA_DATA_DIR", str(tmp_path))
    config = SimpleNamespace(tts_provider="omnivoice")
    markets = {
        i: Market(id=i, user_id=uuid4(), code=c, name=c, target_language="", chars_per_second=8.0, lang_notes="",
                  tts_speaking_rate=1.0, previous_ids=[], is_active=True)
        for i, c in ((KR, "KR"), (PH, "PH"))
    }

    async def get_config(_db):
        return config

    async def find(market_id, _db):
        return markets[market_id]

    async def list_all(_db, **_kw):
        return list(markets.values())

    async def ready(_url):
        return True

    said = []

    async def speak(*, text, language, voice, **_kw):
        said.append((language, voice, text))
        return b"\x10\x00" * 2400

    monkeypatch.setattr(market_service, "_get_or_create_global_config", get_config)
    monkeypatch.setattr(market_service, "_find_market", find)
    monkeypatch.setattr(market_service, "list_markets", list_all)
    monkeypatch.setattr(market_service, "serialize_market", lambda m: _response(m))
    monkeypatch.setattr(tts_vina, "is_ready", ready)
    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", speak)
    real_serialize = market_service.with_machine_settings

    def _response(market):
        from datetime import datetime, timezone

        from backend.app.schemas.market import MarketResponse

        view = real_serialize(market)
        view.created_at = view.updated_at = datetime.now(timezone.utc)
        return MarketResponse.model_validate(view)

    app = FastAPI()
    app.include_router(markets_router.router, prefix="/markets")
    app.dependency_overrides[get_db] = lambda: None
    client = TestClient(app)

    def send(method, path, *, role="member", **kwargs):
        profile = Profile(id=uuid4(), email="a@nozvi.test", role=role, is_active=True, allowed_market_ids=[str(KR)])
        app.dependency_overrides[get_current_profile] = lambda: profile
        return client.request(method, f"/markets{path}", **kwargs)

    send.config, send.said, send.data = config, said, tmp_path
    return send


def test_choice_is_read_and_saved(api):
    before = api("GET", "/tts-provider").json()
    assert before == {
        "provider": "omnivoice", "isSaved": False, "vinaLanguages": {str(KR): "ko"},
        "options": [{"id": "omnivoice", "ready": True}, {"id": "vina_tts", "ready": True}],
    }
    saved = api("PUT", "/tts-provider", json={"provider": "vina_tts"})
    assert (saved.status_code, saved.json()["provider"], saved.json()["isSaved"]) == (200, "vina_tts", True)
    assert api("GET", "/tts-provider").json()["provider"] == "vina_tts"


def test_member_cannot_choose_gemini(api):
    refused = api("PUT", "/tts-provider", json={"provider": "gemini_tts"})
    assert refused.status_code == 403
    assert machine_settings.load_tts_provider() is None
    assert api("PUT", "/tts-provider", role="admin", json={"provider": "gemini_tts"}).status_code == 200


def test_member_can_choose_gemini_when_the_team_uses_it(api):
    api.config.tts_provider = "gemini_tts"
    assert api("PUT", "/tts-provider", json={"provider": "gemini_tts"}).status_code == 200


def test_member_stops_using_gemini_when_the_team_stops(api):
    api.config.tts_provider = "gemini_tts"
    api("PUT", "/tts-provider", json={"provider": "omnivoice"})
    assert api("PUT", "/tts-provider", json={"provider": "gemini_tts"}).json()["provider"] == "gemini_tts"
    api.config.tts_provider = "omnivoice"
    assert api("GET", "/tts-provider").json()["provider"] == "omnivoice"


def test_a_choice_made_by_an_admin_is_shown_to_members(api):
    machine_settings.save_tts_provider("gemini_tts")
    shown = api("GET", "/tts-provider").json()
    assert shown["provider"] == "gemini_tts"
    assert "gemini_tts" in [o["id"] for o in shown["options"]]


def test_lists_five_women_and_five_men(api):
    voices = api("GET", "/vina-voices").json()
    assert [(v["voiceId"], v["label"]) for v in voices if v["gender"] == "female"] == [
        (f"F{n}", f"Nữ {n}") for n in range(1, 6)
    ]
    assert [(v["voiceId"], v["label"]) for v in voices if v["gender"] == "male"] == [
        (f"M{n}", f"Nam {n}") for n in range(1, 6)
    ]


def test_preview_is_made_once(api):
    for _ in range(2):
        heard = api("GET", "/vina-voices/F2/preview?lang=ko")
        assert (heard.status_code, heard.content[:4], heard.headers["content-type"]) == (200, b"RIFF", "audio/wav")
    assert api.said == [("ko", "F2", tts_vina.PREVIEW_TEXTS["ko"])]
    assert set(tts_vina.PREVIEW_TEXTS) == tts_vina.LANGUAGES


@pytest.mark.parametrize("path", ["/vina-voices/F9/preview?lang=ko", "/vina-voices/F1/preview?lang=th"])
def test_unknown_voice_or_language_is_404(api, path):
    assert api("GET", path).status_code == 404


def test_preview_with_the_server_stopped_says_so(api, monkeypatch):
    async def stopped(**_kw):
        raise TtsEngineError("Không kết nối được")

    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", stopped)
    answer = api("GET", "/vina-voices/F1/preview?lang=ko")
    assert (answer.status_code, answer.json()["detail"]) == (503, "Không kết nối được")
    assert not list(api.data.rglob("*.wav"))


def test_silent_preview_is_not_kept(api, monkeypatch):
    async def silent(**_kw):
        return b""

    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", silent)
    assert api("GET", "/vina-voices/F1/preview?lang=ko").status_code == 503
    assert not list(api.data.rglob("*.wav"))


def test_member_changes_the_voice_of_a_granted_market_only(api):
    changed = api("PATCH", f"/{KR}", json={"vinaVoiceFemale": "F3"})
    assert (changed.status_code, changed.json()["vinaVoiceFemale"]) == (200, "F3")
    assert api("PATCH", f"/{PH}", json={"vinaVoiceFemale": "F3"}).status_code == 403
    assert machine_settings.load_market_settings("PH") == {}


def test_voice_of_the_wrong_gender_is_refused(api):
    assert api("PATCH", f"/{KR}", json={"vinaVoiceMale": "F3"}).status_code == 422
    assert machine_settings.load_market_settings("KR") == {}
