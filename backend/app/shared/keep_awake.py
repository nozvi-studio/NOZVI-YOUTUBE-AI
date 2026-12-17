"""Prevent Windows from entering sleep/standby while media-worker jobs are active.

Uses Win32 `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` with a
thread-safe active toggle so the display can still turn off while CPU/GPU work
continues uninterrupted. Safe no-op on Linux/macOS.
"""

from __future__ import annotations

import logging
import sys
import threading

logger = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class KeepAwakeController:
    """Idempotent OS sleep-prevention controller for background worker processes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def set_active(self, active: bool) -> bool:
        """Enable or release OS system-awake execution state when state changes."""
        want = bool(active)
        with self._lock:
            if want == self._active:
                return self._active
            applied = self._apply_os_state(want)
            if applied:
                self._active = want
                logger.info(
                    "Windows keep-awake %s",
                    "enabled (active worker jobs)" if want else "released (worker idle)",
                )
            return self._active

    def _apply_os_state(self, active: bool) -> bool:
        if sys.platform != "win32":
            return True
        try:
            import ctypes

            flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if active else ES_CONTINUOUS
            result = ctypes.windll.kernel32.SetThreadExecutionState(flags)
            return result != 0
        except Exception as exc:
            logger.debug("SetThreadExecutionState(%s) failed: %s", active, exc)
            return False


keep_awake = KeepAwakeController()
