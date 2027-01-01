"""Render & subtitle overlay config: defaults, normalization, per-video overrides, dialogue gain."""

from __future__ import annotations

from typing import Any

from backend.app.modules.ocr.ocr_quality import Band, mask_band


# Default mix weights: dubbed voice at full level, vocal-removed instrumental at 75%
DEFAULT_VOICE_VOLUME = 1.0
DEFAULT_BG_VOLUME = 0.75


DEFAULT_SUBTITLE_CONFIG: dict[str, object] = {
    "enabled": True,
    "maskMode": "blur",
    "marginBottomPct": 6.0,
    "maskHeightPct": 14.0,
    "blurStrength": 14,
    "fontSize": 0,
    "videoSpeed": 1.0,
    "aspectPreset": "original",
    "aspectFit": "pad",
    "separationMode": "fast_2stem",
    "voiceGain": 1.0,
    "musicGain": 0.75,
    "musicDuckGain": None,
    "sfxGain": 0.85,
    "inpaintFallback": "blur",
    "originalDialogueGainDb": None,
    "deepClean": False,
}

# Output frames, short side always 1080. `AspectPreset` in schemas/render.py lists the same keys.
ASPECT_PRESET_DIMENSIONS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "4:3": (1440, 1080),
    "3:4": (1080, 1440),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "21:9": (2520, 1080),
}
ASPECT_PRESETS: tuple[str, ...] = ("original", *ASPECT_PRESET_DIMENSIONS)


def resolve_output_dimensions(
    video_width: int,
    video_height: int,
    aspect_preset: str = "original",
) -> tuple[int, int]:
    """Return final (width, height) after applying aspectPreset."""
    if aspect_preset in ASPECT_PRESET_DIMENSIONS:
        return ASPECT_PRESET_DIMENSIONS[aspect_preset]
    return max(64, int(video_width)), max(64, int(video_height))


