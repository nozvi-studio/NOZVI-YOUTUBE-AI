"""FFmpeg filter graphs: video (speed, hardsub mask, aspect, ASS burn-in) and audio mix."""

from __future__ import annotations

from backend.app.modules.render.render_config import (
    ASPECT_PRESET_DIMENSIONS,
    resolve_output_dimensions,
)


_AUDIO_FMT = "aformat=sample_rates=44100:channel_layouts=stereo"
_LIMITER = "alimiter=limit=0.95:attack=5:release=50"
# Any audible voice pushes the compressed music close to silence, so `mix` (the share of the
# compressed signal) alone sets how much music is left, whatever the voice level. The slow
# release keeps the music down across the short gaps between two lines.
_DUCK = "sidechaincompress=threshold=0.005:ratio=20:attack=40:release=500:knee=1"


def _even(value: int) -> int:
    return int(value) - (int(value) % 2)


def _mask_geometry(width: int, height: int, cfg: dict[str, object]) -> tuple[int, int]:
    """(mask_height, mask_y) of the hardsub band in a frame of the given size."""
    mask_h = max(16, min(height, int(round(height * float(cfg["maskHeightPct"]) / 100.0))))
    mask_h = max(16, mask_h - (mask_h % 2))
    margin_b = max(0, min(height - mask_h, int(round(height * float(cfg["marginBottomPct"]) / 100.0))))
    mask_y = max(0, height - margin_b - mask_h)
    return mask_h, mask_y - (mask_y % 2)


def _aspect_stage(v_in: str, out_w: int, out_h: int, fit: str) -> str:
    if fit == "crop":
        return (
            f"{v_in}scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},setsar=1[vasp]"
        )
    if fit == "blur_bg":
        return (
            f"{v_in}split=2[vasp_bg_src][vasp_fg_src];"
            f"[vasp_bg_src]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},boxblur=luma_radius=24:luma_power=2[vasp_bg];"
            f"[vasp_fg_src]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[vasp_fg];"
            f"[vasp_bg][vasp_fg]overlay=(W-w)/2:(H-h)/2,setsar=1[vasp]"
        )
    return (
        f"{v_in}scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,"
        f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[vasp]"
    )


