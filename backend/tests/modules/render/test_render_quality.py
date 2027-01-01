"""Phase 2 render quality: inpainting, original dialogue mix, deep clean cache, per-video aspect."""

import asyncio
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from typing import get_args
from uuid import uuid4

import numpy as np
import pytest
import soundfile as sf

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin, resolve_ffprobe_bin
from backend.app.schemas.render import (
    AspectPreset,
    RenderPreviewRequest,
    RenderSubtitleConfig,
    TaskRenderOverrides,
)
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.render import video_inpaint
from backend.app.modules.render import render_config
from backend.app.modules.render import render_ffmpeg
from backend.app.modules.render import render_filters
from backend.app.modules.render import render_source_plan
from backend.app.modules.render import render_subtitles
from backend.app.modules.render import video_renderer

FFMPEG = resolve_ffmpeg_bin()
FFPROBE = resolve_ffprobe_bin()


def _ffmpeg(*args: str) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def _probe_size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=s=x:p=0", str(path)],
        capture_output=True, check=True, text=True,
    ).stdout.strip()
    w, h = out.split("x")
    return int(w), int(h)


# ---------------------------------------------------------------------------
# Config normalization & per-video overrides
# ---------------------------------------------------------------------------


def test_normalize_config_phase2_fields_and_clamping():
    cfg = video_renderer.normalize_subtitle_config(
        {
            "maskMode": "inpaint",
            "inpaintFallback": "box",
            "aspectFit": "BLUR_BG",
            "originalDialogueGainDb": -55,
            "deepClean": True,
        }
    )
    assert cfg["maskMode"] == "inpaint"
    assert cfg["inpaintFallback"] == "box"
    assert cfg["aspectFit"] == "blur_bg"
    assert cfg["originalDialogueGainDb"] == -40.0
    assert cfg["deepClean"] is True

    defaults = video_renderer.normalize_subtitle_config({"inpaintFallback": "none", "aspectFit": "zoom"})
    assert defaults["inpaintFallback"] == "blur"
    assert defaults["aspectFit"] == "pad"
    assert defaults["originalDialogueGainDb"] is None
    assert video_renderer.normalize_subtitle_config({"originalDialogueGainDb": 6})["originalDialogueGainDb"] == 0.0
    assert video_renderer.normalize_subtitle_config({"originalDialogueGainDb": "x"})["originalDialogueGainDb"] is None

    # Pydantic schema accepts the same contract and round-trips through normalize.
    model = RenderSubtitleConfig.model_validate({"maskMode": "inpaint", "originalDialogueGainDb": -12, "aspectFit": "crop"})
    again = video_renderer.normalize_subtitle_config(model.model_dump(by_alias=True))
    assert again["originalDialogueGainDb"] == -12.0 and again["aspectFit"] == "crop"
    with pytest.raises(ValueError):
        RenderSubtitleConfig.model_validate({"originalDialogueGainDb": -41})


def test_task_overrides_win_over_job_config():
    job_cfg = {"aspectPreset": "original", "aspectFit": "pad", "voiceGain": 1.2}
    merged = video_renderer.apply_task_render_overrides(job_cfg, {"aspectPreset": "9:16", "aspectFit": "crop", "junk": 1})
    assert merged["aspectPreset"] == "9:16" and merged["aspectFit"] == "crop" and merged["voiceGain"] == 1.2
    assert video_renderer.apply_task_render_overrides(job_cfg, None)["aspectPreset"] == "original"
    assert video_renderer.normalize_task_render_overrides({"aspectPreset": "2:1", "aspectFit": "crop"}) == {"aspectFit": "crop"}
    assert TaskRenderOverrides().to_storage() is None
    assert TaskRenderOverrides(aspect_preset="3:4").to_storage() == {"aspectPreset": "3:4"}
    req = RenderPreviewRequest.model_validate({"taskOverrides": {"aspectFit": "blur_bg"}})
    assert req.task_overrides is not None and req.task_overrides.aspect_fit == "blur_bg"


