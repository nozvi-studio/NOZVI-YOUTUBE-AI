"""Shared SRT cue parsing, timestamp conversion, and rendering utilities."""

from dataclasses import dataclass
import re

_SRT_BLOCK_RE = re.compile(
    r"(\d+)\s*\r?\n"
    r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\s*\r?\n"
    r"(.*?)(?=\r?\n\r?\n|\Z)",
    re.DOTALL,
)
_TS_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3})$")


@dataclass(frozen=True)
class SrtCue:
    index: int
    start: str
    end: str
    text: str

    @property
    def timing(self) -> str:
        return f"{self.start} --> {self.end}"


def _ts_to_ms(ts: str) -> int:
    match = _TS_RE.match(ts.strip())
    if not match:
        return 0
    h, m, s, ms = (int(g) for g in match.groups())
    return (((h * 60 + m) * 60) + s) * 1000 + ms


def _ms_to_ts(ms: int) -> str:
    clamped = max(0, int(ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt_cues(srt_text: str) -> list[SrtCue]:
    """Parse standard SRT text into ordered cue records."""
    cues: list[SrtCue] = []
    for match in _SRT_BLOCK_RE.finditer((srt_text or "").strip()):
        idx = int(match.group(1))
        start = match.group(2).strip()
        end = match.group(3).strip()
        text = " ".join(
            line.strip() for line in match.group(4).splitlines() if line.strip()
        ).strip()
        if text:
            cues.append(SrtCue(index=idx, start=start, end=end, text=text))
    return cues


def render_srt_cues(cues: list[SrtCue]) -> str:
    """Render cue records back into standard SRT text with sequential 1-based numbering."""
    blocks = [
        f"{pos}\n{cue.start} --> {cue.end}\n{cue.text}\n"
        for pos, cue in enumerate(cues, start=1)
        if cue.text.strip()
    ]
    if not blocks:
        return ""
    return "\n".join(blocks)
