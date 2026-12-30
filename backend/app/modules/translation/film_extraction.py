"""Read the characters of an episode with AI, for the table of its film."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from backend.app.core.database import AsyncSessionLocal
from backend.app.models.market import Market, TranslationGlossaryTerm
from backend.app.modules.translation import film_characters, film_files, glossary_service
from backend.app.modules.translation.film_characters import Character
from backend.app.modules.translation.translation_providers import ToolSpec, TranslationProviderChain
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue

logger = logging.getLogger(__name__)

LINES_PER_PART = 400
CLAIM_RENEW_SECONDS = 60
CLAIM_POLL_SECONDS = 3
PAUSED_MESSAGE = "Đã tạm dừng dịch theo yêu cầu người dùng."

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
                raise TranslationPausedError(PAUSED_MESSAGE)
            part = cues[start : start + LINES_PER_PART]
            text = "\n".join(cue.text for cue in part)
            names = {
                row["source"]: row["target"]
                for row in (*known, *found)
                if film_characters.occurs(row["source"], text)
            }
            terms = {
                term.source_term: term.target_term
                for term in glossary
                if film_characters.occurs(term.source_term, text)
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
                too_long = max(len(source), len(target)) > film_characters.MAX_NAME_LENGTH
                if not source or not target or too_long or source.casefold() in seen:
                    continue
                if not film_characters.occurs(source, text):
                    continue
                seen.add(source.casefold())
                gender = item.get("gender")
                found.append({
                    "source": source,
                    "target": target,
                    "gender": gender if gender in ("male", "female") else "unknown",
                    "address": address[: film_characters.MAX_ADDRESS_LENGTH],
                    "isNew": False,
                })
    return found


@dataclass(slots=True)
class EpisodeNames:
    """What an episode does next: wait for the user, or translate with `block` in its prompt."""

    waiting: bool = False
    block: str = ""
    # Rows this episode added to the table.
    added: int = 0
    # Set when the episode could not be read and goes on with the table as it is.
    problem: str | None = None


async def _glossary_terms(market_id: UUID, source_text: str) -> list[TranslationGlossaryTerm]:
    async with AsyncSessionLocal() as db:
        active = select(TranslationGlossaryTerm).where(TranslationGlossaryTerm.is_active.is_(True))
        terms = (await db.execute(active)).scalars().all()
    return glossary_service.select_terms_for_prompt(terms, source_text, market_id=market_id)


async def _keep_claim(film_id: UUID, market_id: UUID, claim_id: UUID) -> None:
    while True:
        await asyncio.sleep(CLAIM_RENEW_SECONDS)
        try:
            await film_characters.renew_claim(film_id, market_id, claim_id)
        except Exception as exc:  # The next try is well before the claim runs out.
            logger.warning("event=film_claim_not_renewed film_id=%s error=%s", film_id, exc)


async def read_episode(
    *,
    film_id: UUID,
    task_id: UUID,
    market: Market,
    original_text: str,
    cues: Sequence[SrtCue],
    chain: TranslationProviderChain,
    speaker_roles: dict[int, str],
    should_stop: Callable[[], Awaitable[bool]],
) -> EpisodeNames:
    """Make sure the film's table covers this episode, or say that it must wait.

    Raises when the first table cannot be built: there is nothing to translate with yet.
    """
    srt_hash = hashlib.sha256(original_text.encode("utf-8")).hexdigest()[:16]
    source_text = "\n".join(cue.text for cue in cues)

    def ready(table: film_characters.Table, **values: Any) -> EpisodeNames:
        return EpisodeNames(block=film_characters.render_block(table.rows, source_text), **values)

    while True:
        table = await film_characters.load_table(film_id, market.id) or film_characters.Table()
        if table.status == "review":
            return EpisodeNames(waiting=True)
        if table.status == "ready" and table.scanned.get(str(task_id)) == srt_hash:
            return ready(table)
        claim_id = await film_characters.try_claim(film_id, market.id, market.code)
        if claim_id is None:
            if table.status == "none":
                return EpisodeNames(waiting=True)
            if await should_stop():
                raise TranslationPausedError(PAUSED_MESSAGE)
            await asyncio.sleep(CLAIM_POLL_SECONDS)
            continue

        keeper = asyncio.create_task(_keep_claim(film_id, market.id, claim_id))
        try:
            fresh = await film_characters.load_table(film_id, market.id) or table
            if (fresh.status, fresh.version) != (table.status, table.version):
                continue  # Somebody finished between the two looks: decide again.
            try:
                found = await extract_characters(
                    cues,
                    target_language=market.target_language,
                    known=table.rows,
                    glossary=await _glossary_terms(market.id, source_text),
                    chain=chain,
                    speaker_roles=speaker_roles,
                    should_stop=should_stop,
                )
            except TranslationPausedError:
                raise
            except Exception as exc:
                if table.status == "none":
                    raise
                logger.warning("event=film_episode_not_read task_id=%s error=%s", task_id, exc)
                return ready(table, problem=str(exc))
            changed = await film_characters.add_found(
                film_id, market.id, market.code, found, task_id=task_id, srt_hash=srt_hash
            )
        finally:
            keeper.cancel()
            with suppress(asyncio.CancelledError):
                await keeper
            await film_characters.release_claim(film_id, market.id, claim_id)
        await film_files.write_film_copies(film_id, market.id)
        added = len(changed.rows) - len(table.rows)
        if changed.status == "review":
            return EpisodeNames(waiting=True, added=added)
        return ready(changed, added=added)