def test_task_override_separation_mode_wins_over_job_config():
    merged = video_renderer.apply_task_render_overrides(
        {"separationMode": "fast_2stem"}, {"separationMode": "cinematic_3stem"}
    )
    assert merged["separationMode"] == "cinematic_3stem"
    assert video_renderer.normalize_task_render_overrides({"separationMode": "demucs"}) == {}
    assert video_renderer.normalize_task_render_overrides({"separation_mode": "fast_2stem"}) == {
        "separationMode": "fast_2stem"
    }
    assert TaskRenderOverrides(separation_mode="cinematic_3stem").to_storage() == {
        "separationMode": "cinematic_3stem"
    }


def test_subtitle_band_sets_mask_geometry():
    base = render_config.normalize_subtitle_config(None)
    cfg = render_config.apply_subtitle_band(base, ocr_quality.Band(0.0, 77.0, 100.0, 10.0))
    assert (cfg["marginBottomPct"], cfg["maskHeightPct"]) == (12.0, 12.0)


def test_no_band_keeps_legacy_mask():
    base = render_config.normalize_subtitle_config({"maskHeightPct": 20, "marginBottomPct": 3})
    assert render_config.resolve_render_config(base, None, None) == base
    assert render_config.resolve_render_config(base, None, {"bands": []}) == base


def test_tall_band_keeps_bottom_edge_and_high_band_falls_back():
    base = render_config.normalize_subtitle_config(None)
    tall = render_config.apply_subtitle_band(base, ocr_quality.Band(0.0, 40.0, 100.0, 50.0))
    assert (tall["marginBottomPct"], tall["maskHeightPct"]) == (9.0, 35.0)
    # The mask cannot sit more than 40% above the bottom: keep the settings instead of
    # blurring the middle of the picture.
    assert render_config.apply_subtitle_band(base, ocr_quality.Band(0.0, 2.0, 100.0, 8.0)) == base
    assert render_config.apply_subtitle_band(base, ocr_quality.Band(0.0, 45.0, 100.0, 12.0)) == base
    edge = render_config.apply_subtitle_band(base, ocr_quality.Band(0.0, 50.0, 100.0, 9.0))
    assert edge["marginBottomPct"] == 40.0


def test_mask_filter_covers_detected_text_tightly():
    # TT122421: detected band y 72, h 14.8, so the text itself spans 77-81.8% of 1920 px.
    cfg = render_config.resolve_render_config(
        None, None, {"detectedBand": {"x": 0, "y": 72, "w": 100, "h": 14.8}}
    )
    mask_h, mask_y = render_filters._mask_geometry(1080, 1920, cfg)
    assert mask_y <= 1478 and mask_y + mask_h >= 1571
    assert mask_h <= 0.09 * 1920


def test_dialogue_gain_linear():
    assert render_config.dialogue_gain_linear(None) is None
    assert render_config.dialogue_gain_linear(0) == 1.0
    assert render_config.dialogue_gain_linear(-6) == pytest.approx(0.5012, abs=1e-3)
    assert render_config.dialogue_gain_linear(-100) == pytest.approx(0.01, abs=1e-4)


# ---------------------------------------------------------------------------
# Video filter graph (real FFmpeg)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fit", ["pad", "crop", "blur_bg"])
@pytest.mark.parametrize("mask_mode", ["blur", "box", "inpaint"])
def test_video_filter_aspect_fit_and_mask_run_in_ffmpeg(tmp_path: Path, fit: str, mask_mode: str):
    src = tmp_path / "src.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:rate=10:duration=1", "-pix_fmt", "yuv420p", str(src))
    cfg = video_renderer.normalize_subtitle_config(
        {"enabled": True, "maskMode": mask_mode, "aspectPreset": "9:16", "aspectFit": fit}
    )
    ass = render_subtitles.write_ass_subtitle_file(
        [(0, 900, "Xin chao")], tmp_path / "s.ass", video_width=640, video_height=360, subtitle_config=cfg
    )
    vf = render_filters.build_video_filter(
        cfg, source_width=640, source_height=360, ass_filter=render_subtitles._ass_filter_for(ass, None)
    )
    # Mask happens in source coordinates (640 wide) before the aspect transform.
    if mask_mode in ("blur", "inpaint"):
        assert "crop=640:" in vf and "[vmasked]" in vf
    else:
        assert "drawbox=x=0:y=" in vf and ":w=640:" in vf
    assert vf.index("[vmasked]") < vf.index("[vasp]")
    out = tmp_path / f"out_{fit}_{mask_mode}.mp4"
    _ffmpeg("-i", str(src), "-filter_complex", vf, "-map", "[vout]", "-c:v", "libx264", "-preset", "ultrafast", str(out))
    assert _probe_size(out) == (1080, 1920)


