"""Per-machine settings kept in a small JSON file in the data folder.

The hardware mode belongs to the machine the worker runs on, not to the account: two
machines on one account can run different modes. The API and the worker run on the same
machine and read the same file.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from backend.app.core.config import settings
from backend.app.shared.hardware_policy import HardwareMode, normalize_hardware_mode

logger = logging.getLogger(__name__)

MACHINE_SETTINGS_FILENAME = ".nozvi_machine.json"
_HARDWARE_MODE_KEY = "hardwareMode"


def _settings_path(data_dir: Path | None) -> Path:
    root = data_dir if data_dir is not None else Path(settings.MEDIA_DATA_DIR)
    return root.resolve() / MACHINE_SETTINGS_FILENAME


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        logger.warning("event=machine_settings_unreadable path=%s error=%s", path, type(err).__name__)
        return {}
    return data if isinstance(data, dict) else {}


def load_hardware_mode(data_dir: Path | None = None) -> HardwareMode:
    """This machine's hardware mode; balanced when unset or unreadable."""
    return normalize_hardware_mode(_read(_settings_path(data_dir)).get(_HARDWARE_MODE_KEY))


def save_hardware_mode(mode: str, data_dir: Path | None = None) -> HardwareMode:
    """Store this machine's hardware mode (atomic replace) and return the normalized value."""
    normalized = normalize_hardware_mode(mode)
    path = _settings_path(data_dir)
    data = _read(path)
    data[_HARDWARE_MODE_KEY] = normalized
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # On Windows the worker's 5 s read (or a virus scanner) can hold the file open for a moment.
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)
    return normalized
