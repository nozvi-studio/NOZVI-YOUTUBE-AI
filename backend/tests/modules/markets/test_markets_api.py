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
from backend.app.modules.translation.translation_prompt import (
    DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
    build_budget_table,
    estimate_claude_cost_usd,
    render_market_translation_prompt,
)
from backend.app.modules.tts import tts_engines
from backend.app.shared import machine_settings, token_crypto


def _make_profile(email: str = "member@nozvi.test", role: str = "member") -> Profile:
    return Profile(
        id=uuid.uuid4(),
        email=email,
        full_name="Test User",
        role=role,
        is_active=True,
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

    def add(self, obj) -> None:
        now = datetime.now(timezone.utc)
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

        # 2. Update shared TTS provider & prompt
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
    profile = _make_profile("owner@nozvi.test")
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
    owner, other = _make_profile("a@nozvi.test"), _make_profile("b@nozvi.test")
    market_id = market_api(owner).post("/api/v1/markets", json=_korean()).json()["id"]

    assert [m["code"] for m in market_api(other).get("/api/v1/markets").json()] == ["KR"]
    res = market_api(other).patch(f"/api/v1/markets/{market_id}", json={"name": "Hàn Quốc 2"})
    assert res.status_code == 200
    assert market_api(owner).get("/api/v1/markets").json()[0]["name"] == "Hàn Quốc 2"


def test_only_admin_deletes_market(market_api):
    owner = _make_profile("a@nozvi.test")
    admin = _make_profile("admin@nozvi.test", role="admin")
    market_id = market_api(owner).post("/api/v1/markets", json=_korean()).json()["id"]

    assert market_api(owner).delete(f"/api/v1/markets/{market_id}").status_code == 403
    assert market_api(admin).delete(f"/api/v1/markets/{market_id}").status_code == 200


def test_one_active_market_per_code(market_api):
    a, b, c = (_make_profile(f"{n}@nozvi.test") for n in "abc")
    first = market_api(a).post("/api/v1/markets", json=_korean()).json()["id"]
    second = market_api(b).post("/api/v1/markets", json=_korean(isActive=False)).json()["id"]

    assert market_api(c).post("/api/v1/markets", json=_korean()).status_code == 409
    url = f"/api/v1/markets/{second}"
    assert market_api(b).patch(url, json={"isActive": True}).status_code == 409
    # Editing a paused copy without switching it on stays allowed.
    assert market_api(b).patch(url, json={"name": "Bản cũ"}).status_code == 200

    market_api(a).patch(f"/api/v1/markets/{first}", json={"isActive": False})
    assert market_api(b).patch(url, json={"isActive": True}).status_code == 200


def test_recreating_own_paused_code_asks_to_reactivate(market_api):
    owner = _make_profile("a@nozvi.test")
    market_api(owner).post("/api/v1/markets", json=_korean(isActive=False))
    res = market_api(owner).post("/api/v1/markets", json=_korean())
    assert res.status_code == 409
    assert "Kích hoạt" in res.json()["detail"]


def test_library_voice_is_stored_as_a_library_path_on_this_machine(market_api):
    owner = _make_profile("a@nozvi.test")
    market_id = market_api(owner).post("/api/v1/markets", json=_korean()).json()["id"]
    res = market_api(owner).post(
        f"/api/v1/markets/{market_id}/voice-sample/male/preset",
        json={"lang": "ko", "voiceId": "vxM1_d4"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["ttsRefAudioMale"] == "catalog/omnivoice/ko/vxM1_d4.wav"
    assert res.json()["ttsRefTextMale"]
    assert not market_api.db.markets[0].tts_ref_audio_male


_READING = {"ttsSpeakingRate": 1.3, "charsPerSecond": 11.0, "ttsVoiceMale": "Puck"}


def _reading(body: dict) -> dict:
    return {name: body[name] for name in _READING}


def test_reading_settings_do_not_change_the_shared_market(market_api, monkeypatch, tmp_path):
    client = market_api(_make_profile())
    created = client.post("/api/v1/markets", json=_korean()).json()
    row = market_api.db.markets[0]
    before = (row.updated_at, row.tts_speaking_rate, row.chars_per_second, row.tts_voice_male, row.tts_climax_config)

    # The form always sends every field, shared ones included.
    res = client.patch(
        f"/api/v1/markets/{created['id']}",
        json={**_korean(), **_READING, "ttsClimaxConfig": {"gainDb": 4.0}},
    )
    assert res.status_code == 200, res.text
    assert _reading(res.json()) == _READING
    after = (row.updated_at, row.tts_speaking_rate, row.chars_per_second, row.tts_voice_male, row.tts_climax_config)
    assert after == before

    listed = client.get("/api/v1/markets").json()[0]
    assert _reading(listed) == _READING
    assert listed["ttsClimaxConfig"]["gainDb"] == 4.0
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / "other-machine"))
    assert _reading(client.get("/api/v1/markets").json()[0]) == _reading(created)


def test_shared_fields_still_reach_every_machine(market_api, monkeypatch, tmp_path):
    client = market_api(_make_profile())
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    client.patch(f"/api/v1/markets/{market_id}", json={"name": "Seoul", "langNotes": "Kính ngữ"})
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path / "other-machine"))
    listed = client.get("/api/v1/markets").json()[0]
    assert (listed["name"], listed["langNotes"]) == ("Seoul", "Kính ngữ")


