"""Read an SRT file uploaded by a user: encoding, timestamp variants and numbering."""

import codecs
import re

from backend.app.shared.srt_utils import SrtCue

_TIMING_LINE_RE = re.compile(
    r"^[ \t]*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})[ \t]*-->[ \t]*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})[^\r\n]*",
    re.MULTILINE,
)


class SrtUploadError(ValueError):
    """The uploaded file cannot be used; the message is shown to the user."""


def _decode(raw: bytes) -> str:
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    text = raw.decode("utf-8-sig", errors="replace")
    broken = text.count("\ufffd")
    # A few broken bytes are damage in a UTF-8 file; another encoding breaks nearly every letter.
    if broken * 10 <= sum(ch > "\x7f" for ch in text) or broken * 1000 <= len(text):
        return text
    try:
        return raw.decode("gb18030")
    except UnicodeDecodeError:
        raise SrtUploadError("Không đọc được chữ trong file. Hãy lưu lại file ở dạng UTF-8.") from None


def _timestamp(hours: str, minutes: str, seconds: str, fraction: str) -> str:
    return f"{hours.zfill(2)}:{minutes}:{seconds},{fraction.ljust(3, '0')}"


def read_uploaded_srt(raw: bytes) -> list[SrtCue]:
    """Cues numbered from 1: translations are matched by number, so duplicates would mix lines.

    Text runs from one timing line to the next. Blank lines cannot be trusted as separators:
    after an empty cue they would pull the next cue into this one.
    """
    text = _decode(raw).replace("\r\n", "\n").replace("\r", "\n")
    timings = list(_TIMING_LINE_RE.finditer(text))
    numbered = bool(timings) and text[: timings[0].start()].strip().isdigit()
    cues: list[SrtCue] = []
    for position, match in enumerate(timings):
        is_last = position + 1 == len(timings)
        block = text[match.end() : None if is_last else timings[position + 1].start()]
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if numbered and not is_last and lines and lines[-1].isdigit():
            lines.pop()
        if lines:
            start, end = _timestamp(*match.groups()[:4]), _timestamp(*match.groups()[4:])
            cues.append(SrtCue(len(cues) + 1, start, end, " ".join(lines)))
    if not cues:
        raise SrtUploadError("File không có dòng phụ đề hợp lệ.")
    return cues
