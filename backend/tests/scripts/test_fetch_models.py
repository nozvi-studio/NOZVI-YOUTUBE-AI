"""Tests for scripts/fetch_models.py (pinned model download with SHA-256 verification)."""

import hashlib
from pathlib import Path

import pytest

from scripts import fetch_models as fm


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


FILES = {"model.safetensors": b"weights" * 100, "audio_tokenizer/model.safetensors": b"codec" * 50}
SPEC = fm.ModelSpec(
    repo_id="org/tiny",
    revision="abc123",
    local_dir="models/tiny",
    sha256={name: _sha(data) for name, data in FILES.items()},
)


def _write(root: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        target = root / SPEC.local_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def test_verify_model_passes_when_all_files_match(tmp_path):
    _write(tmp_path, FILES)
    assert fm.verify_model(SPEC, tmp_path) == []


def test_verify_model_reports_missing_and_corrupt_files(tmp_path):
    _write(tmp_path, {"model.safetensors": b"truncated"})
    assert sorted(fm.verify_model(SPEC, tmp_path)) == ["audio_tokenizer/model.safetensors", "model.safetensors"]


def test_fetch_skips_download_when_model_is_complete(tmp_path, monkeypatch):
    monkeypatch.setitem(fm.MODELS, "tiny", SPEC)
    _write(tmp_path, FILES)
    calls = []
    fm.fetch_model("tiny", tmp_path, download=lambda **kw: calls.append(kw))
    assert calls == []


def test_fetch_downloads_pinned_revision_when_a_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setitem(fm.MODELS, "tiny", SPEC)
    _write(tmp_path, {"model.safetensors": FILES["model.safetensors"]})
    calls = []

    def fake_download(**kw):
        calls.append(kw)
        _write(tmp_path, FILES)

    fm.fetch_model("tiny", tmp_path, download=fake_download)
    assert calls == [{"repo_id": "org/tiny", "revision": "abc123", "local_dir": str(tmp_path / "models/tiny")}]
    assert fm.verify_model(SPEC, tmp_path) == []


def test_fetch_fails_when_download_still_does_not_match(tmp_path, monkeypatch):
    monkeypatch.setitem(fm.MODELS, "tiny", SPEC)
    with pytest.raises(fm.ModelFetchError):
        fm.fetch_model("tiny", tmp_path, download=lambda **kw: _write(tmp_path, {"model.safetensors": b"bad"}))


def test_omnivoice_spec_is_pinned():
    spec = fm.MODELS["omnivoice"]
    assert spec.repo_id == "k2-fsa/OmniVoice"
    assert spec.revision == "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"
    assert spec.local_dir == "models/omnivoice"
    assert spec.sha256["model.safetensors"] == "730839316de585f4c8298ec0e1712efc10fb19c6fa4e36eb741cb8d51ebcf6aa"


# --- Faster-Whisper prefetch ---------------------------------------------------------------


def _fake_whisper(calls: list, *, local_ok: bool):
    def fake(model, cache_dir=None, local_files_only=False):
        calls.append((model, cache_dir, local_files_only))
        if local_files_only and not local_ok:
            raise OSError("not cached")
        return "/cache/m"

    return fake


def test_whisper_uses_local_copy_without_network():
    calls: list = []
    assert fm.fetch_whisper("large-v3-turbo", None, download=_fake_whisper(calls, local_ok=True)) == "/cache/m"
    assert calls == [("large-v3-turbo", None, True)]


def test_whisper_downloads_when_missing_and_creates_root(tmp_path):
    root = tmp_path / "models" / "faster-whisper"
    calls: list = []
    assert fm.fetch_whisper("m", str(root), download=_fake_whisper(calls, local_ok=False)) == "/cache/m"
    assert calls == [("m", str(root), True), ("m", str(root), False)]
    assert root.is_dir()


def test_whisper_empty_root_means_default_cache(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls: list = []
    fm.fetch_whisper("m", None, download=_fake_whisper(calls, local_ok=False))
    assert [c[1] for c in calls] == [None, None]
    assert list(tmp_path.iterdir()) == []


def test_cli_whisper_reports_failure(monkeypatch, capsys):
    monkeypatch.setattr(fm, "whisper_target", lambda: ("m", None))

    def boom(*args, **kwargs):
        raise OSError("net")

    monkeypatch.setattr(fm, "fetch_whisper", boom)
    assert fm.main(["whisper"]) == 1
    assert "[LOI]" in capsys.readouterr().out


def test_cli_whisper_check_does_not_download(monkeypatch, capsys):
    monkeypatch.setattr(fm, "whisper_target", lambda: ("m", None))
    calls: list = []
    monkeypatch.setattr(fm, "_whisper_download", _fake_whisper(calls, local_ok=False))
    assert fm.main(["whisper", "--check"]) == 1
    assert calls == [("m", None, True)]
