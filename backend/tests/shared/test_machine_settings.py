"""The hardware mode is a per-machine setting kept in a small file in the data folder."""

from backend.app.shared import machine_settings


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
