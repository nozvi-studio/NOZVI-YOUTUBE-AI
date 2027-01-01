from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.market import ApiUsageLog, Market, MarketGlobalConfig
from backend.app.models.profile import Profile
from backend.app.models.transvoice import TransvoiceEventLog
from backend.app.modules.translation.translation_prompt import (
    DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
    build_budget_table,
    estimate_claude_cost_usd,
    render_market_translation_prompt,
)
from backend.app.modules.tts import tts_engines
from backend.app.shared import machine_settings


def _make_profile(
    email: str = "member@nozvi.test", role: str = "member", markets: tuple[str, ...] = ()
) -> Profile:
    return Profile(
        id=uuid.uuid4(),
        email=email,
        full_name="Test User",
        role=role,
        is_active=True,
        allowed_market_ids=list(markets),
    )


class _FakeResult:
    def __init__(self, rows: list):
        self._rows = rows

    def scalars(self):
        return self

    def all(self) -> list:
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _InMemoryMarketSession:
    """Minimal async session double supporting Market, MarketGlobalConfig, and ApiUsageLog queries."""

    def __init__(self):
        self.markets: list[Market] = []
        self.configs: list[MarketGlobalConfig] = []
        self.usage_logs: list[ApiUsageLog] = []
        self.events: list[TransvoiceEventLog] = []

    def add(self, obj) -> None:
        now = datetime.now(timezone.utc)
        if isinstance(obj, TransvoiceEventLog):
            self.events.append(obj)
            return
        if isinstance(obj, MarketGlobalConfig):
            if obj.updated_at is None:
                obj.updated_at = now
            self.configs = [c for c in self.configs if c.id != obj.id]
            self.configs.append(obj)
            return

        if isinstance(obj, ApiUsageLog):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = now
            self.usage_logs.append(obj)
            return

        if obj.id is None:
            obj.id = uuid.uuid4()
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        # A real flush fills Python-side scalar column defaults (e.g. tts_ref_* = "").
        for column in Market.__table__.columns:
            default = column.default
            if default is not None and default.is_scalar and getattr(obj, column.key) is None:
                setattr(obj, column.key, default.arg)
        self.markets.append(obj)

    async def get(self, model, key, **kwargs):
        if model is MarketGlobalConfig:
            return next((c for c in self.configs if c.id == key), None)
        if model is Market:
            return next((m for m in self.markets if m.id == key), None)
        return None

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, obj) -> None:
        if hasattr(obj, "updated_at"):
            obj.updated_at = datetime.now(timezone.utc)

    async def delete(self, obj) -> None:
        if isinstance(obj, Market):
            self.markets = [m for m in self.markets if m.id != obj.id]

    async def execute(self, stmt):
        compiled = stmt.compile()
        params = compiled.params
        sql_text = str(compiled)

        if "market_global_config" in sql_text:
            return _FakeResult(list(self.configs))

        if "api_usage_logs" in sql_text:
            rows = list(self.usage_logs)
            for key, val in params.items():
                if "user_id" in key:
                    rows = [r for r in rows if r.user_id == val]
                elif "created_at" in key and isinstance(val, datetime):
                    rows = [r for r in rows if r.created_at >= val]
            rows.sort(key=lambda r: r.created_at, reverse=True)
            return _FakeResult(rows)

        rows = list(self.markets)

        for key, val in params.items():
            if "user_id" in key:
                rows = [m for m in rows if m.user_id == val]

        if "markets.id = :" in sql_text:
            for key, val in params.items():
                if key.startswith("id_"):
                    rows = [m for m in rows if m.id == val]
        if "markets.id != :" in sql_text:
            for key, val in params.items():
                if key.startswith("id_"):
                    rows = [m for m in rows if m.id != val]

        if "markets.code = :" in sql_text:
            for key, val in params.items():
                if key.startswith("code_"):
                    rows = [m for m in rows if m.code == val]

        if "markets.is_active = :" in sql_text or "markets.is_active IS" in sql_text:
            for key, val in params.items():
                if "is_active" in key and isinstance(val, bool):
                    rows = [m for m in rows if m.is_active is val]

        if "ILIKE" in sql_text.upper():
            pattern = None
            for val in params.values():
                if isinstance(val, str) and val.startswith("%") and val.endswith("%"):
                    pattern = val.strip("%").lower()
                    break
            if pattern:
                rows = [
                    m
                    for m in rows
                    if pattern in m.code.lower()
                    or pattern in m.name.lower()
                    or pattern in m.target_language.lower()
                ]

        return _FakeResult(rows)