NEW_ASPECT_PRESETS = ["16:9", "4:3", "1:1", "4:5", "21:9"]


def test_aspect_presets_match_the_api_and_keep_a_1080_short_side():
    assert set(get_args(AspectPreset)) == set(render_config.ASPECT_PRESETS)
    assert render_config.ASPECT_PRESET_DIMENSIONS == {
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
        "4:3": (1440, 1080),
        "3:4": (1080, 1440),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
        "21:9": (2520, 1080),
    }


@pytest.mark.parametrize("preset", NEW_ASPECT_PRESETS)
def test_new_aspect_presets_survive_normalizing(preset: str):
    assert render_config.normalize_subtitle_config({"aspectPreset": preset})["aspectPreset"] == preset
    assert render_config.normalize_task_render_overrides({"aspectPreset": preset}) == {"aspectPreset": preset}


@pytest.mark.parametrize("fit", ["pad", "crop", "blur_bg"])
@pytest.mark.parametrize("preset", NEW_ASPECT_PRESETS)
def test_new_aspect_presets_render_in_ffmpeg(tmp_path: Path, preset: str, fit: str):
    src = tmp_path / "src.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=360x640:rate=10:duration=0.3", "-pix_fmt", "yuv420p", str(src))
    cfg = video_renderer.normalize_subtitle_config({"enabled": True, "aspectPreset": preset, "aspectFit": fit})
    ass = render_subtitles.write_ass_subtitle_file(
        [(0, 300, "Xin chao")], tmp_path / "s.ass", video_width=360, video_height=640, subtitle_config=cfg
    )
    vf = render_filters.build_video_filter(
        cfg, source_width=360, source_height=640, ass_filter=render_subtitles._ass_filter_for(ass, None)
    )
    out = tmp_path / "out.mp4"
    _ffmpeg("-i", str(src), "-filter_complex", vf, "-map", "[vout]", "-c:v", "libx264", "-preset", "ultrafast", str(out))
    assert _probe_size(out) == render_config.ASPECT_PRESET_DIMENSIONS[preset]


@pytest.mark.parametrize(
    ("source", "preset", "fit", "expected"),
    [
        ((1920, 1080), "21:9", "crop", (0.0, 10.6)),
        ((1080, 1920), "3:4", "crop", (0.0, 10.0)),
        # The mask is cut away completely: the subtitles keep their usual place.
        ((1080, 1920), "16:9", "crop", (6.0, 14.0)),
        ((1920, 1080), "9:16", "crop", (6.0, 14.0)),
        ((1920, 1080), "16:9", "crop", (6.0, 14.0)),
        ((1920, 1080), "1:1", "pad", (6.0, 14.0)),
        ((1920, 1080), "1:1", "blur_bg", (6.0, 14.0)),
        ((1920, 1080), "original", "crop", (6.0, 14.0)),
    ],
)
def test_subtitle_band_follows_the_mask_when_the_frame_is_cropped(source, preset, fit, expected):
    cfg = render_config.normalize_subtitle_config({"aspectPreset": preset, "aspectFit": fit})
    assert render_config.subtitle_band_on_output(cfg, *source) == expected


def test_cropped_frame_moves_the_burned_subtitles_onto_the_mask(tmp_path: Path):
    cfg = render_config.normalize_subtitle_config({"aspectPreset": "21:9", "aspectFit": "crop"})
    ass = render_subtitles.write_ass_subtitle_file(
        [(0, 900, "Xin chao")], tmp_path / "s.ass", video_width=1920, video_height=1080, subtitle_config=cfg
    )
    style = next(ln for ln in ass.read_text(encoding="utf-8-sig").splitlines() if ln.startswith("Style:"))
    assert style.split(",")[-2] == "21"


