"""Which engine reads a market: this machine's saved choice, the shared switch, or OmniVoice."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import narration_draft
from backend.app.modules.tts import provider_choice
from backend.app.shared import machine_settings

SHARED_GEMINI = SimpleNamespace(tts_provider="gemini_tts")
SHARED_OMNI = SimpleNamespace(tts_provider="edge_tts")


@pytest.fixture(autouse=True)
def _own_machine(tmp_path, monkeypatch):
    monkeypatch.setattr(machine_settings.settings, "MEDIA_DATA_DIR", str(tmp_path))


def _market(code, language="", **extra):
    return SimpleNamespace(id=uuid4(), code=code, target_language=language, tts_speaking_rate=1.2, **extra)


def test_nothing_saved_follows_the_shared_switch():
    assert provider_choice.active_provider(SHARED_GEMINI) == "gemini_tts"
    assert provider_choice.active_provider(SHARED_OMNI) == "omnivoice"
    assert provider_choice.active_provider(None) == "omnivoice"


def test_saved_choice_wins():
    machine_settings.save_tts_provider("vina_tts")
    assert provider_choice.active_provider(SHARED_GEMINI) == "vina_tts"


def test_unknown_saved_value_is_ignored():
    machine_settings.save_tts_provider("elevenlabs")
    assert provider_choice.active_provider(SHARED_GEMINI) == "gemini_tts"


def test_saving_keeps_hardware_mode_and_market_settings():
    machine_settings.save_hardware_mode("light")
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.3})
    machine_settings.save_tts_provider("vina_tts")
    assert machine_settings.load_hardware_mode() == "light"
    assert machine_settings.load_market_settings("KR") == {"tts_speaking_rate": 1.3}
    assert machine_settings.load_tts_provider() == "vina_tts"


@pytest.mark.parametrize(
    ("code", "provider"),
    [("PH", "omnivoice"), ("TH", "omnivoice"), ("VN", "omnivoice"), ("XX", "omnivoice"),
     ("KR", "vina_tts"), ("JP", "vina_tts"), ("ID", "vina_tts"), ("MX", "vina_tts")],
)
def test_languages_without_a_model_use_omnivoice(code, provider):
    assert provider_choice.provider_for_market("vina_tts", _market(code)) == provider


@pytest.mark.parametrize(
    ("code", "language"),
    [("UA", "Tiếng Ukraina"), ("UA", "Ukrainian"), ("BD", "Tiếng Bengali"), ("HU", "Tiếng Hungary"),
     ("MM", "Tiếng Myanmar"), ("MY", "Bahasa Melayu"), ("DE", "Tiếng Đức"), ("BR", "Tiếng Bồ Đào Nha")],
)
def test_a_similar_language_name_is_not_read_in_another_language(code, language):
    assert provider_choice.provider_for_market("vina_tts", _market(code, language)) == "omnivoice"


@pytest.mark.parametrize(
    ("language", "expected"),
    [("Tiếng Nga", "ru"), ("Tiếng Anh", "en"), ("Bahasa Indonesia", "id"), ("Tiếng Ả Rập", "ar"),
     ("Tiếng Tây Ban Nha", "es"), ("Tiếng Hàn", "ko")],
)
def test_an_unknown_code_is_read_by_its_language_name(language, expected):
    assert provider_choice.vina_language(_market("ZZ", language)) == expected


def test_other_providers_are_not_changed_by_the_language():
    assert provider_choice.provider_for_market("gemini_tts", _market("PH")) == "gemini_tts"


def test_only_admins_are_offered_the_paid_provider():
    assert provider_choice.selectable_providers(SHARED_OMNI, is_admin=False) == ["omnivoice", "vina_tts"]
    assert "gemini_tts" in provider_choice.selectable_providers(SHARED_OMNI, is_admin=True)
    assert "gemini_tts" in provider_choice.selectable_providers(SHARED_GEMINI, is_admin=False)


async def _attach(monkeypatch, market):
    monkeypatch.setattr(narration_draft, "inputs", lambda t, m: ())
    monkeypatch.setattr(narration_draft, "fingerprint", lambda *a: "fp")

    class _Db:
        async def get(self, *_a):
            return SHARED_OMNI

    monkeypatch.setattr(narration_draft.local_db, "is_sqlite_session", lambda _db: False)
    draft = {
        "fingerprint": "fp", "voices": {"1": "male", "2": "female"},
        "lines": [{"start": 0, "end": 900, "speaker": s, "text": "안녕"} for s in (1, 2)],
    }
    await narration_draft.attach_provider_config(_Db(), SimpleNamespace(), market, draft)
    return draft


@pytest.mark.asyncio
async def test_draft_gets_the_vina_voices_and_language(monkeypatch):
    machine_settings.save_tts_provider("vina_tts")
    draft = await _attach(monkeypatch, _market("KR", tts_voice_male="Puck", vina_voice_female="F4"))
    assert (draft["provider"], draft["language"], draft["rate"]) == ("vina_tts", "ko", 1.2)
    assert draft["voiceIds"] == {"male": "M1", "female": "F4"}


@pytest.mark.asyncio
async def test_philippine_draft_says_omnivoice(monkeypatch):
    machine_settings.save_tts_provider("vina_tts")
    assert (await _attach(monkeypatch, _market("PH")))["provider"] == "omnivoice"