def test_translation_prompt_renderer_and_budget_table():
    table = build_budget_table(15.0)
    assert "1 giây: tối đa 15 ký tự" in table
    assert "5 giây: tối đa 75 ký tự" in table

    template_with_braces = (
        'Dịch sang {lang}, tối đa {K} × T. JSON mẫu: {"speaker": "A"}\n'
        "{budget_table}\n{lang_notes}"
    )
    rendered = render_market_translation_prompt(
        template_with_braces,
        target_language="Tiếng Việt",
        chars_per_second=14.5,
        lang_notes="Giữ xưng hô cổ trang.",
    )
    assert "Dịch sang Tiếng Việt, tối đa 14.5 × T." in rendered
    assert '{"speaker": "A"}' in rendered
    assert "1 giây: tối đa 14 ký tự" in rendered or "1 giây: tối đa 15 ký tự" in rendered
    assert "Giữ xưng hô cổ trang." in rendered

    cost = estimate_claude_cost_usd(
        100_000,
        20_000,
        input_cost_per_mtok=3.0,
        output_cost_per_mtok=15.0,
    )
    assert cost == 0.6


def test_markets_global_config_and_daily_usage():
    profile = _make_profile("owner@nozvi.test")
    other_profile = _make_profile("other@nozvi.test")
    fake_db = _InMemoryMarketSession()
    current_user = {"profile": profile}

    now = datetime.now(timezone.utc)
    fake_db.add(
        ApiUsageLog(
            id=uuid.uuid4(),
            user_id=profile.id,
            service_type="translation",
            provider="anthropic",
            model_name=settings.CLAUDE_TRANSLATION_MODEL,
            input_tokens=50_000,
            output_tokens=10_000,
            characters_count=0,
            cost_usd=0.3,
            created_at=now,
        )
    )
    fake_db.add(
        ApiUsageLog(
            id=uuid.uuid4(),
            user_id=profile.id,
            service_type="translation",
            provider="anthropic",
            model_name=settings.CLAUDE_TRANSLATION_MODEL,
            input_tokens=20_000,
            output_tokens=5_000,
            characters_count=0,
            cost_usd=0.135,
            created_at=now - timedelta(days=1),
        )
    )
    fake_db.add(
        ApiUsageLog(
            id=uuid.uuid4(),
            user_id=other_profile.id,
            service_type="translation",
            provider="anthropic",
            model_name="claude-haiku-3-5",
            input_tokens=10_000,
            output_tokens=2_000,
            characters_count=0,
            cost_usd=0.99,
            created_at=now,
        )
    )

    async def _override_db():
        yield fake_db

    async def _override_profile():
        return current_user["profile"]

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_profile] = _override_profile
    try:
        client = TestClient(app)

        # 1. Read default shared config
        cfg_res = client.get("/api/v1/markets/config")
        assert cfg_res.status_code == 200, cfg_res.text
        cfg = cfg_res.json()
        assert cfg["ttsProvider"] == "omnivoice"
        assert cfg["translationModel"] == settings.CLAUDE_TRANSLATION_MODEL
        assert "{budget_table}" in cfg["translationPromptTemplate"]
        assert cfg["defaultTranslationPromptTemplate"] == DEFAULT_TRANSLATION_PROMPT_TEMPLATE

        # 2. Update shared TTS provider & prompt (admins only)
        member = current_user["profile"]
        current_user["profile"] = _make_profile("admin@nozvi.test", role="admin")
        patch_cfg = client.patch(
            "/api/v1/markets/config",
            json={
                "ttsProvider": "elevenlabs",
                "translationPromptTemplate": "Prompt chung {lang} {K} {budget_table} {lang_notes}",
            },
        )
        assert patch_cfg.status_code == 200, patch_cfg.text
        updated_cfg = patch_cfg.json()
        assert updated_cfg["ttsProvider"] == "elevenlabs"
        assert updated_cfg["translationPromptTemplate"].startswith("Prompt chung")
        current_user["profile"] = member

        # 3. Daily API usage summary (isolated to owner)
        usage_res = client.get("/api/v1/markets/usage/daily?days=7")
        assert usage_res.status_code == 200, usage_res.text
        usage = usage_res.json()
        assert usage["translationModel"] == settings.CLAUDE_TRANSLATION_MODEL
        assert usage["todayCostUsd"] == 0.3
        assert usage["periodTotalCostUsd"] == 0.435
        assert len(usage["days"]) == 7
        assert usage["days"][0]["totalCostUsd"] == 0.3
        assert usage["days"][0]["byModel"][0]["modelName"] == settings.CLAUDE_TRANSLATION_MODEL
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_profile, None)


