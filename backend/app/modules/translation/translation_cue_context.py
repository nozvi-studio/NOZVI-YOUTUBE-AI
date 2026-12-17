"""Per-cue translation inputs: speaking-slot duration budget and Step-1 speaker role tags."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

from backend.app.shared.srt_utils import SrtCue, _ts_to_ms


SLOT_MAX_SPILLOVER_SEC = 1.20
SLOT_GUARD_GAP_SEC = 0.04


def _cue_duration_sec(cue: SrtCue) -> float:
    diff_ms = max(100, _ts_to_ms(cue.end) - _ts_to_ms(cue.start))
    return round(diff_ms / 1000.0, 2)


def compute_cue_slot_sec(
    cues: list[SrtCue],
    cue_idx: int,
    *,
    max_spillover_sec: float = SLOT_MAX_SPILLOVER_SEC,
    guard_gap_sec: float = SLOT_GUARD_GAP_SEC,
) -> float:
    """Compute effective speaking slot duration up to the next cue minus a small safety gap."""
    cue = cues[cue_idx]
    start_ms = _ts_to_ms(cue.start)
    end_ms = _ts_to_ms(cue.end)
    base_ms = max(100, end_ms - start_ms)
    spill_ms = max(0, int(round(max_spillover_sec * 1000)))
    guard_ms = max(0, int(round(guard_gap_sec * 1000)))

    if cue_idx + 1 < len(cues):
        next_start_ms = _ts_to_ms(cues[cue_idx + 1].start)
        max_allowed_end = min(end_ms + spill_ms, max(end_ms, next_start_ms - guard_ms))
    else:
        max_allowed_end = end_ms + spill_ms

    slot_ms = max(base_ms, max_allowed_end - start_ms)
    return round(slot_ms / 1000.0, 2)


def load_speaker_roles_for_srt(
    data_dir: Path,
    task_id: UUID,
    original_srt_text: str,
) -> dict[int, str]:
    """Load cached Step-1 diarization speaker gender labels ('Nam'/'Nữ') keyed by cue index."""
    speakers_path = data_dir / ".narration" / str(task_id) / "speakers.json"
    if not speakers_path.is_file():
        return {}
    try:
        payload = json.loads(speakers_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    expected_digest = hashlib.sha256(original_srt_text.encode("utf-8")).hexdigest()
    if payload.get("source") != expected_digest:
        return {}
    roles: dict[int, str] = {}
    for row in payload.get("rows") or []:
        if not isinstance(row, dict):
            continue
        idx = row.get("index")
        spk = row.get("speaker")
        if not isinstance(idx, int) or idx <= 0:
            continue
        if spk == 1:
            roles[idx] = "Nam"
        elif spk == 2:
            roles[idx] = "Nữ"
    return roles
