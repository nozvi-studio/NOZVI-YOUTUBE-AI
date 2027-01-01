"""Quick 10s MP4 / single PNG preview render for live subtitle and mix verification."""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.render import render_fonts
from backend.app.modules.speakers import speaker_review
from backend.app.shared import subprocess_compat
from backend.app.modules.render import vocal_separator
from backend.app.modules.render.render_config import dialogue_gain_linear, normalize_subtitle_config
from backend.app.modules.render.render_errors import RenderError
from backend.app.modules.render.render_filters import build_audio_filter, build_video_filter
from backend.app.modules.render.render_paths import resolve_dubbed_audio_path
from backend.app.modules.render.render_probe import probe_video_dimensions
from backend.app.modules.render.render_source_plan import resolve_dialogue_plan, resolve_inpaint_plan
from backend.app.modules.render.render_subtitles import (
    _ass_filter_for,
    collect_subtitle_cues,
    write_ass_subtitle_file,
)


async def render_quick_preview(
    task: DubTask,
    market: Market,
    narration: Narration | None,
    *,
    start_sec: float = 0.0,
    duration_sec: float = 10.0,
    output_format: str = "mp4",
    subtitle_config: dict[str, object] | None = None,
    info: dict[str, object] | None = None,
) -> tuple[bytes, str]:
    """Render a fast 10s MP4 clip or single PNG frame for live subtitle/mix verification.

    `subtitle_config` must already include per-video overrides (see `apply_task_render_overrides`).
    `maskMode=inpaint` only uses an already cached clean video (never starts GPU inpainting);
    otherwise it falls back. When `info` is given it receives `maskMode`, `maskStatus`,
    `dialogueSource`, `aspectPreset` and `aspectFit` actually used.
    """
    source_video = speaker_review.video(task)
    if not source_video.is_file():
        raise RenderError("Không tìm thấy tệp video gốc trên máy xử lý.")

    cfg = normalize_subtitle_config(subtitle_config)
    fmt = "png" if str(output_format).strip().lower() == "png" else "mp4"
    safe_start = max(0.0, float(start_sec))
    safe_dur = max(2.0, min(15.0, float(duration_sec)))
    sub_cues = collect_subtitle_cues(task, market, narration) if bool(cfg["enabled"]) else []
    video_width, video_height = await probe_video_dimensions(source_video)

    plan = await resolve_inpaint_plan(
        task,
        cfg,
        source_video,
        source_width=video_width,
        source_height=video_height,
        burn_subtitles=bool(cfg["enabled"]) and bool(sub_cues),
        allow_create=False,
    )
    cfg = plan.config
    video_path = plan.video_path

    import tempfile

    with tempfile.TemporaryDirectory(prefix="nozvi_preview_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        ass_filter: str | None = None
        if bool(cfg["enabled"]) and sub_cues:
            tmp_ass_path = tmp_dir / "preview.ass"
            write_ass_subtitle_file(
                sub_cues,
                tmp_ass_path,
                video_width=video_width,
                video_height=video_height,
                subtitle_config=cfg,
                market_code=market.code,
                target_language=market.target_language,
                start_offset_ms=int(round(safe_start * 1000.0)),
            )
            ass_filter = _ass_filter_for(tmp_ass_path, render_fonts.resolve_fonts_dir())

        video_speed = float(cfg["videoSpeed"])
        has_speed = fmt == "mp4" and abs(video_speed - 1.0) >= 0.005
        video_filter = build_video_filter(
            cfg,
            source_width=video_width,
            source_height=video_height,
            ass_filter=ass_filter,
            apply_speed=fmt == "mp4",
        )

        if fmt == "png":
            out_file = tmp_dir / "preview.png"
            cmd = [
                resolve_ffmpeg_bin(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{safe_start:.3f}",
                "-i",
                str(video_path),
                "-filter_complex",
                video_filter,
                "-map",
                "[vout]",
                "-frames:v",
                "1",
                str(out_file),
            ]
            media_type = "image/png"
        else:
            out_file = tmp_dir / "preview.mp4"
            dubbed_path = resolve_dubbed_audio_path(task, market)
            folder = task.resolved_output_folder_id
            inst_path = (
                vocal_separator.resolve_instrumental_path(task.file_name, folder)
                if vocal_separator.has_cached_instrumental(task.file_name, folder)
                else None
            )
            three_stems = (
                audio_separator_3stem.resolve_3stem_paths(task.file_name, folder)
                if str(cfg["separationMode"]) == "cinematic_3stem"
                and audio_separator_3stem.has_cached_3stem(task.file_name, folder)
                else None
            )
            seg = ["-ss", f"{safe_start:.3f}", "-t", f"{safe_dur:.3f}"]
            inputs_cmd: list[str] = [*seg, "-i", str(video_path)]
            audio_map = "0:a?"
            filter_full = video_filter
            atempo = video_speed if has_speed else None

            if dubbed_path is not None and (three_stems is not None or inst_path is not None):
                bg_path = three_stems.music_path if three_stems is not None else inst_path
                assert bg_path is not None
                inputs_cmd.extend([*seg, "-i", str(dubbed_path), *seg, "-i", str(bg_path)])
                if three_stems is not None:
                    inputs_cmd.extend([*seg, "-i", str(three_stems.sfx_path)])
                plan = await resolve_dialogue_plan(plan, three_stems, has_background_stem=True)
                if plan.dialogue_path is not None:
                    inputs_cmd.extend([*seg, "-i", str(plan.dialogue_path)])
                audio_filter = build_audio_filter(
                    voice_volume=float(cfg["voiceGain"]),
                    bg_volume=float(cfg["musicGain"]),
                    sfx_volume=float(cfg["sfxGain"]) if three_stems is not None else None,
                    dialogue_mode=(
                        "input" if plan.dialogue_path is not None
                        else "residual" if plan.dialogue_from_residual
                        else None
                    ),
                    dialogue_input_index=4 if three_stems is not None else 3,
                    dialogue_gain=dialogue_gain_linear(cfg.get("originalDialogueGainDb")),
                    atempo=atempo,
                    music_duck_gain=cfg["musicDuckGain"],
                )
                filter_full = f"{video_filter};{audio_filter}"
                audio_map = "[aout]"
            elif dubbed_path is not None:
                inputs_cmd.extend([*seg, "-i", str(dubbed_path)])
                atempo_chain = f",atempo={video_speed:.4f}" if has_speed else ""
                audio_filter = (
                    f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                    f"volume={float(cfg['voiceGain']):.2f}{atempo_chain}[aout]"
                )
                filter_full = f"{video_filter};{audio_filter}"
                audio_map = "[aout]"

            cmd = [
                resolve_ffmpeg_bin(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *inputs_cmd,
                "-filter_complex",
                filter_full,
                "-map",
                "[vout]",
                "-map",
                audio_map,
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "24",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(out_file),
            ]
            media_type = "video/mp4"

        try:
            returncode, _, stderr_bytes = await subprocess_compat.run_process(cmd, timeout=60)
        except asyncio.TimeoutError as exc:
            raise RenderError("Tạo bản xem nhanh quá 60 giây, vui lòng thử lại với đoạn ngắn hơn.") from exc
        if returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
            err_msg = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise RenderError(f"Không thể tạo bản xem nhanh: {err_msg[:220] or f'exit {returncode}'}")
        if info is not None:
            info.update(
                {
                    # No burned subtitles -> nothing is masked, whatever maskMode was requested.
                    "maskMode": str(cfg["maskMode"]) if ass_filter is not None else "none",
                    "maskStatus": plan.mask_status,
                    "dialogueSource": plan.dialogue_source,
                    "aspectPreset": str(cfg["aspectPreset"]),
                    "aspectFit": str(cfg["aspectFit"]),
                }
            )
        return out_file.read_bytes(), media_type
