"""ffprobe helpers: video dimensions and audio stream presence."""

from __future__ import annotations

import logging
from pathlib import Path

from backend.app.core.ffmpeg_bin import resolve_ffprobe_bin
from backend.app.shared import subprocess_compat

logger = logging.getLogger(__name__)


async def probe_video_dimensions(video_path: Path) -> tuple[int, int]:
    """Read (width, height) via ffprobe; fallback to (1920, 1080) on error."""
    try:
        _rc, stdout_bytes, _ = await subprocess_compat.run_process(
            [
                resolve_ffprobe_bin(),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=s=x:p=0",
                str(video_path),
            ],
            timeout=15,
        )
        raw = stdout_bytes.decode("utf-8", errors="ignore").strip().splitlines()
        if raw:
            parts = raw[0].strip().lower().split("x")
            if len(parts) == 2:
                w, h = int(parts[0]), int(parts[1])
                if w >= 64 and h >= 64:
                    return w, h
    except Exception as exc:
        logger.warning("ffprobe dimensions fallback (1920x1080) for %s: %s", video_path.name, exc)
    return 1920, 1080


async def probe_has_audio_stream(video_path: Path) -> bool:
    """True when the file has at least one audio stream (needed for residual original dialogue)."""
    try:
        rc, out, _ = await subprocess_compat.run_process(
            [
                resolve_ffprobe_bin(),
                "-v",
                "error",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=index",
                "-of",
                "csv=p=0",
                str(video_path),
            ],
            timeout=15,
        )
    except Exception:
        return False
    return rc == 0 and bool(out.strip())