def test_video_filter_original_aspect_keeps_legacy_shape():
    cfg = video_renderer.normalize_subtitle_config({"enabled": True, "maskMode": "none"})
    vf = render_filters.build_video_filter(cfg, source_width=1280, source_height=720, ass_filter="ass='x.ass'")
    assert vf == "[0:v]format=yuv420p,ass='x.ass'[vout]"
    no_sub = render_filters.build_video_filter(
        video_renderer.normalize_subtitle_config({"videoSpeed": 1.05}),
        source_width=1280, source_height=720, ass_filter=None,
    )
    assert no_sub == "[0:v]setpts=PTS/1.0500[vout]"


# ---------------------------------------------------------------------------
# Audio: original dialogue (real FFmpeg)
# ---------------------------------------------------------------------------


def _tone(path: Path, freq: float, amp: float, sr: int = 44100, sec: float = 1.0) -> np.ndarray:
    t = np.arange(int(sr * sec)) / sr
    sig = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    sf.write(str(path), np.stack([sig, sig], axis=1), sr, subtype="FLOAT")
    return sig


def _band_level(path: Path, freq: float) -> float:
    audio, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = audio[: sr // 2 + sr // 4, 0][sr // 4 :]
    spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
    freqs = np.fft.rfftfreq(len(mono), 1 / sr)
    band = (freqs > freq - 20) & (freqs < freq + 20)
    return float(spec[band].max())


def test_residual_dialogue_mix_recovers_original_dialogue(tmp_path: Path):
    """orig = dialogue(440 Hz) + music(1000 Hz); residual = orig - instrumental -> 440 Hz only."""
    sr = 44100
    t = np.arange(sr) / sr
    dialogue = 0.3 * np.sin(2 * np.pi * 440 * t)
    music = 0.3 * np.sin(2 * np.pi * 1000 * t)
    orig = (dialogue + music).astype(np.float32)
    sf.write(str(tmp_path / "orig.wav"), np.stack([orig, orig], axis=1), sr, subtype="FLOAT")
    _tone(tmp_path / "music.wav", 1000, 0.3)
    _tone(tmp_path / "voice.wav", 3000, 0.0)

    af = render_filters.build_audio_filter(
        voice_volume=1.0,
        bg_volume=0.0,
        sfx_volume=None,
        dialogue_mode="residual",
        dialogue_gain=render_config.dialogue_gain_linear(0),
    )
    out = tmp_path / "mix.wav"
    _ffmpeg(
        "-i", str(tmp_path / "orig.wav"), "-i", str(tmp_path / "voice.wav"), "-i", str(tmp_path / "music.wav"),
        "-filter_complex", af, "-map", "[aout]", "-c:a", "pcm_f32le", str(out),
    )
    l440 = _band_level(out, 440)
    l1000 = _band_level(out, 1000)
    assert l440 > 50 * max(l1000, 1e-6), (l440, l1000)

    # Disabled dialogue keeps the legacy 2-input graph.
    legacy = render_filters.build_audio_filter(voice_volume=1.0, bg_volume=0.75, sfx_volume=None)
    assert "[0:a]" not in legacy and "amix=inputs=2" in legacy and "volume=0.75[bg]" in legacy


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, None), ("x", None), (True, None), (0, 0.0), (0.3, 0.3), (-1, 0.0), (5, 1.0)]
)
def test_music_duck_gain_is_off_unless_a_number(raw, expected):
    assert render_config.normalize_subtitle_config({"musicDuckGain": raw})["musicDuckGain"] == expected
    assert render_config.normalize_subtitle_config(None)["musicDuckGain"] is None


def _tone_level(path: Path, freq: float, start: float, end: float) -> float:
    audio, sr = sf.read(str(path), dtype="float32", always_2d=True)
    part = audio[int(start * sr) : int(end * sr), 0]
    t = np.arange(len(part)) / sr
    return float(2 * np.abs(np.mean(part * np.exp(-2j * np.pi * freq * t))))


