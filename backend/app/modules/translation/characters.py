"""Names and forms of address that stay the same through one subtitle file.

AI reads the whole file once per market before it is translated in independent batches. The
result is kept next to the subtitles (`characters_csv`), where the user can correct it.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market, TranslationGlossaryTerm
from backend.app.modules.translation import characters_csv, glossary_service
from backend.app.modules.translation.translation_providers import ToolSpec, TranslationProviderChain
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue

logger = logging.getLogger(__name__)

_GENDER_TEXT = {"male": "nam", "female": "nữ"}

# {"source", "target", "gender": "male" | "female" | "unknown", "address"}
Character = dict[str, str]

LINES_PER_PART = 400
MAX_NAME_LENGTH = 120
MAX_ADDRESS_LENGTH = 300
_PAUSED_MESSAGE = "Đã tạm dừng dịch theo yêu cầu người dùng."

CHARACTER_TOOL = ToolSpec(
    name="submit_characters",
    description="Nộp danh sách nhân vật, môn phái, địa danh và chức vị có tên trong các câu thoại.",
    parameters={
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string", "description": "Tên chép đúng như trong phụ đề gốc."},
                        "target": {"type": "string", "description": "Tên trong ngôn ngữ đích."},
                        "gender": {"type": "string", "enum": ["male", "female", "unknown"]},
                        "address": {
                            "type": "string",
                            "description": "Một câu ngắn: gọi ai là gì, xưng là gì, bằng ngôn ngữ đích.",
                        },
                    },
                    "required": ["source", "target", "gender", "address"],
                },
            }
        },
        "required": ["items"],
    },
)

_SYSTEM_PROMPT = """Bạn lập bảng nhân vật cho người dịch phụ đề phim sang {language}.
Đọc các câu thoại và liệt kê nhân vật, môn phái, địa danh, chức vị có tên riêng và thật sự xuất hiện trong câu thoại.

- source: chép đúng từng chữ như trong phụ đề gốc. Một người có nhiều cách gọi thì mỗi cách gọi một dòng.
- target: tên trong {language}, theo cách người bản ngữ quen viết tên Trung Quốc.
- gender: male hoặc female khi câu thoại hoặc nhãn [Nam], [Nữ] đầu câu cho thấy rõ. Nhãn là giới tính của người nói, không phải của người được nhắc tới. Không rõ, hoặc không phải người, thì unknown.
- address: một câu ngắn về cách gọi và cách xưng trong {language}. Câu thoại không cho thấy thì để trống.