def test_cleared_voice_stays_cleared(market_api):
    client = market_api(_make_profile())
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    market_api.db.markets[0].tts_ref_audio_male = "catalog/omnivoice/ko/vxM1_d4.wav"
    url = f"/api/v1/markets/{market_id}/voice-sample/male"
    assert client.get(url).status_code == 200
    assert client.delete(url).json()["ttsRefAudioMale"] == ""
    assert client.get(url).status_code == 404
    assert client.get("/api/v1/markets").json()[0]["ttsRefAudioMale"] == ""


def test_settings_follow_a_renamed_code(market_api):
    client = market_api(_make_profile())
    url = f"/api/v1/markets/{client.post('/api/v1/markets', json=_korean()).json()['id']}"
    client.patch(url, json={"ttsSpeakingRate": 1.3})
    assert client.patch(url, json={"code": "KO"}).json()["ttsSpeakingRate"] == 1.3


def _uploaded(market_id: str) -> str:
    """A voice file uploaded while editing this market, as the upload endpoint stores it."""
    path = tts_engines.voice_sample_path(market_id, "male")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")
    return path.relative_to(Path(settings.MEDIA_DATA_DIR).resolve()).as_posix()


def _two_copies(market_api):
    """The market in use and a teammate's paused copy of the same code."""
    client = market_api(_make_profile("b@nozvi.test"))
    paused = client.post("/api/v1/markets", json=_korean(isActive=False)).json()["id"]
    client = market_api(_make_profile("a@nozvi.test", role="admin"))
    used = client.post("/api/v1/markets", json=_korean()).json()["id"]
    rows = {str(m.id): m for m in market_api.db.markets}
    return client, rows[used], rows[paused]


def _listed(client, row) -> dict:
    return next(m for m in client.get("/api/v1/markets").json() if m["id"] == str(row.id))


def test_deleting_a_copy_keeps_the_voice_file_still_in_use(market_api):
    client, used, paused = _two_copies(market_api)
    machine_settings.save_market_settings("KR", {"tts_ref_audio_male": _uploaded(str(paused.id))})
    assert client.delete(f"/api/v1/markets/{paused.id}").status_code == 200
    assert client.get(f"/api/v1/markets/{used.id}/voice-sample/male").status_code == 200