def _duck_mix(tmp_path: Path, *, voice_amp: float = 0.2, bg: float = 0.8, duck: float | None, **extra) -> Path:
    """6 s film: music 1000 Hz, effects 2000 Hz, original dialogue 440 Hz, voice 3000 Hz at 1-2 s only."""
    sr = 44100
    music = _tone(tmp_path / "music.wav", 1000, 0.2, sec=6)
    sfx = _tone(tmp_path / "sfx.wav", 2000, 0.1, sec=6)
    talk = _tone(tmp_path / "talk.wav", 440, 0.1, sec=6)
    orig = music + talk + (sfx if extra.get("sfx_volume") is not None else 0)
    sf.write(str(tmp_path / "orig.wav"), np.stack([orig, orig], axis=1), sr, subtype="FLOAT")
    voice = _tone(tmp_path / "voice.wav", 3000, voice_amp, sec=2)
    voice[:sr] = 0
    sf.write(str(tmp_path / "voice.wav"), voice, sr, subtype="FLOAT")
    args = {"voice_volume": 1.0, "bg_volume": bg, "sfx_volume": None, **extra}
    af = render_filters.build_audio_filter(**args, music_duck_gain=duck)
    out = tmp_path / "mix.wav"
    inputs = [x for name in ("orig", "voice", "music", "sfx") for x in ("-i", str(tmp_path / f"{name}.wav"))]
    _ffmpeg(*inputs, "-filter_complex", af, "-map", "[aout]", "-c:a", "pcm_f32le", str(out))
    return out


@pytest.mark.parametrize("voice_amp", [0.1, 0.5])
def test_music_gets_quieter_only_while_the_voice_speaks(tmp_path: Path, voice_amp: float):
    # Measured against the same mix without ducking: the limiter scales both alike.
    full = _tone_level(_duck_mix(tmp_path, voice_amp=voice_amp, duck=None), 1000, 4.0, 5.9)
    out = _duck_mix(tmp_path, voice_amp=voice_amp, duck=0.24)
    assert _tone_level(out, 1000, 0.2, 0.8) == pytest.approx(full, rel=0.02)
    assert _tone_level(out, 1000, 1.3, 1.9) == pytest.approx(0.3 * full, rel=0.25)
    # The voice file ends at 2 s: the music comes back and plays to the end of the film.
    assert _tone_level(out, 1000, 4.0, 5.9) == pytest.approx(full, rel=0.02)


def test_ducking_leaves_effects_and_original_dialogue_alone(tmp_path: Path):
    extra = {"sfx_volume": 1.0, "dialogue_mode": "residual", "dialogue_gain": 1.0}
    plain = _duck_mix(tmp_path, duck=None, **extra)
    before = {freq: _tone_level(plain, freq, 1.3, 1.9) for freq in (440, 1000, 2000)}
    out = _duck_mix(tmp_path, duck=0.24, **extra)
    assert _tone_level(out, 1000, 1.3, 1.9) == pytest.approx(0.3 * before[1000], rel=0.25)
    for freq in (440, 2000):
        assert _tone_level(out, freq, 1.3, 1.9) == pytest.approx(before[freq], rel=0.02)


def test_ducking_never_raises_the_music_and_is_absent_when_off():
    plain = render_filters.build_audio_filter(voice_volume=1.0, bg_volume=0.3, sfx_volume=None)
    assert "sidechaincompress" not in plain
    for duck in (None, 0.3, 0.9):
        assert render_filters.build_audio_filter(
            voice_volume=1.0, bg_volume=0.3, sfx_volume=None, music_duck_gain=duck
        ) == plain
    assert "sidechaincompress" not in render_filters.build_audio_filter(
        voice_volume=1.0, bg_volume=0.0, sfx_volume=None, music_duck_gain=0.0
    )


