"""Subtitle cues (Narration draft / SRT) and ASS subtitle file generation for burn-in."""

from __future__ import annotations

from pathlib import Path
import re

from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.modules.render import render_fonts
from backend.app.modules.translation import srt_translator
from backend.app.modules.render.render_config import (
    normalize_subtitle_config,
    resolve_output_dimensions,
    subtitle_band_on_output,
)
from backend.app.modules.render.render_paths import _data_dir


_SRT_TIME_RANGE_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg libass `ass='...'` filter on Windows & POSIX."""
    normalized = str(path.resolve()).replace("\\", "/")
    escaped = (
        normalized.replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
        .replace(";", r"\;")
        .replace(",", r"\,")
    )
    return escaped


def _format_ass_timestamp(ms: int) -> str:
    clamped = max(0, int(ms))
    total_cs = clamped // 10
    cs = total_cs % 100
    total_sec = total_cs // 100
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour}:{minute:02d}:{sec:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    cleaned = cleaned.replace("{", "(").replace("}", ")")
    return cleaned.replace("\n", r"\N")


def _parse_srt_to_cues(srt_text: str) -> list[tuple[int, int, str]]:
    cues: list[tuple[int, int, str]] = []
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.lstrip("\ufeff").strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        time_idx = 1 if _SRT_TIME_RANGE_RE.search(lines[1]) else (0 if _SRT_TIME_RANGE_RE.search(lines[0]) else -1)
        if time_idx < 0:
            continue
        m = _SRT_TIME_RANGE_RE.search(lines[time_idx])
        if not m:
            continue
        sh, sm, ss, sms, eh, em, es, ems = m.groups()
        start_ms = ((int(sh) * 3600 + int(sm) * 60 + int(ss)) * 1000) + int(sms.ljust(3, "0"))
        end_ms = ((int(eh) * 3600 + int(em) * 60 + int(es)) * 1000) + int(ems.ljust(3, "0"))
        text = "\n".join(lines[time_idx + 1 :]).strip()
        if text and end_ms > start_ms:
            cues.append((start_ms, end_ms, text))
    return cues


def collect_subtitle_cues(
    task: DubTask,
    market: Market,
    narration: Narration | None,
) -> list[tuple[int, int, str]]:
    """Collect synced subtitle cues: prefer Step 3 Narration.draft lines, fallback to Step 2 SRT."""
    if narration is not None and isinstance(narration.draft, dict):
        raw_lines = narration.draft.get("lines")
        if isinstance(raw_lines, list):
            cues: list[tuple[int, int, str]] = []
            for item in raw_lines:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                try:
                    start_ms = int(item.get("start", 0))
                    end_ms = int(item.get("end", 0))
                except (TypeError, ValueError):
                    continue
                if text and end_ms > start_ms:
                    cues.append((start_ms, end_ms, text))
            if cues:
                cues.sort(key=lambda c: c[0])
                return cues

    srt_path = srt_translator.resolve_translated_srt_for_market(
        _data_dir(),
        task,
        market.code,
    )
    if srt_path and srt_path.is_file():
        return _parse_srt_to_cues(srt_path.read_text(encoding="utf-8", errors="replace"))
    return []


def write_ass_subtitle_file(
    cues: list[tuple[int, int, str]],
    ass_path: Path,
    *,
    video_width: int,
    video_height: int,
    subtitle_config: dict[str, object],
    market_code: str | None = None,
    target_language: str | None = None,
    font_name: str | None = None,
    start_offset_ms: int = 0,
) -> Path:
    """Generate a resolution-aware ASS subtitle file positioned over the masked band."""
    cfg = normalize_subtitle_config(subtitle_config)
    w, h = resolve_output_dimensions(video_width, video_height, str(cfg["aspectPreset"]))
    w = max(320, int(w))
    h = max(240, int(h))
    font_size = int(cfg["fontSize"]) or max(22, int(round(h * 0.042)))
    margin_lr = max(24, int(round(w * 0.05)))
    margin_bottom_pct, mask_height_pct = subtitle_band_on_output(cfg, video_width, video_height)
    # Place text comfortably inside the lower-middle of the blurred/masked subtitle band
    margin_v = max(12, int(round(h * (margin_bottom_pct + mask_height_pct * 0.18) / 100.0)))
    outline_px = round(max(1.8, font_size * 0.065), 1)
    effective_font_override = (
        (font_name.strip() if isinstance(font_name, str) and font_name.strip() else None)
        or (str(cfg.get("fontName")).strip() if cfg.get("fontName") else None)
    )
    resolved_font = render_fonts.resolve_font_for_market(
        market_code=market_code,
        target_language=target_language,
        font_override=effective_font_override,
    )
    speed = float(cfg["videoSpeed"])
    offset_ms = max(0, int(start_offset_ms))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{resolved_font},{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,{outline_px},1.0,2,{margin_lr},{margin_lr},{margin_v},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events: list[str] = []
    for start_ms, end_ms, text in cues:
        adj_start = start_ms - offset_ms
        adj_end = end_ms - offset_ms
        if adj_end <= 0:
            continue
        adj_start = max(0, adj_start)
        if abs(speed - 1.0) >= 0.005:
            adj_start = int(round(adj_start / speed))
            adj_end = int(round(adj_end / speed))
        if adj_end <= adj_start:
            continue
        events.append(
            f"Dialogue: 0,{_format_ass_timestamp(adj_start)},{_format_ass_timestamp(adj_end)},"
            f"Default,,0,0,0,,{_escape_ass_text(text)}"
        )
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    return ass_path


def _ass_filter_for(ass_path: Path, fonts_dir: Path | None) -> str:
    escaped_ass = escape_ffmpeg_filter_path(ass_path)
    return (
        f"ass='{escaped_ass}':fontsdir='{escape_ffmpeg_filter_path(fonts_dir)}'"
        if fonts_dir is not None
        else f"ass='{escaped_ass}'"
    )
