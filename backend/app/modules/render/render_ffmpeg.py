"""FFmpeg render/remux command building and execution with encoder fallback."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
import logging
import os
from pathlib import Path
import re
from uuid import uuid4

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.shared import hardware_policy
from backend.app.modules.render import render_fonts
from backend.app.modules.render.render_config import (
    ASPECT_PRESET_DIMENSIONS,
    dialogue_gain_linear,
    normalize_subtitle_config,
)
from backend.app.modules.render.render_encoders import (
    _hwaccel_decode_args,
    _video_encoder_args,
    detect_video_encoder,
)
from backend.app.modules.render.render_errors import RenderError
from backend.app.modules.render.render_filters import build_audio_filter, build_video_filter
from backend.app.modules.render.render_subtitles import _ass_filter_for

logger = logging.getLogger(__name__)


_OUT_TIME_US_RE = re.compile(r"out_time_us=(\d+)")


def build_remux_command(
    video_path: Path,
    dubbed_audio_path: Path,
    instrumental_path: Path,
    output_path: Path,
    *,
    sfx_path: Path | None = None,
    voice_volume: float | None = None,
    bg_volume: float | None = None,
    sfx_volume: float | None = None,
    ffmpeg_threads: int = 2,
    subtitle_ass_path: Path | None = None,
    subtitle_config: dict[str, object] | None = None,
    video_width: int = 1920,
    video_height: int = 1080,
    video_encoder: str = "libx264",
    use_hwaccel_decode: bool = False,
    fonts_dir: Path | None = None,
    dialogue_path: Path | None = None,
    dialogue_from_residual: bool = False,
) -> list[str]:
    """Build FFmpeg render command mixing 2-stem or 3-stem audio (+ optional original dialogue),
    optional speed, hardsub mask, aspect preset/fit, and ASS burn-in."""
    cfg = normalize_subtitle_config(subtitle_config)
    v_vol = max(0.0, float(voice_volume if voice_volume is not None else cfg["voiceGain"]))
    bg_vol = max(0.0, float(bg_volume if bg_volume is not None else cfg["musicGain"]))
    sfx_vol = max(0.0, float(sfx_volume if sfx_volume is not None else cfg["sfxGain"]))
    video_speed = float(cfg["videoSpeed"])
    has_speed = abs(video_speed - 1.0) >= 0.005
    has_aspect = str(cfg["aspectPreset"]) in ASPECT_PRESET_DIMENSIONS
    burn_subtitles = subtitle_ass_path is not None and bool(cfg["enabled"])
    needs_video_reencode = burn_subtitles or has_speed or has_aspect

    dialogue_gain = dialogue_gain_linear(cfg.get("originalDialogueGainDb"))
    dialogue_index = 4 if sfx_path is not None else 3
    if dialogue_gain is not None and dialogue_path is not None:
        dialogue_mode: str | None = "input"
    elif dialogue_gain is not None and dialogue_from_residual:
        dialogue_mode = "residual"
    else:
        dialogue_mode = None
    audio_filter = build_audio_filter(
        voice_volume=v_vol,
        bg_volume=bg_vol,
        sfx_volume=sfx_vol if sfx_path is not None else None,
        dialogue_mode=dialogue_mode,
        dialogue_input_index=dialogue_index,
        dialogue_gain=dialogue_gain,
        atempo=video_speed if has_speed else None,
        music_duck_gain=cfg["musicDuckGain"],
    )

    if needs_video_reencode:
        ass_filter = None
        if burn_subtitles:
            assert subtitle_ass_path is not None
            resolved_fonts_dir = fonts_dir if fonts_dir is not None else render_fonts.resolve_fonts_dir()
            ass_filter = _ass_filter_for(subtitle_ass_path, resolved_fonts_dir)
        video_filter = build_video_filter(
            cfg,
            source_width=video_width,
            source_height=video_height,
            ass_filter=ass_filter,
        )
        filter_complex = f"{video_filter};{audio_filter}"
        video_map = "[vout]"
        video_codec_args = _video_encoder_args(video_encoder)
    else:
        filter_complex = audio_filter
        video_map = "0:v:0"
        video_codec_args = ["-c:v", "copy"]

    cmd = [
        resolve_ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-progress",
        "pipe:1",
        "-nostats",
    ]
    if ffmpeg_threads > 0:
        cmd.extend(["-threads", str(ffmpeg_threads)])
    hwaccel_args = (
        _hwaccel_decode_args(video_encoder)
        if needs_video_reencode and use_hwaccel_decode
        else []
    )
    input_args = [
        *hwaccel_args,
        "-i",
        str(video_path),
        "-i",
        str(dubbed_audio_path),
        "-i",
        str(instrumental_path),
    ]
    if sfx_path is not None:
        input_args.extend(["-i", str(sfx_path)])
    if dialogue_mode == "input" and dialogue_path is not None:
        input_args.extend(["-i", str(dialogue_path)])
    cmd.extend(
        [
            *input_args,
            "-filter_complex",
            filter_complex,
            "-map",
            video_map,
            "-map",
            "[aout]",
            *video_codec_args,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return cmd


async def _run_ffmpeg_remux(
    video_path: Path,
    dubbed_audio_path: Path,
    instrumental_path: Path,
    output_path: Path,
    *,
    sfx_path: Path | None = None,
    duration_sec: float | None = None,
    progress_cb: Callable[[int], None] | None = None,
    subtitle_ass_path: Path | None = None,
    subtitle_config: dict[str, object] | None = None,
    video_width: int = 1920,
    video_height: int = 1080,
    preferred_encoder: str | None = None,
    dialogue_path: Path | None = None,
    dialogue_from_residual: bool = False,
) -> Path:
    """Execute FFmpeg render/remux to a temporary file and atomically replace output_path."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_name(
        f"{output_path.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp.mp4"
    )

    limits = hardware_policy.get_active_hardware_limits()
    cfg = normalize_subtitle_config(subtitle_config)
    burn_subtitles = subtitle_ass_path is not None and bool(cfg["enabled"])
    needs_video_reencode = (
        burn_subtitles
        or abs(float(cfg["videoSpeed"]) - 1.0) >= 0.005
        or str(cfg["aspectPreset"]) in ASPECT_PRESET_DIMENSIONS
    )
    selected_encoder = (
        await asyncio.to_thread(detect_video_encoder, preferred_encoder)
        if needs_video_reencode
        else "libx264"
    )
    attempts_to_try: list[tuple[str, bool]] = []
    if needs_video_reencode and selected_encoder != "libx264":
        if _hwaccel_decode_args(selected_encoder):
            attempts_to_try.append((selected_encoder, True))
        attempts_to_try.append((selected_encoder, False))
        attempts_to_try.append(("libx264", False))
    else:
        attempts_to_try.append((selected_encoder, False))

    total_us = max(1, int((duration_sec or 0.0) * 1_000_000))
    last_error: RenderError | None = None

    for attempt_idx, (encoder, use_hwaccel) in enumerate(attempts_to_try):
        cmd = build_remux_command(
            video_path,
            dubbed_audio_path,
            instrumental_path,
            tmp_out,
            sfx_path=sfx_path,
            ffmpeg_threads=limits.ffmpeg_threads,
            subtitle_ass_path=subtitle_ass_path,
            subtitle_config=subtitle_config,
            video_width=video_width,
            video_height=video_height,
            video_encoder=encoder,
            use_hwaccel_decode=use_hwaccel,
            dialogue_path=dialogue_path,
            dialogue_from_residual=dialogue_from_residual,
        )

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **hardware_policy.subprocess_priority_kwargs(limits.process_priority),
        )

        last_pct = -1

        async def _read_progress() -> None:
            nonlocal last_pct
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="ignore").strip()
                m = _OUT_TIME_US_RE.match(text)
                if m and progress_cb and duration_sec and duration_sec > 0:
                    pct = min(99, int((int(m.group(1)) / total_us) * 100))
                    if pct != last_pct:
                        last_pct = pct
                        progress_cb(pct)

        try:
            stderr_task = asyncio.create_task(
                proc.stderr.read() if proc.stderr else asyncio.sleep(0, result=b"")
            )
            await _read_progress()
            stderr_bytes = await stderr_task
            rc = await proc.wait()
            if rc != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 1024:
                err_msg = (
                    stderr_bytes.decode("utf-8", errors="replace").strip()
                    if isinstance(stderr_bytes, bytes)
                    else ""
                )
                with suppress(OSError):
                    tmp_out.unlink(missing_ok=True)
                last_error = RenderError(
                    f"Lỗi ghép video FFmpeg: {err_msg[:260] or f'exit code {rc}'}"
                )
                if attempt_idx + 1 < len(attempts_to_try):
                    next_enc, next_hw = attempts_to_try[attempt_idx + 1]
                    logger.warning(
                        "Encoder %s (hwaccel=%s) failed (%s); falling back to %s (hwaccel=%s)",
                        encoder,
                        use_hwaccel,
                        err_msg[:180] or f"exit code {rc}",
                        next_enc,
                        next_hw,
                    )
                    continue
                raise last_error
            os.replace(tmp_out, output_path)
            if progress_cb:
                progress_cb(100)
            return output_path
        except RenderError:
            raise
        except Exception:
            with suppress(Exception):
                proc.kill()
                await proc.wait()
            with suppress(OSError):
                tmp_out.unlink(missing_ok=True)
            raise

    assert last_error is not None
    raise last_error