def test_render_command_ducks_the_music_when_asked(tmp_path: Path):
    paths = [tmp_path / name for name in ("v.mp4", "dub.mp3", "inst.m4a", "o.mp4")]
    for duck, expected in ((0.3, True), (None, False)):
        cmd = render_ffmpeg.build_remux_command(*paths, subtitle_config={"enabled": False, "musicDuckGain": duck})
        assert ("sidechaincompress" in cmd[cmd.index("-filter_complex") + 1]) is expected


def test_remux_command_dialogue_stem_input_index(tmp_path: Path):
    cfg = {"enabled": False, "originalDialogueGainDb": -12}
    cmd = render_ffmpeg.build_remux_command(
        tmp_path / "v.mp4", tmp_path / "dub.mp3", tmp_path / "music.m4a", tmp_path / "o.mp4",
        sfx_path=tmp_path / "sfx.m4a", subtitle_config=cfg, dialogue_path=tmp_path / "dlg.m4a",
    )
    assert cmd.count("-i") == 5 and str(tmp_path / "dlg.m4a") in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "[4:a]" in fc and "volume=0.2512[dlg]" in fc and "amix=inputs=4" in fc

    two_stem = render_ffmpeg.build_remux_command(
        tmp_path / "v.mp4", tmp_path / "dub.mp3", tmp_path / "inst.m4a", tmp_path / "o.mp4",
        subtitle_config=cfg, dialogue_from_residual=True,
    )
    fc2 = two_stem[two_stem.index("-filter_complex") + 1]
    assert two_stem.count("-i") == 3 and "[0:a]" in fc2 and "volume=-1[neg0]" in fc2

    off = render_ffmpeg.build_remux_command(
        tmp_path / "v.mp4", tmp_path / "dub.mp3", tmp_path / "inst.m4a", tmp_path / "o.mp4",
        subtitle_config={"enabled": False}, dialogue_from_residual=True,
    )
    assert "[0:a]" not in off[off.index("-filter_complex") + 1]


# ---------------------------------------------------------------------------
# Inpainting plan / fallback
# ---------------------------------------------------------------------------


def _task(tmp_path: Path):
    return SimpleNamespace(id=uuid4(), file_name="clip.mp4", resolved_output_folder_id=None)


def test_mask_rect_and_cache_key(tmp_path: Path, monkeypatch):
    rect = video_inpaint.compute_mask_rect(1920, 1080, margin_bottom_pct=6, mask_height_pct=14)
    assert rect == video_inpaint.MaskRect(0, 864, 1920, 150)
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    p1 = video_inpaint.resolve_inpaint_cache_path("clip.mp4", None, rect)
    p2 = video_inpaint.resolve_inpaint_cache_path("clip.mp4", None, video_inpaint.MaskRect(0, 860, 1920, 150))
    assert p1.parent == (tmp_path / "clip").resolve() and ".inpaint." in p1.name and p1 != p2


def test_inpaint_plan_fallbacks_and_cache(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "INPAINT_API_URL", "")
    task = _task(tmp_path)
    src = tmp_path / "clip" / "clip.mp4"
    cfg = video_renderer.normalize_subtitle_config({"maskMode": "inpaint", "inpaintFallback": "box"})

    async def run(**kw):
        return await render_source_plan.resolve_inpaint_plan(
            task, cfg, src, source_width=1280, source_height=720, **kw
        )

    not_burning = asyncio.run(run(burn_subtitles=False, allow_create=True))
    assert not_burning.mask_status == "not_requested"

    plan = asyncio.run(run(burn_subtitles=True, allow_create=True))
    assert plan.mask_status == "fallback:not_configured" and plan.config["maskMode"] == "box"
    assert "chưa cấu hình" in (render_source_plan.mask_fallback_message(plan.mask_status) or "")

    preview = asyncio.run(run(burn_subtitles=True, allow_create=False))
    assert preview.mask_status == "fallback:not_cached"

    monkeypatch.setattr(settings, "INPAINT_API_URL", "http://127.0.0.1:8883")

    async def vram_fail(*args, **kwargs):
        raise video_inpaint.InpaintError("no vram", code="insufficient_vram")

    monkeypatch.setattr(video_inpaint, "ensure_inpainted_video", vram_fail)
    plan = asyncio.run(run(burn_subtitles=True, allow_create=True))
    assert plan.mask_status == "fallback:insufficient_vram" and plan.video_path == src

    rect = video_inpaint.compute_mask_rect(1280, 720, margin_bottom_pct=6, mask_height_pct=14)
    cached = video_inpaint.resolve_inpaint_cache_path("clip.mp4", None, rect)
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(b"\0" * 8192)
    plan = asyncio.run(run(burn_subtitles=True, allow_create=False))
    assert plan.mask_status == "cached" and plan.video_path == cached and plan.config["maskMode"] == "none"