def test_markets_crud_lifecycle_and_duplicate_code():
    profile = _make_profile("owner@nozvi.test", role="admin")
    other_profile = _make_profile("other@nozvi.test")
    fake_db = _InMemoryMarketSession()
    current_user = {"profile": profile}

    async def _override_db():
        yield fake_db

    async def _override_profile():
        return current_user["profile"]

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_profile] = _override_profile
    try:
        client = TestClient(app)

        # 1. Create market with male/female voices, K, and langNotes
        create_res = client.post(
            "/api/v1/markets",
            json={
                "code": "vi",
                "name": "Việt Nam",
                "targetLanguage": "Tiếng Việt",
                "charsPerSecond": 14.5,
                "langNotes": "Xưng hô tự nhiên, giữ tên riêng.",
                "ttsVoiceMale": "Puck",
                "ttsVoiceFemale": "Kore",
                "ttsSpeakingRate": 1.05,
                "isActive": True,
            },
        )
        assert create_res.status_code == 201, create_res.text
        created = create_res.json()
        assert created["code"] == "VI"
        assert created["name"] == "Việt Nam"
        assert created["charsPerSecond"] == 14.5
        assert created["langNotes"] == "Xưng hô tự nhiên, giữ tên riêng."
        assert created["ttsVoiceMale"] == "Puck"
        assert created["ttsVoiceFemale"] == "Kore"
        assert created["ttsSpeakingRate"] == 1.05
        market_id = created["id"]

        # 2. Duplicate code returns 409
        dup_res = client.post(
            "/api/v1/markets",
            json={
                "code": "VI",
                "name": "Trùng mã",
                "targetLanguage": "Tiếng Việt",
            },
        )
        assert dup_res.status_code == 409

        # 3. List & search
        list_res = client.get("/api/v1/markets?isActive=true&search=Việt")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1
        assert list_res.json()[0]["id"] == market_id

        # 4. Another member shares the same market
        current_user["profile"] = other_profile
        assert [m["id"] for m in client.get("/api/v1/markets").json()] == [market_id]

        # 5. Owner updates market
        current_user["profile"] = profile
        patch_res = client.patch(
            f"/api/v1/markets/{market_id}",
            json={
                "name": "Việt Nam (Miền Nam)",
                "charsPerSecond": 16.0,
                "ttsVoiceMale": "voice-male-2",
                "isActive": False,
            },
        )
        assert patch_res.status_code == 200
        updated = patch_res.json()
        assert updated["name"] == "Việt Nam (Miền Nam)"
        assert updated["charsPerSecond"] == 16.0
        assert updated["ttsVoiceMale"] == "voice-male-2"
        assert updated["isActive"] is False

        # 6. An admin deletes the market
        current_user["profile"] = _make_profile("admin@nozvi.test", role="admin")
        del_res = client.delete(f"/api/v1/markets/{market_id}")
        assert del_res.status_code == 200
        assert del_res.json() == {"deleted": True, "marketId": market_id}
        assert client.get("/api/v1/markets").json() == []
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_profile, None)