def build_video_filter(
    cfg: dict[str, object],
    *,
    source_width: int,
    source_height: int,
    ass_filter: str | None,
    apply_speed: bool = True,
) -> str:
    """Video filter graph from [0:v] to [vout]: speed -> hardsub mask -> aspect -> ASS burn-in.

    The blur/box mask hides the original hardsub, so it is applied in source coordinates before
    the aspect transform (the new subtitles are burned on the final frame). `maskMode` must
    already be resolved (an `inpaint` request is turned into `none` or its fallback by the caller;
    an unresolved `inpaint` here uses `inpaintFallback`).
    """
    src_w = max(2, _even(int(source_width)))
    src_h = max(2, _even(int(source_height)))
    aspect_preset = str(cfg["aspectPreset"])
    has_aspect = aspect_preset in ASPECT_PRESET_DIMENSIONS
    out_w, out_h = resolve_output_dimensions(source_width, source_height, aspect_preset)
    video_speed = float(cfg["videoSpeed"])
    has_speed = apply_speed and abs(video_speed - 1.0) >= 0.005

    stages: list[str] = []
    v_in = "[0:v]"
    if has_speed:
        stages.append(f"{v_in}setpts=PTS/{video_speed:.4f}[vspd]")
        v_in = "[vspd]"

    if ass_filter is not None:
        mask_mode = str(cfg["maskMode"])
        if mask_mode == "inpaint":
            mask_mode = str(cfg.get("inpaintFallback") or "blur")
        mask_h, mask_y = _mask_geometry(src_w, src_h, cfg)
        if mask_mode == "blur":
            bw = max(16, (src_w // 4) - ((src_w // 4) % 2))
            bh = max(16, (mask_h // 4) - ((mask_h // 4) % 2))
            blur_r = max(1, min(12, int(round(int(cfg["blurStrength"]) / 3.0))))
            stages.append(
                f"{v_in}format=yuv420p,split=2[vbg][vblur_src];"
                f"[vblur_src]crop={src_w}:{mask_h}:0:{mask_y},"
                f"scale={bw}:{bh}:flags=bilinear,"
                f"avgblur=sizeX={blur_r}:sizeY={blur_r},"
                f"scale={src_w}:{mask_h}:flags=bilinear[vblur];"
                f"[vbg][vblur]overlay=0:{mask_y}:format=yuv420[vmasked]"
            )
            v_in = "[vmasked]"
        elif mask_mode == "box":
            stages.append(
                f"{v_in}format=yuv420p,drawbox=x=0:y={mask_y}:w={src_w}:h={mask_h}:"
                f"color=black@0.82:t=fill[vmasked]"
            )
            v_in = "[vmasked]"

    if has_aspect:
        stages.append(_aspect_stage(v_in, out_w, out_h, str(cfg.get("aspectFit") or "pad")))
        v_in = "[vasp]"

    if ass_filter is not None:
        prefix = "" if v_in == "[vmasked]" else "format=yuv420p,"
        stages.append(f"{v_in}{prefix}{ass_filter}[vout]")
    elif stages:
        last = stages[-1]
        stages[-1] = last[: last.rfind("[")] + "[vout]"
    else:
        stages.append(f"{v_in}copy[vout]")
    return ";".join(stages)


def build_audio_filter(
    *,
    voice_volume: float,
    bg_volume: float,
    sfx_volume: float | None,
    dialogue_mode: str | None = None,
    dialogue_input_index: int | None = None,
    dialogue_gain: float | None = None,
    atempo: float | None = None,
    music_duck_gain: float | None = None,
) -> str:
    """Audio mix graph ending in [aout].

    Inputs: 1 = dubbed voice, 2 = instrumental (2-stem) or music (3-stem), 3 = SFX (3-stem).
    Original dialogue (`dialogue_mode`):
      - "input": a dialogue stem at `dialogue_input_index` (from the 3-stem sidecar),
      - "residual": original track [0:a] minus the instrumental (and SFX) stems,
      - None: not mixed.
    `music_duck_gain`: level of input 2 while the dubbed voice speaks, on the `bg_volume` scale;
    None, or a level that is not below `bg_volume`, leaves it constant.
    """
    three_stem = sfx_volume is not None
    bg_label = "[music]" if three_stem else "[bg]"
    use_dialogue = dialogue_gain is not None and dialogue_gain > 0 and dialogue_mode in ("input", "residual")
    residual = use_dialogue and dialogue_mode == "residual"

    ducks = music_duck_gain is not None and music_duck_gain < bg_volume
    bg_out = "[bg_full]" if ducks else bg_label

    if ducks:
        # apad: without it the music would stop where the voice file ends.
        parts = [
            f"[1:a]{_AUDIO_FMT},asplit=2[voice_src][duck_src]",
            f"[voice_src]volume={voice_volume:.2f}[voice]",
            "[duck_src]apad[duck_key]",
        ]
    else:
        parts = [f"[1:a]{_AUDIO_FMT},volume={voice_volume:.2f}[voice]"]
    mix = ["[voice]"]
    if residual:
        parts.append(f"[2:a]{_AUDIO_FMT},asplit=2[bg_src][bg_sub]")
        parts.append(f"[bg_src]volume={bg_volume:.2f}{bg_out}")
    else:
        parts.append(f"[2:a]{_AUDIO_FMT},volume={bg_volume:.2f}{bg_out}")
    if ducks:
        assert music_duck_gain is not None
        reduced = 1.0 - music_duck_gain / bg_volume
        parts.append(f"[bg_full][duck_key]{_DUCK}:mix={reduced:.3f}{bg_label}")
    mix.append(bg_label)
    if three_stem:
        assert sfx_volume is not None
        if residual:
            parts.append(f"[3:a]{_AUDIO_FMT},asplit=2[sfx_src][sfx_sub]")
            parts.append(f"[sfx_src]volume={sfx_volume:.2f}[sfx]")
        else:
            parts.append(f"[3:a]{_AUDIO_FMT},volume={sfx_volume:.2f}[sfx]")
        mix.append("[sfx]")

    if use_dialogue and dialogue_mode == "input" and dialogue_input_index is not None:
        parts.append(f"[{dialogue_input_index}:a]{_AUDIO_FMT},volume={dialogue_gain:.4f}[dlg]")
        mix.append("[dlg]")
    elif residual:
        subs = ["[bg_sub]"] + (["[sfx_sub]"] if three_stem else [])
        negs: list[str] = []
        for idx, label in enumerate(subs):
            parts.append(f"{label}volume=-1[neg{idx}]")
            negs.append(f"[neg{idx}]")
        parts.append(f"[0:a]{_AUDIO_FMT}[orig]")
        parts.append(
            f"[orig]{''.join(negs)}amix=inputs={1 + len(negs)}:duration=first:"
            f"dropout_transition=0:normalize=0,volume={dialogue_gain:.4f}[dlg]"
        )
        mix.append("[dlg]")

    atempo_chain = f",atempo={atempo:.4f}" if atempo is not None and abs(atempo - 1.0) >= 0.005 else ""
    parts.append(
        f"{''.join(mix)}amix=inputs={len(mix)}:duration=longest:dropout_transition=2:normalize=0,"
        f"{_LIMITER}{atempo_chain}[aout]"
    )
    return ";".join(parts)
