"""Check that a translated line belongs to the source line whose number it carries.

A model that merges two short lines keeps counting 1, 2, 3..., so every later translation
lands one line too early while the numbers look fine. Each line therefore travels with the
start of its source text, which the model has to copy back.
"""

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Long enough to tell neighbouring lines apart; six Chinese characters are often the whole line.
SOURCE_KEY_CHARS = 6
SOURCE_KEY_CHARS_ALPHABETIC = 16
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def source_key(text: str) -> str:
    """The start of a line, from its first letter or digit."""
    line = (text or "").strip()
    start = next((pos for pos, ch in enumerate(line) if ch.isalnum()), 0)
    key = line[start : start + SOURCE_KEY_CHARS]
    if not _CJK.search(key):
        key = line[start : start + SOURCE_KEY_CHARS_ALPHABETIC]
    return key.strip()


def _comparable(key: Any) -> str:
    return "".join(ch for ch in str(key or "") if ch.isalnum()).casefold()


def accept_entries(items: list[dict], returned: list) -> dict[int, str]:
    """Texts that carry the number and the source of the same line; blanks are left out.

    A model that never copies the source is trusted only when it answered every line.
    """
    keys = {int(item["index"]): _comparable(item["source"]) for item in items}
    lines = {int(item["index"]): _comparable(item.get("text")) for item in items}

    def is_source_of(index: int, copied: str) -> bool:
        key = keys[index]
        # Some models copy more of the line than asked. "我们" is still not the line "我".
        return copied == key or bool(key and copied.startswith(key) and lines[index].startswith(copied))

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
        if index not in keys:
            continue
        copied = _comparable(entry.get("source"))
        has_source = has_source or bool(copied)
        if not text:
            continue
        by_number.setdefault(index, text)
        if is_source_of(index, copied):
            accepted.setdefault(index, text)
        elif copied:
            misplaced.add(copied)
    if not has_source:
        if by_number.keys() == keys.keys():
            logger.warning("Translation reply has no source text; %d lines accepted by number only", len(by_number))
            return by_number
        return {}

    # A line split in two can put its second half on the right number: the first half, found
    # under another number, gives it away.
    trusted = {
        index: text
        for index, text in accepted.items()
        if not any(is_source_of(index, copied) for copied in misplaced)
    }
    # The line before a gap may hold the meaning of the missing one as well.
    order = list(keys)
    before_gap = {prev for prev, index in zip(order, order[1:]) if index not in trusted}
    return {index: text for index, text in trusted.items() if index not in before_gap}