@pytest.fixture
def market_api():
    """Client factory over one shared in-memory DB: `as_(profile)` switches the caller."""
    fake_db = _InMemoryMarketSession()
    caller: dict[str, Profile] = {}

    async def _override_db():
        yield fake_db

    async def _override_profile():
        return caller["profile"]

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_profile] = _override_profile
    client = TestClient(app)

    def as_(profile: Profile) -> TestClient:
        caller["profile"] = profile
        return client

    as_.db = fake_db
    try:
        yield as_
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_profile, None)


def _korean(**overrides) -> dict:
    return {"code": "KR", "name": "Hàn Quốc", "targetLanguage": "Tiếng Hàn", **overrides}


def test_members_share_markets(market_api):
    owner = _make_profile("a@nozvi.test", role="admin")
    market_id = market_api(owner).post("/api/v1/markets", json=_korean()).json()["id"]
    other = _make_profile("b@nozvi.test", markets=(market_id,))

    assert [m["code"] for m in market_api(other).get("/api/v1/markets").json()] == ["KR"]
    res = market_api(owner).patch(f"/api/v1/markets/{market_id}", json={"name": "Hàn Quốc 2"})
    assert res.status_code == 200
    assert market_api(other).get("/api/v1/markets").json()[0]["name"] == "Hàn Quốc 2"
    tuned = market_api(other).patch(f"/api/v1/markets/{market_id}", json={"ttsSpeakingRate": 1.2})
    assert (tuned.status_code, tuned.json()["ttsSpeakingRate"]) == (200, 1.2)


def test_only_admin_deletes_market(market_api):
    admin = _make_profile("admin@nozvi.test", role="admin")
    market_id = market_api(admin).post("/api/v1/markets", json=_korean()).json()["id"]

    member = _make_profile("a@nozvi.test", markets=(market_id,))
    assert market_api(member).delete(f"/api/v1/markets/{market_id}").status_code == 403
    assert market_api(admin).delete(f"/api/v1/markets/{market_id}").status_code == 200


@pytest.mark.parametrize("creator", ["a", "b"])
def test_a_code_can_only_be_created_once(market_api, creator):
    owner = _make_profile("a@nozvi.test", role="admin")
    caller = owner if creator == "a" else _make_profile("b@nozvi.test", role="admin")
    url = f"/api/v1/markets/{market_api(owner).post('/api/v1/markets', json=_korean()).json()['id']}"

    used = market_api(caller).post("/api/v1/markets", json=_korean(isActive=False))
    assert (used.status_code, "đang được dùng" in used.json()["detail"]) == (409, True)

    market_api(owner).patch(url, json={"isActive": False})
    paused = market_api(caller).post("/api/v1/markets", json=_korean())
    assert (paused.status_code, "Kích hoạt" in paused.json()["detail"]) == (409, True)
    assert market_api(caller).patch(url, json={"isActive": True}).status_code == 200


def test_a_market_cannot_take_the_code_of_a_paused_one(market_api):
    client = market_api(_make_profile(role="admin"))
    client.post("/api/v1/markets", json=_korean(isActive=False))
    other = client.post("/api/v1/markets", json=_korean(code="PH")).json()["id"]
    assert client.patch(f"/api/v1/markets/{other}", json={"code": "KR"}).status_code == 409


def test_voices_entered_at_creation_stay_on_this_machine(market_api, monkeypatch, tmp_path):
    client = market_api(_make_profile(role="admin"))
    created = client.post("/api/v1/markets", json=_korean(ttsVoiceMale=" Puck ")).json()
    assert created["ttsVoiceMale"] == "Puck"
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / "other-machine"))
    assert client.get("/api/v1/markets").json()[0]["ttsVoiceMale"] == ""


