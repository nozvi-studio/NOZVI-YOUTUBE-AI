"""The hardware mode is a per-machine setting kept in a small file in the data folder."""

import json
import uuid
from pathlib import Path

import pytest

from backend.app.core.config import settings
from backend.app.models.market import Market
from backend.app.shared import machine_settings, market_machine_settings


def test_missing_file_means_balanced(tmp_path):
    assert machine_settings.load_hardware_mode(tmp_path) == "balanced"


def test_saved_mode_is_read_back(tmp_path):
    assert machine_settings.save_hardware_mode("light", tmp_path) == "light"
    assert machine_settings.load_hardware_mode(tmp_path) == "light"
    assert [p.name for p in tmp_path.iterdir()] == [machine_settings.MACHINE_SETTINGS_FILENAME]


def test_broken_file_means_balanced(tmp_path):
    (tmp_path / machine_settings.MACHINE_SETTINGS_FILENAME).write_text("{not json", encoding="utf-8")
    assert machine_settings.load_hardware_mode(tmp_path) == "balanced"


def test_unknown_mode_means_balanced(tmp_path):
    (tmp_path / machine_settings.MACHINE_SETTINGS_FILENAME).write_text('{"hardwareMode": "turbo"}', encoding="utf-8")
    assert machine_settings.load_hardware_mode(tmp_path) == "balanced"


def test_saving_keeps_other_keys(tmp_path):
    (tmp_path / machine_settings.MACHINE_SETTINGS_FILENAME).write_text('{"other": 1}', encoding="utf-8")
    machine_settings.save_hardware_mode("max", tmp_path)
    import json

    data = json.loads((tmp_path / machine_settings.MACHINE_SETTINGS_FILENAME).read_text(encoding="utf-8"))
    assert data == {"other": 1, "hardwareMode": "max"}


def _market(code="KR", **values):
    fields = {"chars_per_second": 8.0, "tts_speaking_rate": 1.05, **values}
    return Market(id=uuid.uuid4(), user_id=uuid.uuid4(), code=code, name=code, target_language=code, **fields)


def test_market_settings_stay_on_their_machine(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.2}, a)
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 0.9}, b)
    assert machine_settings.load_market_settings("KR", a) == {"tts_speaking_rate": 1.2}
    assert machine_settings.load_market_settings("KR", b) == {"tts_speaking_rate": 0.9}


def test_market_settings_and_hardware_mode_share_the_file(tmp_path):
    machine_settings.save_hardware_mode("max", tmp_path)
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.2}, tmp_path)
    machine_settings.save_market_settings("PH", {"tts_speaking_rate": 1.1}, tmp_path)
    machine_settings.save_market_settings("KR", {"chars_per_second": 9.0}, tmp_path)
    assert machine_settings.load_hardware_mode(tmp_path) == "max"
    machine_settings.save_hardware_mode("light", tmp_path)
    assert machine_settings.load_market_settings("KR", tmp_path) == {"tts_speaking_rate": 1.2, "chars_per_second": 9.0}
    assert machine_settings.load_market_settings("PH", tmp_path) == {"tts_speaking_rate": 1.1}


def test_saving_does_not_wipe_a_file_that_cannot_be_read_right_now(tmp_path, monkeypatch):
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.2}, tmp_path)

    def _locked(*_args, **_kwargs):
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", _locked)
        with pytest.raises(PermissionError):
            machine_settings.save_market_settings("PH", {"tts_speaking_rate": 1.1}, tmp_path)
    assert machine_settings.load_market_settings("KR", tmp_path) == {"tts_speaking_rate": 1.2}


def test_market_settings_can_be_copied_and_cleared(tmp_path):
    machine_settings.save_market_settings("KR", {"tts_speaking_rate": 1.2}, tmp_path)
    machine_settings.copy_market_settings("KR", "KO", tmp_path)
    machine_settings.clear_market_settings("KR", tmp_path)
    assert machine_settings.load_market_settings("KO", tmp_path) == {"tts_speaking_rate": 1.2}
    assert machine_settings.load_market_settings("KR", tmp_path) == {}


def test_unset_fields_use_the_shared_market(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    market = _market()
    market_machine_settings.save_machine_settings(market, tts_speaking_rate=1.2)
    local = market_machine_settings.with_machine_settings(market)
    assert (local.id, local.code, local.tts_speaking_rate) == (market.id, "KR", 1.2)
    assert local.chars_per_second == 8.0
    # The database row must stay untouched, or a later commit would publish it.
    assert market.tts_speaking_rate == 1.05


def test_unchosen_voices_have_empty_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    local = market_machine_settings.with_machine_settings(_market())
    assert {name: getattr(local, name) for name in market_machine_settings.MACHINE_MARKET_FIELDS} == {
        "chars_per_second": 8.0, "tts_speaking_rate": 1.05, "tts_climax_config": None,
        "tts_voice_male": "", "tts_voice_female": "",
        "tts_ref_audio_male": "", "tts_ref_text_male": "",
        "tts_ref_audio_female": "", "tts_ref_text_female": "",
        "vina_voice_male": "", "vina_voice_female": "",
    }


def test_market_code_case_does_not_matter(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    market_machine_settings.save_machine_settings(_market("KR"), tts_speaking_rate=1.2)
    assert market_machine_settings.with_machine_settings(_market("kr")).tts_speaking_rate == 1.2


def test_invalid_values_are_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    broken = {
        "chars_per_second": "abc",
        "tts_speaking_rate": -1,
        "tts_climax_config": "x",
        "tts_ref_audio_male": 5,
        "name": "Hacked",
    }
    path = tmp_path / machine_settings.MACHINE_SETTINGS_FILENAME
    path.write_text(json.dumps({"markets": {"KR": broken, "PH": "x"}}), encoding="utf-8")
    local = market_machine_settings.with_machine_settings(_market("KR"))
    assert (local.chars_per_second, local.tts_speaking_rate) == (8.0, 1.05)
    assert (local.tts_ref_audio_male, local.name) == ("", "KR")
    assert market_machine_settings.with_machine_settings(_market("PH")).tts_speaking_rate == 1.05