def normalize_subtitle_config(raw: dict | None) -> dict[str, object]:
    """Return a validated camelCase render & subtitle overlay config with safe defaults."""
    src = raw if isinstance(raw, dict) else {}
    enabled = bool(src.get("enabled", True))
    mode_raw = str(src.get("maskMode", src.get("mask_mode", "blur")) or "blur").strip().lower()
    mask_mode = mode_raw if mode_raw in ("blur", "box", "none", "inpaint") else "blur"
    fallback_raw = str(src.get("inpaintFallback", src.get("inpaint_fallback", "blur")) or "blur").strip().lower()
    inpaint_fallback = fallback_raw if fallback_raw in ("blur", "box") else "blur"
    fit_raw = str(src.get("aspectFit", src.get("aspect_fit", "pad")) or "pad").strip().lower()
    aspect_fit = fit_raw if fit_raw in ("pad", "crop", "blur_bg") else "pad"
    dialogue_raw = src.get("originalDialogueGainDb", src.get("original_dialogue_gain_db"))
    original_dialogue_gain_db: float | None
    try:
        original_dialogue_gain_db = (
            None
            if dialogue_raw is None or isinstance(dialogue_raw, bool)
            else round(max(-40.0, min(0.0, float(dialogue_raw))), 1)
        )
    except (TypeError, ValueError):
        original_dialogue_gain_db = None
    deep_clean = bool(src.get("deepClean", src.get("deep_clean", False)))
    try:
        margin_bottom = float(src.get("marginBottomPct", src.get("margin_bottom_pct", 6.0)))
    except (TypeError, ValueError):
        margin_bottom = 6.0
    try:
        mask_height = float(src.get("maskHeightPct", src.get("mask_height_pct", 14.0)))
    except (TypeError, ValueError):
        mask_height = 14.0
    try:
        blur_strength = int(src.get("blurStrength", src.get("blur_strength", 14)))
    except (TypeError, ValueError):
        blur_strength = 14
    try:
        font_size = int(src.get("fontSize", src.get("font_size", 0)))
    except (TypeError, ValueError):
        font_size = 0
    font_name_raw = src.get("fontName", src.get("font_name"))
    font_name = (
        str(font_name_raw).strip()[:80]
        if isinstance(font_name_raw, str) and str(font_name_raw).strip()
        else None
    )
    try:
        video_speed = float(src.get("videoSpeed", src.get("video_speed", 1.0)))
    except (TypeError, ValueError):
        video_speed = 1.0
    aspect_raw = str(src.get("aspectPreset", src.get("aspect_preset", "original")) or "original").strip()
    aspect_preset = aspect_raw if aspect_raw in ASPECT_PRESETS else "original"
    sep_raw = str(src.get("separationMode", src.get("separation_mode", "fast_2stem")) or "fast_2stem").strip().lower()
    separation_mode = sep_raw if sep_raw in ("fast_2stem", "cinematic_3stem") else "fast_2stem"
    try:
        voice_gain = float(src.get("voiceGain", src.get("voice_gain", DEFAULT_VOICE_VOLUME)))
    except (TypeError, ValueError):
        voice_gain = DEFAULT_VOICE_VOLUME
    try:
        music_gain = float(src.get("musicGain", src.get("music_gain", DEFAULT_BG_VOLUME)))
    except (TypeError, ValueError):
        music_gain = DEFAULT_BG_VOLUME
    duck_raw = src.get("musicDuckGain", src.get("music_duck_gain"))
    music_duck_gain: float | None
    try:
        music_duck_gain = (
            None
            if duck_raw is None or isinstance(duck_raw, bool)
            else round(max(0.0, min(1.0, float(duck_raw))), 2)
        )
    except (TypeError, ValueError):
        music_duck_gain = None
    try:
        sfx_gain = float(src.get("sfxGain", src.get("sfx_gain", 0.85)))
    except (TypeError, ValueError):
        sfx_gain = 0.85
    return {
        "enabled": enabled,
        "maskMode": mask_mode,
        "marginBottomPct": max(0.0, min(40.0, margin_bottom)),
        "maskHeightPct": max(4.0, min(35.0, mask_height)),
        "blurStrength": max(2, min(30, blur_strength)),
        "fontSize": max(0, min(120, font_size)),
        "fontName": font_name,
        "videoSpeed": round(max(0.95, min(1.10, video_speed)), 3),
        "aspectPreset": aspect_preset,
        "aspectFit": aspect_fit,
        "separationMode": separation_mode,
        "voiceGain": round(max(0.0, min(2.0, voice_gain)), 2),
        "musicGain": round(max(0.0, min(2.0, music_gain)), 2),
        "musicDuckGain": music_duck_gain,
        "sfxGain": round(max(0.0, min(2.0, sfx_gain)), 2),
        "inpaintFallback": inpaint_fallback,
        "originalDialogueGainDb": original_dialogue_gain_db,
        "deepClean": deep_clean,
    }


ASPECT_FIT_MODES: tuple[str, ...] = ("pad", "crop", "blur_bg")
MASK_MODES: tuple[str, ...] = ("blur", "box", "none", "inpaint")
INPAINT_FALLBACK_MODES: tuple[str, ...] = ("blur", "box")
ORIGINAL_DIALOGUE_MIN_DB = -40.0
ORIGINAL_DIALOGUE_MAX_DB = 0.0


# Per-video render overrides stored on DubTask.render_overrides (take priority over the
# global/batch render config for both full render and the quick preview).
TASK_RENDER_OVERRIDE_KEYS: tuple[str, ...] = ("aspectPreset", "aspectFit", "maskMode", "separationMode")


def normalize_task_render_overrides(raw: dict | None) -> dict[str, str]:
    """Keep only valid per-video override keys; unknown keys and invalid values are dropped."""
    src = raw if isinstance(raw, dict) else {}
    out: dict[str, str] = {}
    aspect = src.get("aspectPreset", src.get("aspect_preset"))
    if isinstance(aspect, str) and aspect.strip() in ASPECT_PRESETS:
        out["aspectPreset"] = aspect.strip()
    fit = src.get("aspectFit", src.get("aspect_fit"))
    if isinstance(fit, str) and fit.strip().lower() in ASPECT_FIT_MODES:
        out["aspectFit"] = fit.strip().lower()
    mask = src.get("maskMode", src.get("mask_mode"))
    if isinstance(mask, str) and mask.strip().lower() in ("blur", "box", "none", "inpaint"):
        out["maskMode"] = mask.strip().lower()
    separation = src.get("separationMode", src.get("separation_mode"))
    if isinstance(separation, str) and separation.strip().lower() in ("fast_2stem", "cinematic_3stem"):
        out["separationMode"] = separation.strip().lower()
    return out


