"""On-disk per-batch cache so interrupted translations resume without re-billing."""

import json
import os
from pathlib import Path
from uuid import UUID


def translation_cache_dir(
    data_dir: Path,
    task_id: UUID,
    market_id: UUID,
    cache_hash: str,
) -> Path:
    return data_dir / ".translation-cache" / str(task_id) / str(market_id) / cache_hash


def _read_cached_batch(cache_dir: Path | None, batch_idx: int) -> dict[int, str] | None:
    if cache_dir is None:
        return None
    path = cache_dir / f"batch_{batch_idx:05d}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return {int(k): str(v) for k, v in raw.items()}
    except Exception:
        return None


def _write_cached_batch(
    cache_dir: Path | None,
    batch_idx: int,
    entries: dict[int, str],
) -> None:
    if cache_dir is None or not entries:
        return
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        dest = cache_dir / f"batch_{batch_idx:05d}.json"
        tmp = dest.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({str(k): v for k, v in entries.items()}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, dest)
    except OSError:
        pass
