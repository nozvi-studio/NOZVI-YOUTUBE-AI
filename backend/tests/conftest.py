from pathlib import Path
import pytest

from backend.app.core import config as config_module


@pytest.fixture(autouse=True)
def _isolate_media_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure backend tests never read from or write into the repository's real ./data folder."""
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def _disable_gender_model(monkeypatch: pytest.MonkeyPatch):
    """Unit tests never launch the real ECAPA gender model (a child process + ~60 MB download).

    Tests that exercise the model path stub `speaker_identity.run_gender_model` directly.
    """
    from backend.app.modules.speakers import speaker_identity

    monkeypatch.setenv("GENDER_DISABLED", "1")
    speaker_identity.gender_python.cache_clear()
    yield
    speaker_identity.gender_python.cache_clear()