def apply_task_render_overrides(
    subtitle_config: dict | None,
    overrides: dict | None,
) -> dict[str, object]:
    """Merge per-video overrides over a render config and normalize the result."""
    base = dict(subtitle_config) if isinstance(subtitle_config, dict) else {}
    base.update(normalize_task_render_overrides(overrides))
    return normalize_subtitle_config(base)


# Room kept above and below the subtitle band so glyph edges stay hidden.
MASK_PAD_PCT = 1.0
MAX_MASK_HEIGHT_PCT = 35.0
MIN_MASK_HEIGHT_PCT = 4.0
MAX_MASK_MARGIN_BOTTOM_PCT = 40.0


def apply_subtitle_band(cfg: dict[str, object], band: Band | None) -> dict[str, object]:
    """Place the hardsub mask over `band` (percent of the source frame), keeping its bottom edge.

    A band too high for the mask (more than 40% above the bottom) keeps `cfg`: clamping it
    would blur the middle of the picture and move the new subtitles there.
    """
    if band is None:
        return cfg
    bottom = min(100.0, band.y + band.h + MASK_PAD_PCT)
    if 100.0 - bottom > MAX_MASK_MARGIN_BOTTOM_PCT:
        return cfg
    top = max(0.0, band.y - MASK_PAD_PCT)
    height = max(MIN_MASK_HEIGHT_PCT, min(MAX_MASK_HEIGHT_PCT, bottom - top))
    return normalize_subtitle_config(
        {**cfg, "maskHeightPct": round(height, 1), "marginBottomPct": round(100.0 - bottom, 1)}
    )


def subtitle_band_on_output(
    cfg: dict[str, object],
    source_width: int,
    source_height: int,
) -> tuple[float, float]:
    """(marginBottomPct, maskHeightPct) of the hardsub mask as seen in the output frame.

    The mask is drawn on the source frame, so cropping the top and bottom moves it. Padded
    frames keep the source values: their subtitles may sit in the added border.
    """
    margin = float(cfg["marginBottomPct"])
    height = float(cfg["maskHeightPct"])
    dimensions = ASPECT_PRESET_DIMENSIONS.get(str(cfg["aspectPreset"]))
    if dimensions is None or cfg["aspectFit"] != "crop":
        return margin, height
    src_w, src_h = max(1, int(source_width)), max(1, int(source_height))
    out_w, out_h = dimensions
    kept = out_h / (src_h * max(out_w / src_w, out_h / src_h))
    cut = (1.0 - kept) / 2.0 * 100.0
    bottom = max(0.0, (margin - cut) / kept)
    top = min(100.0, (margin + height - cut) / kept)
    if top - bottom < MIN_MASK_HEIGHT_PCT:
        return margin, height  # the mask was cut away, nothing to align with
    return round(bottom, 1), round(top - bottom, 1)


def resolve_render_config(
    subtitle_config: dict | None,
    overrides: dict | None,
    ocr_config: Any,
) -> dict[str, object]:
    """Effective render config: job config, then per-video overrides, then the subtitle band."""
    return apply_subtitle_band(
        apply_task_render_overrides(subtitle_config, overrides), mask_band(ocr_config)
    )


def dialogue_gain_linear(gain_db: object) -> float | None:
    """Linear gain for `originalDialogueGainDb`; None means the original dialogue is muted."""
    if gain_db is None:
        return None
    try:
        value = float(gain_db)
    except (TypeError, ValueError):
        return None
    value = max(ORIGINAL_DIALOGUE_MIN_DB, min(ORIGINAL_DIALOGUE_MAX_DB, value))
    return round(10.0 ** (value / 20.0), 4)