def test_deleting_the_last_market_of_a_code_removes_its_voice_file(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    path = _uploaded(market_id)
    machine_settings.save_market_settings("KR", {"tts_ref_audio_male": path})
    client.delete(f"/api/v1/markets/{market_id}")
    assert not (Path(settings.MEDIA_DATA_DIR) / path).exists()
    assert machine_settings.load_market_settings("KR") == {}


def test_library_voice_applies_to_every_copy_even_if_one_already_has_it(market_api):
    client, used, paused = _two_copies(market_api)
    preset = {"lang": "ko", "voiceId": "vxM1_d4"}
    chosen = client.post(f"/api/v1/markets/{used.id}/voice-sample/male/preset", json=preset).json()
    machine_settings.clear_market_settings("KR")
    used.tts_ref_audio_male, used.tts_ref_text_male = chosen["ttsRefAudioMale"], chosen["ttsRefTextMale"]
    used.chars_per_second = chosen["charsPerSecond"]
    client.post(f"/api/v1/markets/{used.id}/voice-sample/male/preset", json=preset)
    other = _listed(client, paused)
    for name in ("ttsRefAudioMale", "ttsRefTextMale", "charsPerSecond"):
        assert other[name] == chosen[name]


def test_edited_transcript_stays_with_its_own_audio(market_api):
    client, used, paused = _two_copies(market_api)
    used.tts_ref_audio_male, used.tts_ref_text_male = "a.wav", "text a"
    paused.tts_ref_audio_male, paused.tts_ref_text_male = "b.wav", "text b"
    client.patch(f"/api/v1/markets/{used.id}", json={"ttsRefTextMale": "edited a"})
    other = _listed(client, paused)
    assert (other["ttsRefAudioMale"], other["ttsRefTextMale"]) == ("a.wav", "edited a")


def test_new_market_uses_the_numbers_just_entered_despite_a_paused_copy(market_api):
    client = market_api(_make_profile("b@nozvi.test"))
    client.post("/api/v1/markets", json=_korean(isActive=False))
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.3, "chars_per_second": 8.5})
    created = market_api(_make_profile("a@nozvi.test")).post("/api/v1/markets", json=_korean(**_READING)).json()
    assert _reading(created) == _READING


def test_recreated_code_starts_from_the_numbers_just_entered(market_api):
    client = market_api(_make_profile(role="admin"))
    market_id = client.post("/api/v1/markets", json=_korean()).json()["id"]
    client.patch(f"/api/v1/markets/{market_id}", json={"ttsSpeakingRate": 1.3})
    client.delete(f"/api/v1/markets/{market_id}")
    recreated = client.post("/api/v1/markets", json=_korean(ttsSpeakingRate=0.9)).json()
    assert recreated["ttsSpeakingRate"] == 0.9


_KEY_SETTINGS = ("OMNIVOICE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY")
_KEY_FLAGS = ("hasOmnivoiceApiKey", "hasGeminiApiKey", "hasOpenaiApiKey")


def _config_with_cloud_keys() -> MarketGlobalConfig:
    return MarketGlobalConfig(
        id=1,
        tts_provider="gemini_tts",
        translation_prompt_template=DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
        omnivoice_api_key="old-cloud-key",
        gemini_api_key_encrypted=token_crypto.encrypt_secret(
            "old-cloud-key", "market_global_config:gemini_api_key", settings.TOKEN_ENCRYPTION_KEY
        ),
        openai_api_key_encrypted=token_crypto.encrypt_secret(
            "old-cloud-key", "market_global_config:openai_api_key", settings.TOKEN_ENCRYPTION_KEY
        ),
    )


def test_keys_stored_in_the_cloud_are_ignored(market_api, monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "a1" * 32)
    market_api.db.add(_config_with_cloud_keys())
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
    client = market_api(_make_profile())
    res = client.patch(
        "/api/v1/markets/config",
        json={"omnivoiceApiKey": "x", "geminiApiKey": "y", "openaiApiKey": "z", "ttsProvider": "omnivoice"},
    )
    assert res.status_code == 200
    row = market_api.db.configs[0]
    stored = (row.omnivoice_api_key, row.gemini_api_key_encrypted, row.openai_api_key_encrypted)
    assert not any(stored)


def test_connection_checks_use_this_machines_keys(market_api, monkeypatch):
    seen = []

    async def _omnivoice(_url, api_key):
        seen.append(api_key)
        return {"ok": True}

    async def _gemini(api_key, _model):
        seen.append(api_key)
        return {"ok": True}

    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "a1" * 32)
    monkeypatch.setattr(settings, "OMNIVOICE_API_KEY", "machine-omnivoice")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "machine-gemini")
    monkeypatch.setattr(tts_engines, "check_omnivoice_health", _omnivoice)
    monkeypatch.setattr(tts_engines, "check_gemini_tts_health", _gemini)
    market_api.db.add(_config_with_cloud_keys())
    client = market_api(_make_profile())

    typed = {"omnivoiceApiKey": "typed", "geminiApiKey": "typed"}
    client.post("/api/v1/markets/config/omnivoice-health", json=typed)
    client.post("/api/v1/markets/config/tts-health", json={**typed, "ttsProvider": "omnivoice"})
    client.post("/api/v1/markets/config/tts-health", json={**typed, "ttsProvider": "gemini_tts"})
    assert seen == ["machine-omnivoice", "machine-omnivoice", "machine-gemini"]
