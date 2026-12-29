"""Which market requests a member may send. The services themselves are tested elsewhere."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market, TranslationGlossaryTerm
from backend.app.models.profile import Profile
from backend.app.modules.markets import market_service, router as markets_router
from backend.app.modules.translation import glossary_service
from backend.app.schemas.market import GlossaryTermResponse

NOW = datetime.now(timezone.utc)
KR, JP = uuid4(), uuid4()
KR_TERM, JP_TERM, SHARED_TERM = uuid4(), uuid4(), uuid4()
TERM_MARKETS = {KR_TERM: KR, JP_TERM: JP, SHARED_TERM: None}


def _market(market_id, code):
    return Market(
        id=market_id, user_id=uuid4(), code=code, name=code, target_language=code, chars_per_second=8.0,
        lang_notes="", tts_speaking_rate=1.0, previous_ids=[], is_active=True, created_at=NOW, updated_at=NOW,
    )


def _term(term_id, market_id):
    return TranslationGlossaryTerm(
        id=term_id, user_id=uuid4(), market_id=market_id, source_term="a", target_term="b", note="",
        case_sensitive=False, is_active=True, created_at=NOW, updated_at=NOW,
    )


class _Db:
    """Answers the one lookup the access check itself needs: a term by its id."""

    async def execute(self, stmt):
        term_id = next(iter(stmt.compile().params.values()))
        row = _term(term_id, TERM_MARKETS[term_id]) if term_id in TERM_MARKETS else None

        class _Result:
            def scalar_one_or_none(self):
                return row

        return _Result()


@pytest.fixture
def send(monkeypatch):
    """Send a request as an account; `send.reached` tells whether the service was called."""
    reached = []

    def _answer(value):
        async def service(*_args, **_kwargs):
            reached.append(value)
            return value

        return service

    kr = market_service.serialize_market(_market(KR, "KR"))
    jp = market_service.serialize_market(_market(JP, "JP"))
    for name in (
        "create_market", "update_market", "upload_market_voice_sample",
        "apply_market_voice_catalog_preset", "delete_market_voice_sample",
    ):
        monkeypatch.setattr(market_service, name, _answer(kr))
    monkeypatch.setattr(market_service, "list_markets", _answer([kr, jp]))
    term = GlossaryTermResponse.model_validate(_term(KR_TERM, KR))
    monkeypatch.setattr(glossary_service, "create_term", _answer(term))
    monkeypatch.setattr(glossary_service, "update_term", _answer(term))
    monkeypatch.setattr(glossary_service, "delete_term", _answer({"deleted": True, "id": str(KR_TERM)}))

    app = FastAPI()
    app.include_router(markets_router.router, prefix="/markets")
    app.dependency_overrides[get_db] = lambda: _Db()
    client = TestClient(app)

    def _send(method, path, *, role="member", granted=(KR,), **kwargs):
        reached.clear()
        profile = Profile(
            id=uuid4(), email="a@nozvi.test", role=role, is_active=True, allowed_market_ids=[str(m) for m in granted]
        )
        app.dependency_overrides[get_current_profile] = lambda: profile
        return client.request(method, f"/markets{path}", **kwargs)

    _send.reached = reached
    return _send


WAV = {"file": ("a.wav", b"RIFF", "audio/wav")}
TERM = {"sourceTerm": "a", "targetTerm": "b"}


def _writes(market, term):
    return [
        ("PATCH", f"/{market}", {"json": {"name": "x"}}),
        ("POST", f"/{market}/voice-sample/male", {"files": WAV}),
        ("POST", f"/{market}/voice-sample/male/preset", {"json": {"lang": "ko", "voiceId": "v"}}),
        ("DELETE", f"/{market}/voice-sample/male", {}),
        ("POST", "/glossary", {"json": {**TERM, "marketId": str(market)}}),
        ("PATCH", f"/glossary/{term}", {"json": {"targetTerm": "c"}}),
        ("DELETE", f"/glossary/{term}", {}),
    ]


@pytest.mark.parametrize("index", range(7))
def test_a_market_is_edited_only_with_a_grant(send, index):
    method, path, kwargs = _writes(JP, JP_TERM)[index]
    refused = send(method, path, **kwargs)
    assert (refused.status_code, send.reached) == (403, [])
    assert send(method, path, role="admin", granted=(), **kwargs).status_code == 200 + (path == "/glossary")

    method, path, kwargs = _writes(KR, KR_TERM)[index]
    assert send(method, path, **kwargs).status_code == 200 + (path == "/glossary")
    assert len(send.reached) == 1


def test_shared_terms_stay_open_to_everyone(send):
    assert send("POST", "/glossary", granted=(), json=TERM).status_code == 201
    assert send("PATCH", f"/glossary/{SHARED_TERM}", granted=(), json={"targetTerm": "c"}).status_code == 200
    assert send("DELETE", f"/glossary/{SHARED_TERM}", granted=()).status_code == 200


def test_an_unknown_term_is_not_found(send):
    assert send("DELETE", f"/glossary/{uuid4()}").status_code == 404


def test_only_admins_add_markets(send):
    body = {"code": "DE", "name": "Đức", "targetLanguage": "Tiếng Đức", "charsPerSecond": 12}
    assert (send("POST", "", json=body).status_code, send.reached) == (403, [])
    assert send("POST", "", role="admin", json=body).status_code == 201


@pytest.mark.parametrize("is_active", [True, False])
def test_only_admins_switch_a_market_on_or_off(send, is_active):
    """It changes the market for the whole team, unlike the rest of its settings."""
    body = {"name": "x", "isActive": is_active}
    refused = send("PATCH", f"/{KR}", json=body)
    assert (refused.status_code, send.reached) == (403, [])
    assert refused.json()["detail"] == "Chỉ quản trị viên được bật hoặc tắt thị trường."
    assert send("PATCH", f"/{KR}", role="admin", granted=(), json=body).status_code == 200


def test_the_list_names_every_market_and_says_which_are_granted(send):
    def listed(**who):
        return {m["code"]: m["canUse"] for m in send("GET", "", **who).json()}

    assert listed() == {"KR": True, "JP": False}
    assert listed(role="admin", granted=()) == {"KR": True, "JP": True}
