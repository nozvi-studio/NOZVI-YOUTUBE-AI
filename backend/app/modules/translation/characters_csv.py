"""The character table of one subtitle file and one market, as a CSV file people edit in Excel.

It lies next to the subtitles as `<name>.<MARKET>.csv` and is the only copy of the table.
"""

from collections.abc import Sequence
import codecs
import csv
import io
import os
from pathlib import Path
import re
import unicodedata

MAX_ROWS = 300
MAX_FILE_BYTES = 1024 * 1024
HEADER = ("Tên gốc", "Tên dịch", "Giới tính", "Xưng hô")
_GENDERS = {"male": "Nam", "female": "Nữ", "unknown": "Chưa rõ"}
_GENDER_KEYS = {label.casefold(): key for key, label in _GENDERS.items()}
# Excel runs a cell that starts with one of these. The quote itself is marked too, so that a
# name that really starts with one is read back unchanged.
_MARKED = ("=", "+", "-", "@", "'")

_SAVE_AS = "Trong Excel, hãy lưu file bằng kiểu CSV UTF-8 rồi thử lại."


class CsvError(ValueError):
    """The file cannot be used; the message is for the user."""


def render_table(rows: Sequence[dict[str, str]]) -> bytes:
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


def parse_table(data: bytes) -> list[dict[str, str]]:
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

    rows: list[dict[str, str]] = []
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
        })
    if len(rows) > MAX_ROWS:
        raise CsvError(f"Mỗi bảng có tối đa {MAX_ROWS} dòng.")
    return rows


def write_table(path: Path, rows: Sequence[dict[str, str]]) -> None:
    temporary = path.with_suffix(".csv.tmp")
    try:
        temporary.write_bytes(render_table(rows))
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def rename_tables(folder: Path, old_stem: str, new_stem: str) -> None:
    """Keep the tables with their video when it gets another name."""
    for path in folder.glob("*.csv"):
        code = path.name[len(old_stem) + 1 : -len(".csv")]
        if path.name == f"{old_stem}.{code}.csv" and re.fullmatch(r"[A-Z0-9_-]+", code):
            path.replace(path.with_name(f"{new_stem}.{code}.csv"))
