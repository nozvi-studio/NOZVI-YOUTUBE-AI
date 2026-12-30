"""The CSV copy of a character table, next to the subtitles of every episode of the film.

The table in the local database is the only one in use. A copy is for reading in Excel and
for moving to another machine; it counts again only when the user imports it.
"""

from collections.abc import Iterable, Sequence
import asyncio
import codecs
import csv
import io
import logging
import os
from pathlib import Path
import re
import unicodedata
from uuid import UUID, uuid4

from sqlalchemy import select

from backend.app.core import local_db
from backend.app.models.transvoice import DubTask
from backend.app.modules.pipeline import transvoice_service
from backend.app.modules.translation import film_characters
from backend.app.modules.translation.film_characters import Character
from backend.app.shared import media_processor

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 1024 * 1024
HEADER = ("Tên gốc", "Tên dịch", "Giới tính", "Xưng hô")
_GENDERS = {"male": "Nam", "female": "Nữ", "unknown": "Chưa rõ"}
_GENDER_KEYS = {label.casefold(): key for key, label in _GENDERS.items()}
# Excel runs a cell that starts with one of these. The quote itself is marked too, so that a
# name that really starts with one is read back unchanged.
_MARKED = ("=", "+", "-", "@", "'")

_SAVE_AS = "Trong Excel, hãy lưu file bằng kiểu CSV UTF-8 rồi nhập lại."


class CsvError(ValueError):
    """The file cannot be used; the message is for the user."""


def render_copy(rows: Sequence[Character]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for row in rows:
        cells = (row["source"], row["target"], _GENDERS[row["gender"]], row["address"])
        writer.writerow([f"'{cell}" if cell.startswith(_MARKED) else cell for cell in cells])
    # The mark tells Excel that this is UTF-8.
    return codecs.BOM_UTF8 + out.getvalue().encode("utf-8")


def _decode(data: bytes) -> str:
    is_utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        text = data.decode("utf-16" if is_utf16 else "utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvError(f"Không đọc được chữ trong file. {_SAVE_AS}") from exc
    if "\0" in text:
        raise CsvError(f"Đây không phải file CSV. {_SAVE_AS}")
    return text


def _is_header(cells: list[str]) -> bool:
    wanted = [name.casefold() for name in HEADER]
    return [unicodedata.normalize("NFC", cell).strip().casefold() for cell in cells[: len(HEADER)]] == wanted


def _cell(cells: list[str], index: int) -> str:
    value = cells[index].strip() if index < len(cells) else ""
    return value[1:] if value.startswith("'") and value[1:].startswith(_MARKED) else value


def parse_copy(data: bytes) -> list[Character]:
    """The rows of a file made by this app and possibly saved again by Excel."""
    if len(data) > MAX_FILE_BYTES:
        raise CsvError("File lớn hơn 1 MB.")
    text = _decode(data)
    for delimiter in (",", ";", "\t"):
        try:
            lines = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except csv.Error:
            continue
        if lines and _is_header(lines[0]):
            break
    else:
        raise CsvError(f"Dòng đầu của file phải có các cột: {', '.join(HEADER)}.")

    rows: list[Character] = []
    for cells in lines[1:]:
        source, target = _cell(cells, 0), _cell(cells, 1)
        if not source and not target:
            continue
        # What is left of Chinese after saving with another encoding.
        if source and not source.strip("? "):
            raise CsvError(f"Tên gốc trong file đã bị mất chữ. {_SAVE_AS}")
        rows.append({
            "source": source,
            "target": target,
            "gender": _GENDER_KEYS.get(unicodedata.normalize("NFC", _cell(cells, 2)).casefold(), "unknown"),
            "address": _cell(cells, 3),
            "isNew": False,
        })
    if len(rows) > film_characters.MAX_ROWS:
        raise CsvError(f"Mỗi bảng có tối đa {film_characters.MAX_ROWS} dòng.")
    return rows


def _copy_path(task: DubTask, market_code: str) -> Path:
    stem = media_processor.sanitize_output_basename(task.file_name)
    code = re.sub(r"[^A-Z0-9_-]+", "", market_code.upper()) or "TRANS"
    return transvoice_service.video_dir(task) / f"{stem}.{code}.csv"


def rename_copies(folder: Path, old_stem: str, new_stem: str) -> None:
    """Keep the copies with their video when it gets another name."""
    for path in folder.glob("*.csv"):
        code = path.name[len(old_stem) + 1 : -len(".csv")]
        if path.name == f"{old_stem}.{code}.csv" and re.fullmatch(r"[A-Z0-9_-]+", code):
            path.replace(path.with_name(f"{new_stem}.{code}.csv"))


def write_copies(tasks: Iterable[DubTask], market_code: str, rows: Sequence[Character]) -> list[str]:
    """Write the table into the folder of every episode; returns the files that stayed old."""
    data = render_copy(rows)
    failed = []
    for task in tasks:
        path = _copy_path(task, market_code)
        if not path.parent.is_dir():
            continue
        temporary = path.with_name(f"{path.name}.{uuid4().hex[:8]}.part")
        try:
            if path.is_file() and path.read_bytes() == data:
                continue
            temporary.write_bytes(data)
            os.replace(temporary, path)
        except OSError as exc:  # Excel keeps the file it shows locked.
            logger.warning("event=film_copy_not_written file=%s error=%s", path.name, type(exc).__name__)
            temporary.unlink(missing_ok=True)
            failed.append(path.name)
    return failed


async def write_film_copies(film_id: UUID, market_id: UUID) -> list[str]:
    """Bring the copies of one table up to date. Never raises: the table itself is saved."""
    try:
        table = await film_characters.load_table(film_id, market_id)
        if table is None or table.version == 0:
            return []
        async with local_db.LocalAsyncSessionLocal() as db:
            episodes = (await db.execute(select(DubTask).where(DubTask.film_id == film_id))).scalars().all()
        market = str(market_id)
        used = [
            task
            for task in episodes
            if market in (task.target_market_ids or [])
            or market in (task.market_translations or {})
            or str(task.target_market_id) == market
        ]
        return await asyncio.to_thread(write_copies, used, table.market_code, table.rows)
    except Exception as exc:
        logger.warning("event=film_copies_skipped film_id=%s error=%s", film_id, exc)
        return []
