"""Centralized resolution for ffmpeg and ffprobe binaries.

Lookup priority:
1. Explicit FFMPEG_PATH / FFPROBE_PATH setting (when non-empty and points to a file).
2. Project-local binaries under <ROOT_DIR>/tools/ffmpeg/.
3. Bare binary name ("ffmpeg" / "ffprobe") resolved via OS PATH.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from backend.app.core.config import ROOT_DIR, settings

BinarySource = Literal["env", "project", "path"]


def _candidate_filenames(tool: str) -> tuple[str, ...]:
    if os.name == "nt":
        return (f"{tool}.exe", tool)
    return (tool, f"{tool}.exe")


def _resolve_tool_with_source(tool: Literal["ffmpeg", "ffprobe"]) -> tuple[str, BinarySource]:
    explicit = settings.FFMPEG_PATH if tool == "ffmpeg" else settings.FFPROBE_PATH
    if explicit:
        explicit_path = Path(explicit)
        if not explicit_path.is_absolute():
            explicit_path = ROOT_DIR / explicit_path
        if explicit_path.is_file():
            return (str(explicit_path.resolve()), "env")

    project_dir = Path(settings.FFMPEG_DIR)
    if not project_dir.is_absolute():
        project_dir = ROOT_DIR / project_dir
    for name in _candidate_filenames(tool):
        candidate = project_dir / name
        if candidate.is_file():
            return (str(candidate.resolve()), "project")

    return (tool, "path")


def resolve_ffmpeg_bin() -> str:
    return _resolve_tool_with_source("ffmpeg")[0]


def resolve_ffprobe_bin() -> str:
    return _resolve_tool_with_source("ffprobe")[0]


def get_ffmpeg_source() -> BinarySource:
    return _resolve_tool_with_source("ffmpeg")[1]


def get_ffprobe_source() -> BinarySource:
    return _resolve_tool_with_source("ffprobe")[1]
