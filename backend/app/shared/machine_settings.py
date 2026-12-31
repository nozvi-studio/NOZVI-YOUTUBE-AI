"""Per-machine settings kept in a small JSON file in the data folder.

The hardware mode belongs to the machine the worker runs on, not to the account: two
machines on one account can run different modes. The API and the worker run on the same
machine and read the same file. The same goes for how each market is read aloud, and by
which voice provider.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.app.core.config import settings
from backend.app.shared.hardware_policy import HardwareMode, normalize_hardware_mode

logger = logging.getLogger(__name__)

MACHINE_SETTINGS_FILENAME = ".nozvi_machine.json"
_HARDWARE_MODE_KEY = "hardwareMode"
_TTS_PROVIDER_KEY = "ttsProvider"
_MARKETS_KEY = "markets"
# Only the API process writes this file; the worker reads it.
_write_lock = threading.Lock()


def _settings_path(data_dir: Path | None) -> Path:
    root = data_dir if data_dir is not None else Path(settings.MEDIA_DATA_DIR)
    return root.resolve() / MACHINE_SETTINGS_FILENAME


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(_with_retry(lambda: path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        logger.warning("event=machine_settings_unreadable path=%s error=%s", path, type(err).__name__)
        return {}
    return data if isinstance(data, dict) else {}


def load_hardware_mode(data_dir: Path | None = None) -> HardwareMode:
    """This machine's hardware mode; balanced when unset or unreadable."""
    return normalize_hardware_mode(_read(_settings_path(data_dir)).get(_HARDWARE_MODE_KEY))


def _read_or_raise(path: Path) -> dict[str, Any]:
    """Like `_read`, but a file that is merely in use raises.

    Treating it as empty would overwrite, or delete files named in, everything saved before.
    """
    try:
        loaded = json.loads(_with_retry(lambda: path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except ValueError as err:
        logger.warning("event=machine_settings_unreadable path=%s error=%s", path, type(err).__name__)
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _update(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Apply `change` to the stored settings and replace the file atomically."""
    with _write_lock:
        data = _read_or_raise(path)
        change(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        _with_retry(lambda: os.replace(tmp, path))


def _with_retry(action: Callable[[], Any]) -> Any:
    # On Windows the worker's 5 s read (or a virus scanner) can hold the file open for a moment.
    for attempt in range(5):
        try:
            return action()
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def save_hardware_mode(mode: str, data_dir: Path | None = None) -> HardwareMode:
    """Store this machine's hardware mode (atomic replace) and return the normalized value."""
    normalized = normalize_hardware_mode(mode)
    _update(_settings_path(data_dir), lambda data: data.__setitem__(_HARDWARE_MODE_KEY, normalized))
    return normalized


def load_tts_provider(data_dir: Path | None = None) -> str | None:
    """The voice provider saved on this machine; None when nobody chose one here."""
    saved = _read(_settings_path(data_dir)).get(_TTS_PROVIDER_KEY)
    return saved if isinstance(saved, str) and saved else None


def save_tts_provider(provider: str | None, data_dir: Path | None = None) -> None:
    """None forgets the choice, so the machine follows the shared switch again."""

    def change(data: dict) -> None:
        if provider is None:
            data.pop(_TTS_PROVIDER_KEY, None)
        else:
            data[_TTS_PROVIDER_KEY] = provider

    _update(_settings_path(data_dir), change)


def _market_key(code: str) -> str:
    return (code or "").strip().upper()


def _markets(data: dict[str, Any]) -> dict[str, Any]:
    markets = data.get(_MARKETS_KEY)
    return markets if isinstance(markets, dict) else {}


def load_market_settings(code: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Reading settings changed on this machine for one market code; empty when none."""
    saved = _markets(_read(_settings_path(data_dir))).get(_market_key(code))
    return dict(saved) if isinstance(saved, dict) else {}


def market_settings_mention(text: str, data_dir: Path | None = None) -> bool:
    """Whether any market's settings on this machine hold exactly this text, e.g. a file path."""

    def _holds(value: Any) -> bool:
        if isinstance(value, dict):
            return any(_holds(item) for item in value.values())
        return value == text

    return _holds(_markets(_read_or_raise(_settings_path(data_dir))))


def save_market_settings(code: str, changes: dict[str, Any], data_dir: Path | None = None) -> None:
    """Merge `changes` into this machine's settings of one market code."""
    key = _market_key(code)

    def _change(data: dict[str, Any]) -> None:
        markets = _markets(data)
        saved = markets.get(key)
        markets[key] = {**(saved if isinstance(saved, dict) else {}), **changes}
        data[_MARKETS_KEY] = markets

    _update(_settings_path(data_dir), _change)


def copy_market_settings(source: str, target: str, data_dir: Path | None = None) -> None:
    """Give `target` the settings `source` has on this machine (used when a code is renamed)."""
    saved = load_market_settings(source, data_dir)
    if not saved or _market_key(source) == _market_key(target):
        return
    clear_market_settings(target, data_dir)
    save_market_settings(target, saved, data_dir)


def clear_market_settings(code: str, data_dir: Path | None = None) -> None:
    """Forget this machine's settings of one market code."""
    if not load_market_settings(code, data_dir):
        return

    def _change(data: dict[str, Any]) -> None:
        _markets(data).pop(_market_key(code), None)

    _update(_settings_path(data_dir), _change)