def test_inpaint_sidecar_engine_selection():
    import scripts.inpaint_server as srv

    engines = {"propainter": True, "sttn": False, "opencv": True}
    assert srv.select_engine(None, allow_cpu_fallback=False, engines=engines, vram=(True, 12.0, 16.0)) == "propainter"
    with pytest.raises(srv.SidecarError) as exc:
        srv.select_engine(None, allow_cpu_fallback=False, engines=engines, vram=(True, 2.0, 4.0))
    assert exc.value.status_code == 503 and exc.value.code == "insufficient_vram"
    assert srv.select_engine(None, allow_cpu_fallback=True, engines=engines, vram=(False, 0.0, 0.0)) == "opencv"
    with pytest.raises(srv.SidecarError) as exc:
        srv.select_engine(None, allow_cpu_fallback=False, engines={"propainter": False, "sttn": False, "opencv": True}, vram=(True, 12.0, 16.0))
    assert exc.value.code == "engine_unavailable"


def test_inpaint_sidecar_opencv_engine_end_to_end(tmp_path: Path):
    """Burned-in white text band is removed by the CPU engine; size and audio are preserved."""
    import scripts.inpaint_server as srv

    src = tmp_path / "hardsub.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=0x336699:s=320x180:r=10:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-vf", "drawbox=x=40:y=140:w=240:h=20:color=white:t=fill",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src),
    )
    out = tmp_path / "clean.mp4"
    meta = srv.inpaint_video(src, out, srv.Rect(0, 134, 320, 32), engine="opencv")
    assert meta["engine"] == "opencv"
    assert _probe_size(out) == (320, 180)
    streams = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert "audio" in streams

    def band_mean(path: Path) -> float:
        raw = subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            capture_output=True, check=True,
        ).stdout
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(180, 320)
        return float(frame[142:158, 60:260].mean())

    assert band_mean(src) > 200  # white text band
    assert band_mean(out) < 140  # filled from the blue surroundings


# ---------------------------------------------------------------------------
# 3-stem deep clean cache + speech gate
# ---------------------------------------------------------------------------


def test_3stem_deep_clean_cache_semantics(tmp_path: Path):
    paths = audio_separator_3stem.resolve_3stem_paths("movie.mp4", None, data_dir=tmp_path)
    paths.music_path.parent.mkdir(parents=True, exist_ok=True)
    paths.music_path.write_bytes(b"\0" * 4096)
    paths.sfx_path.write_bytes(b"\0" * 4096)
    assert audio_separator_3stem.has_cached_3stem("movie.mp4", None, data_dir=tmp_path)
    assert not audio_separator_3stem.has_cached_3stem("movie.mp4", None, data_dir=tmp_path, deep_clean=True)
    # Requested deep clean is enough (sidecar may lack the optional packages; no endless re-runs).
    paths.meta_path.write_text(json.dumps({"deepClean": False, "deepCleanRequested": True}), encoding="utf-8")
    assert audio_separator_3stem.has_cached_3stem("movie.mp4", None, data_dir=tmp_path, deep_clean=True)
    assert not audio_separator_3stem.has_dialogue_stem(paths)
    paths.dialogue_path.write_bytes(b"\0" * 4096)
    assert audio_separator_3stem.has_dialogue_stem(paths)


