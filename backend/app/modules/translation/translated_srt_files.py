"""Locate translated `<base>.<MARKET>.srt` files for a task on disk."""

from pathlib import Path
import re

from backend.app.models.transvoice import DubTask
from backend.app.shared import media_processor


def resolve_translated_srt_path(
    data_dir: Path,
    file_name: str,
    market_code: str,
    folder_name: str | None = None,
) -> Path:
    video_dir = media_processor.resolve_video_data_dir(
        data_dir, file_name, folder_name=folder_name
    )
    base_name = media_processor.sanitize_output_basename(file_name)
    safe_code = re.sub(r"[^A-Za-z0-9_-]+", "", (market_code or "TRANS").upper()) or "TRANS"
    return video_dir / f"{base_name}.{safe_code}.srt"


def resolve_existing_translated_srt_path(
    data_dir: Path,
    task: DubTask,
) -> Path | None:
    if not task.translated_srt_path:
        return None
    root = data_dir.resolve()
    candidate = (root / task.translated_srt_path).resolve()
    try:
        if not candidate.is_relative_to(root):
            return None
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def list_task_translated_srt_files(
    data_dir: Path,
    task: DubTask,
) -> dict[str, Path]:
    """Discover all <base_name>.<MARKET_CODE>.srt files in the video's data folder."""
    root = data_dir.resolve()
    orig_path = media_processor.resolve_srt_file_path(
        root,
        task.file_name,
        folder_name=task.resolved_output_folder_id or task.target_output_folder_id,
    )
    if not orig_path.is_file():
        orig_path = media_processor.resolve_srt_file_path(root, task.file_name)

    video_dir = orig_path.parent
    base_name = media_processor.sanitize_output_basename(task.file_name)
    prefix = f"{base_name}."
    found: dict[str, Path] = {}

    if video_dir.is_dir():
        for entry in sorted(video_dir.iterdir()):
            if not entry.is_file():
                continue
            name = entry.name
            if not name.startswith(prefix) or not name.endswith(".srt"):
                continue
            if name == f"{base_name}.srt":
                continue
            code = name[len(prefix) : -4].strip().upper()
            if code and re.fullmatch(r"[A-Z0-9_-]{1,32}", code):
                resolved = entry.resolve()
                try:
                    if resolved.is_relative_to(root):
                        found[code] = resolved
                except ValueError:
                    continue

    # Also include task.translated_srt_path if it points to another valid code
    existing = resolve_existing_translated_srt_path(root, task)
    if existing is not None:
        name = existing.name
        if name.startswith(prefix) and name.endswith(".srt") and name != f"{base_name}.srt":
            code = name[len(prefix) : -4].strip().upper()
            if code and code not in found:
                found[code] = existing

    return found


def resolve_translated_srt_for_market(
    data_dir: Path,
    task: DubTask,
    market_code: str | None = None,
) -> Path | None:
    if market_code:
        clean_code = market_code.strip().upper()
        files_map = list_task_translated_srt_files(data_dir, task)
        if clean_code in files_map:
            return files_map[clean_code]
        return None
    return resolve_existing_translated_srt_path(data_dir, task)
