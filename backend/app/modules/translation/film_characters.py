"""The character table of a film: storage, the right to build it, and its prompt block.

The media worker and the API process both translate, so everything that decides who builds a
table lives in SQLite, never in memory.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import local_db
from backend.app.models.film import Film, FilmCharacters
from backend.app.modules.translation import glossary_service

# {"source", "target", "gender": "male" | "female" | "unknown", "address", "isNew"}
Character = dict[str, Any]

# True: the first table of a film waits for the user's approval before anything is translated with
# it. False: it is used as the AI wrote it, and the user corrects it at any time.
REVIEW_FIRST_TABLE = False

MAX_ROWS = 300
MAX_NAME_LENGTH = 120
MAX_ADDRESS_LENGTH = 300
# The builder renews it every minute; it only runs out when that process died.
CLAIM_SECONDS = 300

_GENDER_TEXT = {"male": "nam", "female": "nữ"}


class TableChanged(RuntimeError):
    """The table was changed after the caller read it."""


class FilmNameTaken(RuntimeError):
    """Another film already has this name."""


@dataclass(slots=True)
class Table:
    status: str = "none"
    rows: list[Character] = field(default_factory=list)
    version: int = 0
    scanned: dict[str, str] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    claimed: bool = False
    market_code: str = ""


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


async def list_films(db: AsyncSession) -> list[Film]:
    films = (await db.execute(select(Film))).scalars().all()
    return sorted(films, key=lambda film: film.name_key)


async def create_film(db: AsyncSession, name: str) -> Film:
    """The film with this name, made when it does not exist yet."""
    key = _name_key(name)
    by_name = select(Film).where(Film.name_key == key)
    film = (await db.execute(by_name)).scalar_one_or_none()
    if film is None:
        film = Film(id=uuid4(), name=" ".join(name.split()), name_key=key)
        db.add(film)
        try:
            await db.commit()
        except IntegrityError:  # Made at the same moment by another request.
            await db.rollback()
            film = (await db.execute(by_name)).scalar_one()
    return film


async def rename_film(db: AsyncSession, film_id: UUID, name: str) -> Film | None:
    film = await db.get(Film, film_id)
    if film is None:
        return None
    film.name, film.name_key = " ".join(name.split()), _name_key(name)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise FilmNameTaken from exc
    return film


def _this(film_id: UUID, market_id: UUID) -> tuple:
    return FilmCharacters.film_id == film_id, FilmCharacters.market_id == market_id


async def load_table(film_id: UUID, market_id: UUID) -> Table | None:
    async with local_db.LocalAsyncSessionLocal() as db:
        row = (await db.execute(select(FilmCharacters).where(*_this(film_id, market_id)))).scalar_one_or_none()
    if row is None:
        return None
    return Table(
        status=row.status,
        rows=list(row.characters or []),
        version=row.version,
        scanned=dict(row.scanned or {}),
        removed=list(row.removed or []),
        claimed=row.claim_id is not None and row.claim_until > time.time(),
        market_code=row.market_code,
    )


async def _ensure_row(db: AsyncSession, film_id: UUID, market_id: UUID, market_code: str) -> None:
    values = {"film_id": film_id, "market_id": market_id, "market_code": market_code}
    await db.execute(local_db.build_insert_ignore_stmt(db, FilmCharacters, values=values))


async def try_claim(film_id: UUID, market_id: UUID, market_code: str) -> UUID | None:
    """Take the right to read an episode for this table. One statement, so only one caller wins."""
    claim_id, now = uuid4(), time.time()
    async with local_db.LocalAsyncSessionLocal() as db:
        await _ensure_row(db, film_id, market_id, market_code)
        result = await db.execute(
            update(FilmCharacters)
            .where(
                *_this(film_id, market_id),
                or_(FilmCharacters.claim_id.is_(None), FilmCharacters.claim_until <= now),
            )
            .values(claim_id=claim_id, claim_until=now + CLAIM_SECONDS)
        )
        await db.commit()
    return claim_id if result.rowcount == 1 else None


async def _set_claim(film_id: UUID, market_id: UUID, held: UUID, **values: Any) -> bool:
    async with local_db.LocalAsyncSessionLocal() as db:
        result = await db.execute(
            update(FilmCharacters)
            .where(*_this(film_id, market_id), FilmCharacters.claim_id == held)
            .values(**values)
        )
        await db.commit()
    return result.rowcount == 1


async def renew_claim(film_id: UUID, market_id: UUID, claim_id: UUID) -> bool:
    return await _set_claim(film_id, market_id, claim_id, claim_until=time.time() + CLAIM_SECONDS)


async def release_claim(film_id: UUID, market_id: UUID, claim_id: UUID) -> None:
    await _set_claim(film_id, market_id, claim_id, claim_id=None, claim_until=0.0)


async def _replace(film_id: UUID, market_id: UUID, market_code: str, old: Table, new: Table) -> bool:
    """Write `new` unless somebody changed the table since `old` was read."""
    async with local_db.LocalAsyncSessionLocal() as db:
        await _ensure_row(db, film_id, market_id, market_code)
        result = await db.execute(
            update(FilmCharacters)
            .where(*_this(film_id, market_id), FilmCharacters.version == old.version)
            .values(
                market_code=market_code,
                status=new.status,
                characters=new.rows,
                removed=new.removed,
                scanned=new.scanned,
                version=new.version,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()
    return result.rowcount == 1


async def save_table(
    film_id: UUID, market_id: UUID, market_code: str, rows: Sequence[Character], version: int, *, approve: bool
) -> Table:
    """Store what the user sees on the screen. Raises `TableChanged` when that is outdated."""
    old = await load_table(film_id, market_id) or Table()
    if old.version != version:
        raise TableChanged
    kept = {row["source"].casefold() for row in rows}
    gone = [row["source"] for row in old.rows] + old.removed
    new = Table(
        status="ready" if approve or old.status == "none" else old.status,
        rows=[{**row, "isNew": False} for row in rows],
        version=version + 1,
        scanned=old.scanned,
        removed=list({name.casefold(): name for name in gone if name.casefold() not in kept}.values()),
        claimed=old.claimed,
        market_code=market_code,
    )
    if not await _replace(film_id, market_id, market_code, old, new):
        raise TableChanged
    return new


async def add_found(
    film_id: UUID, market_id: UUID, market_code: str, found: Sequence[Character], *, task_id: UUID, srt_hash: str
) -> Table:
    """Add the characters of one episode. Rows that are already there are never touched."""
    while True:
        old = await load_table(film_id, market_id) or Table()
        known = {name.casefold() for name in (*(row["source"] for row in old.rows), *old.removed)}
        rows = list(old.rows)
        for row in found:
            key = row["source"].casefold()
            if key not in known and len(rows) < MAX_ROWS:
                known.add(key)
                rows.append({**row, "isNew": old.status == "ready"})
        status = old.status
        if status == "none":
            status = "review" if rows and REVIEW_FIRST_TABLE else "ready"
        new = Table(
            status=status,
            rows=rows,
            version=old.version + 1,
            scanned={**old.scanned, str(task_id): srt_hash},
            removed=old.removed,
            claimed=old.claimed,
            market_code=market_code,
        )
        if await _replace(film_id, market_id, market_code, old, new):
            return new


def occurs(name: str, source_text: str) -> bool:
    """Whether the name is in the subtitles, by the same rule as the glossary."""
    term = SimpleNamespace(source_term=name, case_sensitive=False)
    return glossary_service._term_occurs(term, source_text, source_text.casefold())


def render_block(rows: Sequence[Character], source_text: str) -> str:
    """The rows this episode needs, as prompt text; empty when it needs none."""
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