def test_library_voice_is_stored_as_a_library_path_on_this_machine(market_api):
    owner = _make_profile("a@nozvi.test", role="admin")
    market_id = market_api(owner).post("/api/v1/markets", json=_korean()).json()["id"]
    res = market_api(owner).post(
        f"/api/v1/markets/{market_id}/voice-sample/male/preset",
        json={"lang": "ko", "voiceId": "vxM1_d4"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["ttsRefAudioMale"] == "catalog/omnivoice/ko/vxM1_d4.wav"
    assert res.json()["ttsRefTextMale"]


_READING = {"ttsSpeakingRate": 1.3, "charsPerSecond": 11.0, "ttsVoiceMale": "Puck"}


def _reading(body: dict) -> dict:
    return {name: body[name] for name in _READING}


def test_reading_settings_do_not_change_the_shared_market(market_api, monkeypatch, tmp_path):
    client = market_api(_make_profile(role="admin"))
    created = client.post("/api/v1/markets", json=_korean()).json()
    row = market_api.db.markets[0]
    before = (row.updated_at, row.tts_speaking_rate, row.chars_per_second)

    # The form always sends every field, shared ones included.
    res = client.patch(
        f"/api/v1/markets/{created['id']}",
        json={**_korean(), **_READING, "ttsClimaxConfig": {"gainDb": 4.0}},
    )
    assert res.status_code == 200, res.text
    assert _reading(res.json()) == _READING
    after = (row.updated_at, row.tts_speaking_rate, row.chars_per_second)
    assert after == before

    listed = client.get("/api/v1/markets").json()[0]
    assert _reading(listed) == _READING
    assert listed["ttsClimaxConfig"]["gainDb"] == 4.0
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / "other-machine"))
    assert _reading(client.get("/api/v1/markets").json()[0]) == _reading(created)


def test_shared_fields_still_reach_every_machine(market_api, monkeypatch, tmp_path):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    client.patch(f"/api/v1/markets/{market_id}", json={"name": "Seoul", "langNotes": "Kính ngữ"})
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / "other-machine"))
    listed = client.get("/api/v1/markets").json()[0]
    assert (listed["name"], listed["langNotes"]) == ("Seoul", "Kính ngữ")


def _events(market_api) -> list[tuple[str, str]]:
    return [(e.event_type, e.message) for e in market_api.db.events]


def test_every_change_the_team_shares_is_logged_with_its_author(market_api):
    admin = _make_profile(role="admin")
    client = market_api(admin)
    url = f"/api/v1/markets/{client.post('/api/v1/markets', json=_korean()).json()['id']}"
    client.patch(url, json={"isActive": False})
    client.patch(url, json={"isActive": True})
    client.patch(url, json={"name": "Seoul", "langNotes": "Kính ngữ"})
    client.delete(url)
    assert _events(market_api) == [
        ("market_created", "Thêm thị trường [KR] Hàn Quốc."),
        ("market_disabled", "Tạm tắt thị trường [KR] Hàn Quốc."),
        ("market_enabled", "Kích hoạt thị trường [KR] Hàn Quốc."),
        ("market_updated", "Sửa thị trường [KR] Seoul: tên (Hàn Quốc thành Seoul), ghi chú dịch."),
        ("market_deleted", "Xóa thị trường [KR] Seoul."),
    ]
    assert {e.actor_id for e in market_api.db.events} == {admin.id}


def test_only_real_shared_changes_are_logged(market_api):
    client = market_api(_make_profile(role="admin"))
    url = f"/api/v1/markets/{client.post('/api/v1/markets', json=_korean()).json()['id']}"
    market_api.db.events.clear()
    client.patch(url, json={"isActive": True, "name": "Hàn Quốc"})
    client.patch(url, json={"ttsSpeakingRate": 1.3})
    assert _events(market_api) == []


def test_a_log_that_cannot_be_written_does_not_stop_the_change(market_api, monkeypatch):
    client = market_api(_make_profile(role="admin"))
    url = f"/api/v1/markets/{client.post('/api/v1/markets', json=_korean()).json()['id']}"

    async def broken():
        raise RuntimeError("no connection")

    monkeypatch.setattr(market_api.db, "flush", broken)
    answer = client.patch(url, json={"isActive": False})
    assert (answer.status_code, answer.json()["isActive"]) == (200, False)