def test_sep3_speech_gate_gain_ducks_speech_frames():
    import scripts.audio_sep3_server as srv

    prob = np.r_[np.zeros(100), np.ones(100), np.zeros(100)]
    gain = srv.speech_gate_gain(prob, n_samples=3 * 44100, sample_rate=44100, smooth_sec=0.0, depth_db=18)
    assert gain.shape == (3 * 44100,)
    assert gain[22050] == pytest.approx(1.0)
    assert gain[44100 + 22050] == pytest.approx(10 ** (-18 / 20), rel=1e-3)
    assert gain[2 * 44100 + 22050] == pytest.approx(1.0)
    short = srv.speech_gate_gain(np.array([0.0, 1.0]), n_samples=100, sample_rate=200)
    assert short.shape == (100,)


# ---------------------------------------------------------------------------
# Per-video overrides endpoints
# ---------------------------------------------------------------------------


class _FakeDb:
    def __init__(self, task):
        self.task = task
        self.commits = 0

    async def get(self, model, key):
        return self.task if key == self.task.id else None

    async def commit(self):
        self.commits += 1

    async def refresh(self, obj):
        return None


def test_task_overrides_endpoints_roundtrip():
    from fastapi import HTTPException

    from backend.app.modules.render import router as render_ep

    owner = SimpleNamespace(id=uuid4(), role="user")
    task = SimpleNamespace(id=uuid4(), user_id=owner.id, render_overrides=None)
    db = _FakeDb(task)

    got = asyncio.run(render_ep.get_task_render_overrides(task.id, owner, db))
    assert got.has_overrides is False

    saved = asyncio.run(
        render_ep.put_task_render_overrides(task.id, TaskRenderOverrides(aspect_preset="9:16", aspect_fit="blur_bg"), owner, db)
    )
    assert saved.has_overrides and task.render_overrides == {"aspectPreset": "9:16", "aspectFit": "blur_bg"}
    assert saved.model_dump(by_alias=True, exclude_none=True)["overrides"] == {"aspectPreset": "9:16", "aspectFit": "blur_bg"}

    sep = asyncio.run(
        render_ep.put_task_render_overrides(task.id, TaskRenderOverrides(separation_mode="cinematic_3stem"), owner, db)
    )
    assert sep.has_overrides and task.render_overrides == {"separationMode": "cinematic_3stem"}

    cleared = asyncio.run(render_ep.put_task_render_overrides(task.id, TaskRenderOverrides(), owner, db))
    assert cleared.has_overrides is False and task.render_overrides is None

    stranger = SimpleNamespace(id=uuid4(), role="user")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(render_ep.get_task_render_overrides(task.id, stranger, db))
    assert exc.value.status_code == 404


def test_preview_and_summary_use_the_subtitle_band(monkeypatch):
    from backend.app.modules.render import router as render_ep

    band_cfg = {"detectedBand": {"x": 0, "y": 72, "w": 100, "h": 14.8}}
    task = SimpleNamespace(
        id=uuid4(), file_name="a.mp4", resolved_output_folder_id=None,
        render_overrides=None, ocr_config=band_cfg,
    )
    market = SimpleNamespace(id=uuid4())
    expected = render_config.resolve_render_config(None, None, band_cfg)
    assert (expected["marginBottomPct"], expected["maskHeightPct"]) == (16.7, 7.8)
    seen = {}

    async def _preview(_task, _market, _narr, **kw):
        seen["cfg"] = kw["subtitle_config"]
        return b"png", "image/png"

    monkeypatch.setattr(render_ep.video_renderer, "render_quick_preview", _preview)
    asyncio.run(render_ep.preview_render_segment(payload=None, ctx=(_FakeDb(task), task, market)))
    assert seen["cfg"] == expected

    monkeypatch.setattr(render_ep.vocal_separator, "has_cached_instrumental", lambda *_a: False)
    job = SimpleNamespace(
        task_id=task.id, market_id=market.id, state="queued", progress_pct=0, stage=None,
        output_path=None, file_size=None, message=None, subtitle_config=None, updated_at=None,
    )
    summary = render_ep._to_summary(job, task).effective_subtitle_config
    assert (summary.margin_bottom_pct, summary.mask_height_pct) == (16.7, 7.8)
