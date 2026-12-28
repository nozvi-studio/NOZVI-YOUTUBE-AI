"""Check that a translated line belongs to the source line whose number it carries.

A model that merges two short lines keeps counting 1, 2, 3..., so every later translation
lands one line too early while the numbers look fine. Each line therefore travels with the
start of its source text, which the model has to copy back.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)

SOURCE_KEY_CHARS = 6


def source_key(text: str) -> str:
    return (text or "").strip()[:SOURCE_KEY_CHARS]


def _comparable(key: Any) -> str:
    return "".join(ch for ch in str(key or "") if ch.isalnum()).casefold()


def accept_entries(items: list[dict], returned: list) -> dict[int, str]:
    """Texts that carry the number and the source of the same line; blanks are left out.

    A model that never copies the source is trusted only when it answered every line.
    """
    expected = {int(item["index"]): _comparable(item["source"]) for item in items}
    accepted: dict[int, str] = {}
    by_number: dict[int, str] = {}
    misplaced: set[str] = set()
    has_source = False
    for entry in returned:
        if not isinstance(entry, dict):
            continue
        try:
            index = int(entry["index"])
        except (KeyError, TypeError, ValueError):
            continue
        text = str(entry.get("text") or "").strip()
        if index not in expected:
            continue
        has_source = has_source or "source" in entry
        if not text:
            continue
        by_number.setdefault(index, text)
        if "source" in entry:
            key = _comparable(entry["source"])
            if key == expected[index]:
                accepted.setdefault(index, text)
            else:
                misplaced.add(key)
    if has_source:
        # A line split in two can put its second half on the right number: the first half,
        # found under another number, gives it away.
        return {index: text for index, text in accepted.items() if expected[index] not in misplaced}
    if by_number.keys() == expected.keys():
        logger.warning("Translation reply has no source text; %d lines accepted by number only", len(by_number))
        return by_number
    return {}