def test_cleared_voice_stays_cleared(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    machine_settings.save_market_settings("KR", {"tts_ref_audio_male": "catalog/omnivoice/ko/vxM1_d4.wav"})
    url = f"/api/v1/markets/{market_id}/voice-sample/male"
    assert client.get(url).status_code == 200
    assert client.delete(url).json()["ttsRefAudioMale"] == ""
    assert client.get(url).status_code == 404
    assert client.get("/api/v1/markets").json()[0]["ttsRefAudioMale"] == ""


def test_settings_follow_a_renamed_code(market_api):
    client = market_api(_make_profile(role="admin"))
    url = f"/api/v1/markets/{client.post('/api/v1/markets', json=_korean()).json()['id']}"
    client.patch(url, json={"ttsSpeakingRate": 1.3})
    assert client.patch(url, json={"code": "KO"}).json()["ttsSpeakingRate"] == 1.3


def _uploaded(market_id: str) -> str:
    """A voice file uploaded while editing this market, as the upload endpoint stores it."""
    path = tts_engines.voice_sample_path(market_id, "male")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")
    return path.relative_to(Path(settings.MEDIA_DATA_DIR).resolve()).as_posix()


def test_deleting_a_market_keeps_a_voice_file_another_one_uses(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    path = _uploaded(market_id)
    for code in ("KR", "PH"):
        machine_settings.save_market_settings(code, {"tts_ref_audio_male": path})
    client.delete(f"/api/v1/markets/{market_id}")
    assert (Path(settings.MEDIA_DATA_DIR) / path).exists()


def test_deleting_a_market_removes_its_voice_file(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    path = _uploaded(market_id)
    machine_settings.save_market_settings("KR", {"tts_ref_audio_male": path})
    client.delete(f"/api/v1/markets/{market_id}")
    assert not (Path(settings.MEDIA_DATA_DIR) / path).exists()
    assert machine_settings.load_market_settings("KR") == {}


def test_recreated_code_starts_from_the_numbers_just_entered(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    client.patch(f"/api/v1/markets/{market_id}", json={"ttsSpeakingRate": 1.3})
    client.delete(f"/api/v1/markets/{market_id}")
    recreated = client.post("/api/v1/markets", json=_korean(ttsSpeakingRate=0.9)).json()
    assert recreated["ttsSpeakingRate"] == 0.9


_KEY_SETTINGS = ("OMNIVOICE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY")
_KEY_FLAGS = ("hasOmnivoiceApiKey", "hasGeminiApiKey", "hasOpenaiApiKey")


def test_keys_come_from_this_machine(market_api, monkeypatch):
    client = market_api(_make_profile())
    for name in _KEY_SETTINGS:
        monkeypatch.setattr(settings, name, "")
    body = client.get("/api/v1/markets/config").json()
    assert [body[flag] for flag in _KEY_FLAGS] == [False, False, False]

    for name in _KEY_SETTINGS:
        monkeypatch.setattr(settings, name, "machine-key")
    body = client.get("/api/v1/markets/config").json()
    assert [body[flag] for flag in _KEY_FLAGS] == [True, True, True]


def test_saving_shared_config_never_stores_keys(market_api):
    client = market_api(_make_profile(role="admin"))
    res = client.patch(
        "/api/v1/markets/config",
        json={"omnivoiceApiKey": "x", "geminiApiKey": "y", "openaiApiKey": "z", "ttsProvider": "omnivoice"},
    )
    assert res.status_code == 200
    assert not [column.key for column in MarketGlobalConfig.__table__.columns if "key" in column.key]


def test_connection_checks_use_this_machines_keys(market_api, monkeypatch):
    seen = []

    async def _omnivoice(_url, api_key):
        seen.append(api_key)
        return {"ok": True}

    async def _gemini(api_key, _model):
        seen.append(api_key)
        return {"ok": True}

    monkeypatch.setattr(settings, "OMNIVOICE_API_KEY", "machine-omnivoice")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "machine-gemini")
    monkeypatch.setattr(tts_engines, "check_omnivoice_health", _omnivoice)
    monkeypatch.setattr(tts_engines, "check_gemini_tts_health", _gemini)
    client = market_api(_make_profile())

    typed = {"omnivoiceApiKey": "typed", "geminiApiKey": "typed"}
    client.post("/api/v1/markets/config/omnivoice-health", json=typed)
    client.post("/api/v1/markets/config/tts-health", json={**typed, "ttsProvider": "omnivoice"})
    client.post("/api/v1/markets/config/tts-health", json={**typed, "ttsProvider": "gemini_tts"})
    assert seen == ["machine-omnivoice", "machine-omnivoice", "machine-gemini"]
