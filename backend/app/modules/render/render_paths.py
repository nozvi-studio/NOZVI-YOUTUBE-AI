"""Render data-dir, output video path and dubbed audio path resolution."""

from __future__ import annotations

from pathlib import Path
import re

from backend.app.core.config import settings
from backend.app.core.config import ROOT_DIR
from backend.app.models.market import Market
from backend.app.models.transvoice import DubTask
from backend.app.shared import media_processor
from backend.app.modules.narration import narration as narration_service


def _data_dir() -> Path:
    raw = getattr(settings, "MEDIA_DATA_DIR", None)
    if raw:
        return Path(raw)
    return ROOT_DIR / "data"


def resolve_render_output_path(
    task: DubTask,
    market: Market,
    *,
    data_dir: Path | None = None,
) -> Path:
    """Resolve output video path: data/<video_stem>/<video_stem>.<MARKET_CODE>.mp4."""
    base = data_dir if data_dir is not None else _data_dir()
    video_dir = media_processor.resolve_video_data_dir(
        base,
        task.file_name,
        folder_name=task.resolved_output_folder_id,
    )
    stem = media_processor.sanitize_output_basename(task.file_name)
    code = re.sub(r"[^A-Za-z0-9_-]+", "_", (market.code or "MARKET").strip().upper()).strip("_") or "MARKET"
    return (video_dir / f"{stem}.{code}.mp4").resolve()


def resolve_dubbed_audio_path(task: DubTask, market: Market) -> Path | None:
    """Locate Step 3 dubbed MP3 (prefers readable export path, falls back to internal path)."""
    export_p = narration_service.export_path(task, market)
    if export_p is not None and export_p.is_file() and export_p.stat().st_size > 1024:
        return export_p
    internal_p = narration_service.output_path(task, market)
    if internal_p.is_file() and internal_p.stat().st_size > 1024:
        return internal_p
    return None
