"""Group subtitle fragments spoken in one breath into one sentence for synthesis.

Subtitles split a spoken sentence over several short lines. Synthesizing each line alone
squeezes it into its own short slot (heavy speed-up) and breaks the intonation at every
line. Consecutive lines of the same voice role and character with a short gap are read as
one sentence.
"""

from __future__ import annotations

MERGE_MAX_GAP_MS = 600
MERGE_MAX_SPAN_MS = 8000
# Same cap as auto_split_long_lines(max_chars=100): merging must not rebuild what it split.
MERGE_MAX_CHARS = 100
MIN_SLOT_MS = 200

_NO_SPACE_RANGES = (
    (0x3040, 0x30FF),  # hiragana, katakana
    (0x3400, 0x4DBF),  # CJK extension A
    (0x4E00, 0x9FFF),  # CJK unified ideographs
    (0x0E00, 0x0E7F),  # Thai
)


def _is_unspaced_script(char: str) -> bool:
    code = ord(char)
    return any(lo <= code <= hi for lo, hi in _NO_SPACE_RANGES)


def join_spoken_texts(parts: list[str]) -> str:
    """Join fragments with a space, except between scripts written without spaces."""
    out = ""
    for part in (p.strip() for p in parts):
        if not part:
            continue
        if out and not (_is_unspaced_script(out[-1]) and _is_unspaced_script(part[0])):
            out += " "
        out += part
    return out


def group_cue_entries(
    entries: list[dict],
    *,
    spillover_ms: int,
    guard_ms: int = 40,
    max_gap_ms: int = MERGE_MAX_GAP_MS,
    max_span_ms: int = MERGE_MAX_SPAN_MS,
    max_chars: int = MERGE_MAX_CHARS,
) -> list[dict]:
    """Merge consecutive same-role cue entries into sentence entries with a recomputed slot.

    Each result keeps the first line's `cue_index`, a copy of the first line whose `end` is
    the last line's end (`line`), the original lines (`lines`), the joined `text` and a
    `max_duration_ms` slot that stops `guard_ms` before the next sentence.
    """
    groups: list[list[dict]] = []
    for entry in entries:
        if groups:
            current = groups[-1]
            first, last = current[0]["line"], current[-1]["line"]
            line = entry["line"]
            if (
                entry["role"] == current[-1]["role"]
                # Two characters can share one voice role; keep their turns apart.
                and line.get("character") == last.get("character")
                and int(line["start"]) - int(last["end"]) <= max_gap_ms
                and int(line["end"]) - int(first["start"]) <= max_span_ms
                and len(join_spoken_texts([str(m.get("text") or "") for m in [*current, entry]])) <= max_chars
            ):
                current.append(entry)
                continue
        groups.append([entry])

    merged: list[dict] = []
    for members in groups:
        head = members[0]
        line = {**head["line"], "end": int(members[-1]["line"]["end"])}
        merged.append({
            **head,
            "line": line,
            "lines": [m["line"] for m in members],
            "text": join_spoken_texts([str(m.get("text") or "") for m in members]),
        })
    for pos, item in enumerate(merged):
        start, end = int(item["line"]["start"]), int(item["line"]["end"])
        if pos + 1 < len(merged):
            next_start = int(merged[pos + 1]["line"]["start"])
            allowed_end = min(end + spillover_ms, max(end, next_start - guard_ms))
        else:
            allowed_end = end + spillover_ms
        item["max_duration_ms"] = max(MIN_SLOT_MS, end - start, allowed_end - start)
    return merged
