"""Tests for how the OmniVoice server resolves OMNIVOICE_MODEL_ID (scripts/omnivoice_server.py)."""

from pathlib import Path

import pytest

import scripts.omnivoice_server as srv


def _make_model(root: Path) -> Path:
    model_dir = root / "models" / "omnivoice"
    model_dir.mkdir(parents=True)
    (model_dir / "config.json").write_text("{}")
    return model_dir


@pytest.mark.parametrize("raw", ["", "k2-fsa/OmniVoice"])
def test_default_uses_local_folder_when_present(tmp_path, raw):
    model_dir = _make_model(tmp_path)
    assert srv.resolve_model_id(raw, tmp_path) == str(model_dir.resolve())


@pytest.mark.parametrize("raw", ["", "k2-fsa/OmniVoice"])
def test_default_falls_back_to_hub_without_local_folder(tmp_path, raw):
    assert srv.resolve_model_id(raw, tmp_path) == "k2-fsa/OmniVoice"


@pytest.mark.parametrize("raw", ["./models/omnivoice", "models/omnivoice", ".\\models\\omnivoice"])
def test_configured_local_path_resolves_when_present(tmp_path, raw):
    model_dir = _make_model(tmp_path)
    assert srv.resolve_model_id(raw, tmp_path) == str(model_dir.resolve())


@pytest.mark.parametrize("raw", ["./models/omnivoice", "models/omnivoice", ".\\models\\omnivoice"])
def test_configured_local_path_missing_raises_clear_error(tmp_path, raw):
    with pytest.raises(srv.ModelNotFound) as info:
        srv.resolve_model_id(raw, tmp_path)
    assert "setup-nozvi.bat" in str(info.value) and "OMNIVOICE_MODEL_ID" in str(info.value)


def test_absolute_missing_path_raises(tmp_path):
    with pytest.raises(srv.ModelNotFound):
        srv.resolve_model_id(str(tmp_path / "nope"), tmp_path)


def test_other_hub_repo_id_is_kept(tmp_path):
    assert srv.resolve_model_id("someone/OmniVoice-ft", tmp_path) == "someone/OmniVoice-ft"


def test_preload_with_missing_model_logs_message_and_exits_1(monkeypatch, caplog):
    monkeypatch.setattr(srv, "MODEL_ERROR", srv.ModelNotFound("Khong tim thay thu muc model OmniVoice: X"))
    monkeypatch.setattr(srv, "_model", None)
    monkeypatch.setattr("sys.argv", ["omnivoice_server.py", "--preload"])
    with pytest.raises(SystemExit) as info:
        srv.main()
    assert info.value.code == 1
    assert "Khong tim thay thu muc model OmniVoice: X" in caplog.text