Không đoán. Không thêm tên không có trong câu thoại. Tên đã có trong bảng thì không nộp lại. Không có tên nào mới thì nộp danh sách rỗng."""


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


async def extract_characters(
    cues: Sequence[SrtCue],
    *,
    target_language: str,
    known: Sequence[Character],
    glossary: Sequence[Any],
    chain: TranslationProviderChain,
    speaker_roles: dict[int, str],
    should_stop: Callable[[], Awaitable[bool]],
) -> list[Character]:
    """The named characters of these cues that are not in `known`.

    Parts are read one after another, so that each one sees the names the earlier ones chose.
    """
    fixed = {term.source_term.casefold(): term.target_term for term in glossary}
    seen = {row["source"].casefold() for row in known}
    found: list[Character] = []
    system_prompt = _SYSTEM_PROMPT.format(language=target_language)
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
        for start in range(0, len(cues), LINES_PER_PART):
            if await should_stop():
                raise TranslationPausedError(_PAUSED_MESSAGE)
            part = cues[start : start + LINES_PER_PART]
            text = "\n".join(cue.text for cue in part)
            names = {
                row["source"]: row["target"]
                for row in (*known, *found)
                if occurs(row["source"], text)
            }
            terms = {
                term.source_term: term.target_term
                for term in glossary
                if occurs(term.source_term, text)
            }
            lines = "\n".join(
                f"[{role}] {cue.text}" if (role := speaker_roles.get(cue.index)) else cue.text for cue in part
            )
            items, *_usage = await chain.call(
                client,
                system_prompt=system_prompt,
                user_payload=(
                    f"Bảng đã có: {json.dumps(names, ensure_ascii=False)}\n"
                    f"Thuật ngữ bắt buộc: {json.dumps(terms, ensure_ascii=False)}\n\n"
                    f"Câu thoại:\n{lines}"
                ),
                tool=CHARACTER_TOOL,
            )
            for item in items:
                source, address = _clean(item.get("source")), _clean(item.get("address"))
                target = fixed.get(source.casefold()) or _clean(item.get("target"))
                too_long = max(len(source), len(target)) > MAX_NAME_LENGTH
                if not source or not target or too_long or source.casefold() in seen:
                    continue
                if not occurs(source, text):
                    continue
                seen.add(source.casefold())
                gender = item.get("gender")
                found.append({
                    "source": source,
                    "target": target,
                    "gender": gender if gender in ("male", "female") else "unknown",
                    "address": address[: MAX_ADDRESS_LENGTH],
                })
    return found


def occurs(name: str, source_text: str) -> bool:
    """Whether the name is in the subtitles, by the same rule as the glossary."""
    term = SimpleNamespace(source_term=name, case_sensitive=False)
    return glossary_service._term_occurs(term, source_text, source_text.casefold())


def render_block(rows: Sequence[Character], source_text: str) -> str:
    """The rows these subtitles need, as prompt text; empty when they need none."""
    lines = []
    for row in rows:
        if not occurs(row["source"], source_text):
            continue
        details = [_GENDER_TEXT.get(row["gender"], ""), f"xưng hô: {row['address']}" if row["address"] else ""]
        note = "; ".join(part for part in details if part)
        lines.append(f'- "{row["source"]}" => "{row["target"]}"' + (f" ({note})" if note else ""))
    if not lines:
        return ""
    return "\n".join([
        "",
        "BẢNG NHÂN VẬT CỦA PHIM:",
        "Luôn dịch tên bên trái đúng bằng tên bên phải và giữ cách xưng hô đã ghi. "
        "Nếu trái với BẢNG THUẬT NGỮ BẮT BUỘC thì theo bảng thuật ngữ.",
        *lines,
    ])


async def glossary_terms(market_id: UUID, source_text: str) -> list[TranslationGlossaryTerm]:
    async with AsyncSessionLocal() as db:
        active = select(TranslationGlossaryTerm).where(TranslationGlossaryTerm.is_active.is_(True))
        terms = (await db.execute(active)).scalars().all()
    return glossary_service.select_terms_for_prompt(terms, source_text, market_id=market_id)


@dataclass(slots=True)
class CharacterPrompt:
    """Prompt text for one translation, empty when the file names nobody."""

    block: str
    # Set when the table could not be read or saved; the file is translated all the same.
    problem: str | None = None


async def prepare_characters(
    table_path: Path,
    subtitle_path: Path,
    *,
    market: Market,
    cues: Sequence[SrtCue],
    chain: TranslationProviderChain,
    speaker_roles: dict[int, str],
    should_stop: Callable[[], bool],
) -> CharacterPrompt:
    """The table of this file, read by AI unless a table newer than the subtitles is there.

    Rows that are already in the table are never changed. Raises only for a stop and for a
    table that the user has to repair, so that nothing they wrote is ignored or overwritten.
    """
    source_text = "\n".join(cue.text for cue in cues)
    rows: list[Character] = []
    if table_path.is_file():
        try:
            saved = characters_csv.parse_table(table_path.read_bytes())
        except characters_csv.CsvError as exc:
            raise RuntimeError(
                f"Không dùng được bảng nhân vật {table_path.name}: {exc} Hoặc xóa file này để app lập lại."
            ) from exc
        rows = [row for row in saved if row["source"] and row["target"]]
        if table_path.stat().st_mtime_ns >= subtitle_path.stat().st_mtime_ns:
            return CharacterPrompt(render_block(rows, source_text))

    async def stopped() -> bool:
        return should_stop()

    problem = None
    try:
        found = await extract_characters(
            cues,
            target_language=market.target_language,
            known=rows,
            glossary=await glossary_terms(market.id, source_text),
            chain=chain,
            speaker_roles=speaker_roles,
            should_stop=stopped,
        )
        rows = [*rows, *found][: characters_csv.MAX_ROWS]
        if rows:
            characters_csv.write_table(table_path, rows)
    except TranslationPausedError:
        raise
    except Exception as exc:
        logger.warning("event=characters_not_ready file=%s error=%s", table_path.name, exc)
        problem = str(exc)[:300] or type(exc).__name__
    return CharacterPrompt(render_block(rows, source_text), problem)
