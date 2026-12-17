import asyncio
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

from backend.app.modules.auth.router import AsrPreference, AsrSettings
from backend.app.core.config import parse_asr_provider
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.ocr import ocr_hardsub
from backend.app.shared.srt_utils import SrtCue


def test_filter_ocr_boxes_rejects_low_confidence_micro_and_corner_watermarks():
    roi_w, roi_h = 720, 180
    raw_results = [
        # Centered Chinese subtitle line (two horizontally adjacent segments)
        [[[180, 90], [340, 90], [340, 128], [180, 128]], "你好", 0.96],
        [[[350, 92], [520, 92], [520, 126], [350, 126]], "世界", 0.94],
        # Low-confidence background artifact -> dropped
        [[[200, 40], [380, 40], [380, 75], [200, 75]], "噪声", 0.41],
        # Micro text (height 6px < 6% of 180) -> dropped
        [[[300, 10], [360, 10], [360, 16], [300, 16]], "tiny", 0.99],
        # Far-right corner watermark (cx=0.92, w=0.11) -> dropped
        [[[620, 20], [700, 20], [700, 52], [620, 52]], "抖音号", 0.95],
    ]
    cleaned = ocr_hardsub.filter_ocr_boxes(raw_results, roi_w, roi_h)
    assert cleaned == "你好世界"


def test_merge_ocr_observations_to_cues_deduplicates_bridges_dropout_and_drops_static_logo():
    observations: list[tuple[int, str]] = [
        # Single-frame transient glitch (200ms < 350ms) -> dropped
        (0, "杂"),
        (200, ""),
        # Real cue with 1 typo frame and 1-frame empty dropout -> consensus "你好世界"
        (1000, "你好世界"),
        (1400, "你好世果"),
        (1800, ""),
        (2200, "你好世界"),
        (2600, "你好世界"),
        (3000, ""),
        (3400, ""),
        # Second real cue
        (4000, "快走吧"),
        (4400, "快走吧"),
        (4800, "快走吧"),
        (5200, ""),
        (5600, ""),
    ]
    # Static persistent channel title lasting 20s (> 16s) -> dropped
    for ts in range(10_000, 30_400, 400):
        observations.append((ts, "第一集"))

    cues = ocr_hardsub.merge_ocr_observations_to_cues(observations, frame_step_ms=400)
    assert len(cues) == 2
    assert cues[0].text == "你好世界"
    assert cues[0].start == "00:00:01,000"
    assert cues[0].end == "00:00:03,000"
    assert cues[1].text == "快走吧"
    assert cues[1].start == "00:00:04,000"
    assert cues[1].end == "00:00:05,200"


def test_merge_ocr_and_asr_cues_keeps_ocr_primary_and_fills_unsubtitled_gaps():
    ocr_cues = [
        SrtCue(index=1, start="00:00:01,000", end="00:00:03,000", text="OCR台词一"),
        SrtCue(index=2, start="00:00:08,000", end="00:00:10,000", text="OCR台词二"),
    ]
    asr_cues = [
        # Overlaps heavily with OCR cue 1 -> discarded in favor of OCR
        SrtCue(index=1, start="00:00:01,200", end="00:00:02,900", text="ASR重复"),
        # Unsubtitled voiceover in 00:04-00:06 -> preserved
        SrtCue(index=2, start="00:00:04,000", end="00:00:06,500", text="旁白补充"),
    ]
    merged = ocr_hardsub.merge_ocr_and_asr_cues(ocr_cues, asr_cues)
    assert [c.index for c in merged] == [1, 2, 3]
    assert [c.text for c in merged] == ["OCR台词一", "旁白补充", "OCR台词二"]


def test_config_and_auth_schemas_support_ocr_providers():
    assert parse_asr_provider("hardsub_ocr") == "hardsub_ocr"
    assert parse_asr_provider("hybrid_ocr") == "hybrid_ocr"
    pref = AsrPreference(provider="hardsub_ocr")
    assert pref.provider == "hardsub_ocr"
    settings_obj = AsrSettings(provider="hybrid_ocr", groqAvailable=False, ocrAvailable=True)
    assert settings_obj.ocrAvailable is True


def test_extract_hardsub_srt_cues_end_to_end_with_ffmpeg_and_rapidocr(tmp_path: Path):
    assert ocr_hardsub.is_ocr_available() is True

    # Build a crisp 3-second synthetic video (640x360):
    # 0.0s..1.5s = "HELLO WORLD", 1.5s..3.0s = "SECOND LINE" in bottom subtitle band
    font_candidates = [
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    font_path = next((p for p in font_candidates if p.is_file()), None)
    font = (
        ImageFont.truetype(str(font_path), 34)
        if font_path is not None
        else ImageFont.load_default()
    )

    frame_paths: list[Path] = []
    for idx, label in enumerate(["HELLO WORLD", "SECOND LINE"]):
        img = Image.new("RGB", (640, 360), color=(18, 22, 30))
        draw = ImageDraw.Draw(img)
        draw.rectangle([80, 290, 560, 342], fill=(0, 0, 0))
        draw.text((190, 296), label, fill=(255, 255, 255), font=font)
        fp = tmp_path / f"card_{idx}.png"
        img.save(fp)
        frame_paths.append(fp)

    video_path = tmp_path / "hardsub_sample.mp4"
    ffmpeg_bin = resolve_ffmpeg_bin()
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-loop",
            "1",
            "-t",
            "1.6",
            "-i",
            str(frame_paths[0]),
            "-loop",
            "1",
            "-t",
            "1.6",
            "-i",
            str(frame_paths[1]),
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]",
            "-map",
            "[v]",
            "-r",
            "10",
            "-c:v",
            "libx264",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert video_path.is_file()

    cues = asyncio.run(
        ocr_hardsub.extract_hardsub_srt_cues(
            video_path,
            fps=2.5,
            roi_bottom_pct=0.25,
            roi_margin_bottom_pct=0.0,
            min_confidence=0.5,
        )
    )
    assert len(cues) == 2
    assert "HELLO" in cues[0].text.upper()
    assert "SECOND" in cues[1].text.upper()
