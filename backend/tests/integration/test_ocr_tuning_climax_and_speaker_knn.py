"""Phase 3 backend: Chinese hardsub OCR tuning + srt_score, climax voice, KNN voice
borrowing and ECAPA gender model / F0 identification."""

import asyncio
from pathlib import Path
import subprocess
from types import SimpleNamespace
from uuid import uuid4
import wave

import numpy as np
import pytest

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.speakers import climax_voice
from backend.app.modules.ocr import ocr_hardsub
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.speakers import speaker_identity
from backend.app.modules.tts import tts_engines
from backend.app.modules.tts import tts_qc
from backend.app.shared.srt_utils import SrtCue, render_srt_cues


# --------------------------------------------------------------------------- 3.1 config


def test_normalize_ocr_config_clamps_sorts_and_limits_bands():
    cfg = ocr_quality.normalize_ocr_config({
        "bands": [
            {"x": 0, "y": 80, "w": 100, "h": 15},
            {"x": -5, "y": 5, "w": 200, "h": 10},
            {"x": 10, "y": 50, "w": 50, "h": 1},
            {"x": 0, "y": 60, "w": 100, "h": 10},
            {"x": "bad"},
        ],
        "boxguard": False,
        "fps": 99,
        "minConfidence": 0.1,
    })
    assert [b["y"] for b in cfg["bands"]] == [5.0, 50.0, 80.0]
    assert cfg["bands"][0] == {"x": 0.0, "y": 5.0, "w": 100.0, "h": 10.0}
    assert cfg["bands"][1]["h"] == ocr_quality.MIN_BAND_PCT
    assert cfg["boxguard"] is False and cfg["edgetrim"] is True
    assert cfg["fps"] == 6.0 and cfg["minConfidence"] == 0.3
    assert ocr_quality.normalize_ocr_config(None) == ocr_quality.DEFAULT_OCR_CONFIG
    assert ocr_quality.is_default_ocr_config({"bands": []})
    tuning = ocr_quality.tuning_from_config({"ocrRoi": {"x": 0, "y": 70, "w": 100, "h": 20}, "recheck": False})
    assert tuning.bands == (ocr_quality.Band(0.0, 70.0, 100.0, 20.0),) and tuning.recheck is False


def test_band_pixels_and_layout_are_even_and_inside_frame():
    bands = (ocr_quality.Band(0, 5, 100, 12), ocr_quality.Band(0, 80, 100, 15))
    (cx, cy, cw, ch), (ow, oh), rects = ocr_hardsub.compute_band_layout(1080, 1920, bands, max_width=720)
    assert cy == 96 and cy + ch <= 1920 and cw == 1080
    assert ow == 720 and ow % 2 == 0 and oh % 2 == 0
    assert rects[0][1] == 0 and rects[1][1] + rects[1][3] <= oh
    assert ocr_quality.default_bands(0.24, 0.02) == (ocr_quality.Band(0.0, 74.0, 100.0, 24.0),)


# --------------------------------------------------------------------------- 3.1 boxes


def _box(x0, y0, x1, y1, text, score=0.95):
    return ocr_quality.OcrBox(x0, y0, x1, y1, text, score)


def test_boxguard_drops_cut_edge_text_and_size_outliers():
    boxes = [
        _box(200, 40, 520, 80, "我们走吧"),          # subtitle line
        _box(260, 0, 400, 30, "招牌", 0.8),           # touches top edge -> cut scene text
        _box(600, 45, 640, 55, "小字", 0.9),          # far too small
        _box(100, 20, 700, 120, "巨大标题", 0.9),     # far too tall
    ]
    kept = ocr_quality.apply_boxguard(boxes, 720, 140)
    assert [b.text for b in kept] == ["我们走吧"]


def test_edgetrim_removes_isolated_edge_fragments_and_junk_glyphs():
    line = [_box(10, 40, 30, 80, "丨"), _box(200, 40, 520, 80, "你好呀"), _box(700, 40, 715, 80, "l")]
    assert [b.text for b in ocr_quality.edgetrim_line(line)] == ["你好呀"]
    assert ocr_quality.edgetrim_text("丨你好呀|") == "你好呀"
    assert ocr_quality.edgetrim_text("l你好") == "你好"
    assert ocr_quality.edgetrim_text("1号车来了") == "1号车来了"
    assert ocr_quality.edgetrim_text("你来了？") == "你来了？"
    assert ocr_quality.edgetrim_text("HELLO |") == "HELLO |"  # non-CJK untouched


def test_filter_boxes_detailed_with_guards_returns_confidence():
    raw = [
        [[[200, 40], [520, 40], [520, 80], [200, 80]], "我们走吧", 0.9],
        [[[530, 40], [600, 40], [600, 80], [530, 80]], "丨", 0.7],
    ]
    text, conf = ocr_hardsub.filter_ocr_boxes_detailed(raw, 720, 140, boxguard=True, edgetrim=True)
    assert text == "我们走吧" and conf == pytest.approx(0.9)
    # Legacy wrapper keeps the old behaviour (joins every box).
    assert ocr_hardsub.filter_ocr_boxes(raw, 720, 140) == "我们走吧丨"


# --------------------------------------------------------------------------- 3.1 language


def test_zh_language_score_prefers_common_text():
    good = ocr_quality.zh_language_score("我们今天去哪里吃饭")
    garbled = ocr_quality.zh_language_score("鬯戠嚟夔")
    assert good is not None and garbled is not None and good > garbled + 0.3
    assert ocr_quality.zh_language_score("HELLO WORLD") is None
    traditional = ocr_quality.zh_language_score("我們今天去哪裡吃飯")
    assert traditional is not None and traditional > 0.7


def test_pick_variant_uses_plausibility_only_for_near_ties():
    variants = ["我们走吧"] * 3 + ["我们赱吧"] * 3
    assert ocr_quality.pick_variant(variants, zh_check=True) == "我们走吧"
    dominant = ["我们赱吧"] * 8 + ["我们走吧"] * 2
    assert ocr_quality.pick_variant(dominant, zh_check=True) == "我们赱吧"
    assert ocr_quality.pick_variant(["AB", "ABC", "ABC"], zh_check=False) == "ABC"


def test_merge_detailed_keeps_evidence_and_scores():
    obs = [(i * 400, "我们走吧", 0.95) for i in range(6)] + [(2400, "", None)] + [
        (2800 + i * 400, "鬯戠嚟夔", 0.62) for i in range(3)
    ]
    detailed = ocr_hardsub.merge_ocr_observations_detailed(obs, frame_step_ms=400, zh_check=True)
    assert [c.text for c, _ in detailed] == ["我们走吧", "鬯戠嚟夔"]
    assert len(detailed[0][1].confidences) == 6
    records = ocr_hardsub.score_ocr_cues(detailed)
    assert records[0]["score"] >= 80 and records[1]["score"] < ocr_quality.LOW_SCORE_THRESHOLD
    assert "unusual_characters" in records[1]["flags"] and "low_ocr_confidence" in records[1]["flags"]
    # Legacy 2-tuple observations still work.
    assert ocr_hardsub.merge_ocr_observations_to_cues([(0, "HI THERE"), (400, "HI THERE")], frame_step_ms=400)


def test_score_cue_and_summary():
    ok, flags = ocr_quality.score_cue("我们走吧", duration_ms=1500, ocr_confidence=0.96, consensus=1.0, language_score=0.98)
    assert ok >= 90 and flags == []
    bad, flags = ocr_quality.score_cue("哈", duration_ms=300, asr_probability=0.2, no_speech_prob=0.9)
    assert bad < 40 and {"low_asr_confidence", "maybe_no_speech", "timing_suspect"} <= set(flags)
    summary = ocr_quality.summarize([
        {"start": 0, "end": 1000, "score": 90},
        {"start": 1000, "end": 4000, "score": 40},
        {"start": 4000, "end": 5000, "score": None},
    ])
    assert summary == {"score": 52, "cueCount": 3, "lowCount": 1, "threshold": ocr_quality.LOW_SCORE_THRESHOLD}


def test_score_srt_text_mixes_ocr_and_asr_and_persists(tmp_path):
    srt = render_srt_cues([
        SrtCue(1, "00:00:00,000", "00:00:01,500", "我们走吧"),
        SrtCue(2, "00:00:02,000", "00:00:03,000", "你好"),
    ])
    ocr_records = [{"start": 0, "end": 1500, "score": 88, "flags": [], "source": "ocr",
                    "digest": ocr_quality.text_digest("我们走罢")}]
    chunk = SimpleNamespace(start_ms=1000, transcript_json={"segments": [
        {"start": 1.0, "end": 2.0, "avg_logprob": -0.1, "no_speech_prob": 0.01}]})
    segments = ocr_quality.asr_segments_from_chunks([chunk])
    assert segments == [(2000, 3000, -0.1, 0.01)]
    scores = ocr_quality.score_srt_text(srt, ocr_records=ocr_records, asr_segments=segments)
    assert scores[0]["source"] == "ocr" and "edited" in scores[0]["flags"]
    assert scores[1]["source"] == "asr" and scores[1]["score"] >= 70

    srt_path = tmp_path / "clip.srt"
    srt_path.write_text(srt, encoding="utf-8")
    summary = ocr_quality.write_scores(srt_path, engine="hybrid_ocr", cue_scores=scores)
    assert summary["engine"] == "hybrid_ocr" and summary["cueCount"] == 2
    assert ocr_quality.score_path(srt_path).name == "clip.score.json"
    stored = ocr_quality.read_scores(srt_path)
    matched = ocr_quality.attach_scores_to_cues(stored, [(1, 0, 1500, "我们走吧"), (2, 2000, 3000, "您好"), (3, 5000, 6000, "x")])
    assert matched[0]["score"] == 88 and matched[1]["edited"] is True and matched[2]["score"] is None


# --------------------------------------------------------------------------- 3.1 real OCR


def _make_two_position_video(tmp_path: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    font_path = next((p for p in candidates if p.is_file()), None)
    font = ImageFont.truetype(str(font_path), 34) if font_path else ImageFont.load_default()
    frames = []
    # Subtitle at the TOP in the first card, at the BOTTOM in the second (position change).
    for idx, (label, y) in enumerate([("HELLO WORLD", 20), ("SECOND LINE", 296)]):
        img = Image.new("RGB", (640, 360), color=(18, 22, 30))
        draw = ImageDraw.Draw(img)
        draw.rectangle([80, y - 6, 560, y + 46], fill=(0, 0, 0))
        draw.text((190, y), label, fill=(255, 255, 255), font=font)
        fp = tmp_path / f"card_{idx}.png"
        img.save(fp)
        frames.append(fp)
    video = tmp_path / "two_positions.mp4"
    proc = subprocess.run(
        [resolve_ffmpeg_bin(), "-nostdin", "-v", "error", "-y",
         "-loop", "1", "-t", "1.6", "-i", str(frames[0]),
         "-loop", "1", "-t", "1.6", "-i", str(frames[1]),
         "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]",
         "-map", "[v]", "-r", "10", "-c:v", "libx264", str(video)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return video


@pytest.mark.skipif(not ocr_hardsub.is_ocr_available(), reason="rapidocr-onnxruntime not installed")
def test_multiband_ocr_reads_subtitles_in_both_positions(tmp_path):
    video = _make_two_position_video(tmp_path)
    tuning = ocr_quality.tuning_from_config({
        "bands": [{"x": 0, "y": 0, "w": 100, "h": 22}, {"x": 0, "y": 76, "w": 100, "h": 24}],
        "minConfidence": 0.5,
        "fps": 2.5,
    })
    cues, records = asyncio.run(ocr_hardsub.extract_hardsub_srt_detailed(video, tuning=tuning))
    texts = [c.text.upper() for c in cues]
    assert len(cues) == 2 and "HELLO" in texts[0] and "SECOND" in texts[1]
    assert len(records) == 2 and all(isinstance(r["score"], int) for r in records)

    # The legacy single bottom band misses the top subtitle.
    legacy = asyncio.run(ocr_hardsub.extract_hardsub_srt_cues(video, fps=2.5, roi_bottom_pct=0.24, min_confidence=0.5))
    assert len(legacy) == 1 and "SECOND" in legacy[0].text.upper()

    frame = ocr_hardsub.grab_frame_bgr(video, 0.5)
    preview = ocr_hardsub.ocr_frame_bands(
        frame, tuning.bands, engine=ocr_hardsub._get_rapidocr_engine(),
        min_confidence=0.5, boxguard=True, edgetrim=True,
    )
    assert "HELLO" in preview[0]["text"].upper() and preview[1]["text"] == ""
    box = preview[0]["boxes"][0]
    assert 0 <= box["y"] < 22 and box["w"] > 10


def test_static_text_in_one_band_is_suppressed(tmp_path, monkeypatch):
    """A sign that never changes in band 0 is dropped after max_static_ms; band 1 subtitles stay."""
    video = _make_two_position_video(tmp_path)

    class FakeEngine:
        def __init__(self):
            self.calls = 0

        def __call__(self, img):
            self.calls += 1
            h, w = img.shape[:2]
            box = [[w * 0.3, h * 0.3], [w * 0.7, h * 0.3], [w * 0.7, h * 0.7], [w * 0.3, h * 0.7]]
            return ([[box, "LOGO TEXT", 0.99]], None)

    obs, frames, runs = ocr_hardsub._extract_observations_sync(
        video, width=640, height=360, duration_sec=3.2, fps=5.0,
        roi_bottom_pct=0.24, roi_margin_bottom_pct=0.0, max_width=640,
        diff_threshold=0.0, min_confidence=0.5, engine=FakeEngine(), cancel_event=None,
        on_progress_sync=None,
        bands=(ocr_quality.Band(0, 0, 100, 22), ocr_quality.Band(0, 76, 100, 24)),
        max_static_ms=1000,
    )
    early = [t for ts, t, _ in obs if ts < 1000]
    late = [t for ts, t, _ in obs if ts > 1400]
    assert all(t == "LOGO TEXT\nLOGO TEXT" for t in early)
    assert all(t == "" for t in late)


# --------------------------------------------------------------------------- 3.2 climax


def _write_wav(path: Path, segments: list[tuple[float, float, float, float]], total_sec: float) -> None:
    rate = 16000
    audio = np.zeros(int(total_sec * rate), dtype=np.float32)
    for start, end, freq, amp in segments:
        t = np.arange(int((end - start) * rate)) / rate
        # Harmonic "voice" with vibrato so Praat finds a stable pitch.
        f = freq * (1 + 0.01 * np.sin(2 * np.pi * 5 * t))
        phase = 2 * np.pi * np.cumsum(f) / rate
        sig = sum(np.sin(k * phase) / k for k in range(1, 6))
        a = int(start * rate)
        audio[a : a + len(sig)] = amp * sig / np.max(np.abs(sig))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((audio * 32767).astype("<i2").tobytes())


def test_climax_detection_flags_loud_high_line(tmp_path):
    wav = tmp_path / "speech.wav"
    calm = [(i * 2.0, i * 2.0 + 1.5, 130.0, 0.08) for i in range(6)]
    shout = (12.0, 13.5, 230.0, 0.7)
    _write_wav(wav, calm + [shout], 14.0)
    rows = [{"start": int(s * 1000), "end": int(e * 1000), "speaker": 1, "original": "好的"} for s, e, _, _ in calm]
    rows.append({"start": 12000, "end": 13500, "speaker": 1, "original": "住手！"})
    annotated = climax_voice.annotate_rows(rows, wav)
    scores = [r["climaxScore"] for r in annotated]
    assert scores[-1] >= 0.6 and max(scores[:-1]) < 0.4
    # Text only (no audio): an exclamation alone never crosses the default threshold.
    assert climax_voice.annotate_rows(rows, None)[-1]["climaxScore"] < 0.6


def test_climax_line_decision_config_and_helpers():
    cfg = climax_voice.normalize_climax_config({"enabled": True, "threshold": 2, "edge": {"pitchHz": 99}, "gainDb": "x"})
    assert cfg["threshold"] == 0.95 and cfg["gainDb"] == 2.0
    assert cfg["refAudio"] == {"male": "", "female": ""}
    cfg = climax_voice.normalize_climax_config({"enabled": True})
    line = {"climaxScore": 0.7}
    assert climax_voice.is_climax_line(line, cfg)
    assert not climax_voice.is_climax_line(line, {**cfg, "enabled": False})
    assert climax_voice.is_climax_line({"climaxScore": 0.1, "climax": True, "climaxManual": True}, {"enabled": False})
    assert not climax_voice.is_climax_line({"climaxScore": 0.9, "climax": False, "climaxManual": True}, cfg)
    assert climax_voice.role_for_line("male", line, cfg) == "male_climax"
    assert climax_voice.base_role("female_climax") == "female"
    pcm = (np.sin(np.linspace(0, 200, 24000)) * 0.8 * 32767).astype("<i2").tobytes()
    louder = np.frombuffer(climax_voice.apply_gain_pcm(pcm, 6.0), dtype="<i2")
    assert np.max(np.abs(louder)) <= 32767 * 0.95 and len(louder) == 24000


def test_qc_relaxes_shrill_and_pitch_for_climax_only():
    flagged = {"status": "flagged", "reason": "shrill", "finalReason": "shrill"}
    relaxed = tts_qc.relax_for_climax(flagged)
    assert relaxed["status"] == "recovered" and relaxed["climaxRelaxed"] == "shrill" and relaxed["climax"]
    drift = tts_qc.relax_for_climax({"status": "flagged", "finalReason": "voice_drift"})
    assert drift["status"] == "flagged"


def test_voice_sample_slots_accept_climax(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    assert tts_engines.voice_sample_path(uuid4(), "male_climax").name == "male_climax.wav"
    with pytest.raises(tts_engines.TtsEngineError):
        tts_engines.voice_sample_path(uuid4(), "robot")


def test_market_response_normalizes_climax_config():
    from backend.app.schemas.market import MarketResponse

    fields = MarketResponse.model_fields
    assert "tts_climax_config" in fields
    validator = MarketResponse._normalize_climax
    assert validator(None)["enabled"] is False
    assert validator({"enabled": True, "threshold": 0.5})["threshold"] == 0.5


def test_narration_edit_keeps_manual_climax_flag():
    from backend.app.modules.narration import narration

    draft = {"lines": [{"group": 0, "index": 1, "start": 0, "end": 2000, "text": "a", "speaker": 1,
                        "speakers": [1], "warnings": [], "confirmed": True, "climaxScore": 0.8}],
             "voices": {"1": "male", "2": "female"}}
    edits = narration.Edits(version=1, voices={1: "male", 2: "female"}, lines=[
        narration.Line(group=0, start=0, end=1000, text="a", speaker=1, confirmed=True, climax=False),
        narration.Line(group=0, start=1000, end=2000, text="b", speaker=1, confirmed=True),
    ])
    out = narration.edit(draft, edits)["lines"]
    assert out[0]["climax"] is False and out[0]["climaxManual"] is True
    assert "climaxManual" not in out[1] and out[1]["climaxScore"] == 0.8


# --------------------------------------------------------------------------- 3.2 / 3.3 identity


def test_decide_gender_combines_model_and_f0():
    assert speaker_identity.decide_gender(1, None) == (1, speaker_identity.F0_CONFIDENCE, "f0")
    assert speaker_identity.decide_gender(0, None) == (0, 0.0, "f0")
    role, conf, method = speaker_identity.decide_gender(0, 0.9)
    assert (role, method) == (1, "ecapa_gender") and conf == pytest.approx(0.8)
    # A confident model overrides F0; a weak one does not.
    assert speaker_identity.decide_gender(1, 0.05)[0:3:2] == (2, "ecapa_gender")
    assert speaker_identity.decide_gender(1, 0.4)[0:3:2] == (1, "f0")


def _unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def test_cluster_and_knn_borrowing_for_rare_characters():
    rng = np.random.default_rng(0)
    male_axis, female_axis = _unit(rng.normal(size=16)), _unit(rng.normal(size=16))
    emb = {
        1: _unit(male_axis + 0.05 * rng.normal(size=16)),
        2: _unit(female_axis + 0.05 * rng.normal(size=16)),
        3: _unit(male_axis + 0.1 * rng.normal(size=16)),     # rare, undecided -> borrows male
        4: _unit(male_axis + 0.02 * rng.normal(size=16)),    # over-split copy of 1
        5: _unit(rng.normal(size=16)),                        # nobody close -> stays unknown
    }
    chars = {
        1: dict(role=1, confidence=0.8, method="f0", durationMs=60000, rare=False, cluster=1, borrowedFrom=None),
        2: dict(role=2, confidence=0.8, method="f0", durationMs=50000, rare=False, cluster=2, borrowedFrom=None),
        3: dict(role=0, confidence=0.0, method="f0", durationMs=1500, rare=True, cluster=3, borrowedFrom=None),
        4: dict(role=0, confidence=0.0, method="f0", durationMs=9000, rare=False, cluster=4, borrowedFrom=None),
        5: dict(role=0, confidence=0.0, method="f0", durationMs=1000, rare=True, cluster=5, borrowedFrom=None),
    }
    clusters = speaker_identity.cluster_characters(emb)
    assert clusters[4] == 1 and clusters[2] == 2
    for cid, cluster in clusters.items():
        chars[cid]["cluster"] = cluster
    speaker_identity.borrow_roles(chars, emb)
    assert chars[3]["role"] == 1 and chars[3]["borrowedFrom"] in (1, 4) and chars[3]["method"] == "f0+knn"
    assert chars[4]["role"] == 1 and chars[4]["borrowedFrom"] == 1
    assert chars[5]["role"] == 0 and chars[5]["borrowedFrom"] is None
    assert chars[1]["borrowedFrom"] is None


def test_row_level_knn_resolves_unknown_lines():
    rng = np.random.default_rng(1)
    male, female = _unit(rng.normal(size=8)), _unit(rng.normal(size=8))
    rows = [{"speaker": 1, "warnings": []}, {"speaker": 1, "warnings": []}, {"speaker": 2, "warnings": []},
            {"speaker": 0, "warnings": ["Cần nghe lại để chọn giọng đọc"]},
            {"speaker": 0, "warnings": ["Nhiều người nói trong đoạn này"]}]
    emb = {0: male, 1: _unit(male + 0.05), 2: female, 3: _unit(male + 0.03), 4: male}
    assert speaker_identity.resolve_rows_by_knn(rows, emb) == 1
    assert rows[3]["speaker"] == 1 and rows[3]["roleSource"] == "knn" and rows[3]["warnings"] == []
    assert rows[4]["speaker"] == 0


def test_identify_falls_back_to_f0_without_gender_model(monkeypatch):
    async def _no_sb(wav, people):
        return None

    monkeypatch.setattr(speaker_identity, "run_gender_model", _no_sb)
    people = [{"id": 1, "spans": [[0, 8000]], "duration": 8000}, {"id": 2, "spans": [[9000, 9500]], "duration": 500}]
    rows = [{"character": 1, "start": 0, "end": 4000}, {"character": 1, "start": 4000, "end": 8000},
            {"character": 1, "start": 8000, "end": 8800}, {"character": 2, "start": 9000, "end": 9500}]
    mapping, chars, engine = asyncio.run(speaker_identity.identify(
        people, rows, wav=None, f0_mapping={1: 2, 2: 0}, manual={2: 1}))
    assert engine == "f0" and mapping == {1: 2, 2: 1}
    assert chars[0]["gender"] == "female" and chars[0]["genderMethod"] == "f0" and chars[0]["lineCount"] == 3
    assert chars[1]["genderMethod"] == "manual" and chars[1]["rare"] is True


def test_gender_model_probability_used_when_available(monkeypatch):
    async def _sb(wav, people):
        return {"engine": "ecapa_gender", "people": {"1": {"probMale": 0.97}, "2": {"probMale": None}}}

    monkeypatch.setattr(speaker_identity, "run_gender_model", _sb)
    # CAM++ speaker embeddings: character 2 sounds like character 1.
    monkeypatch.setattr(speaker_identity, "character_embeddings",
                        lambda wav, people: {1: _unit([1.0, 0.0]), 2: _unit([0.99, 0.05])})
    people = [{"id": 1, "spans": [[0, 9000]], "duration": 9000}, {"id": 2, "spans": [[9000, 9600]], "duration": 600}]
    rows = [{"character": 1, "start": i * 1000, "end": i * 1000 + 900} for i in range(8)]
    rows.append({"character": 2, "start": 9000, "end": 9600})
    mapping, chars, engine = asyncio.run(speaker_identity.identify(
        people, rows, wav=Path("unused.wav"), f0_mapping={1: 0, 2: 0}))
    assert engine == "ecapa_gender" and mapping == {1: 1, 2: 1}
    assert chars[0]["genderMethod"] == "ecapa_gender" and chars[0]["probMale"] == 0.97
    assert chars[1]["borrowedFrom"] == 1 and chars[1]["genderMethod"] == "f0+knn"


def test_gender_engine_status_reports_fallback(monkeypatch):
    monkeypatch.setenv("GENDER_DISABLED", "1")
    speaker_identity.gender_python.cache_clear()
    try:
        status = speaker_identity.engine_status()
    finally:
        speaker_identity.gender_python.cache_clear()
    assert status["genderModelAvailable"] is False and status["genderFallback"] == "f0"


# --------------------------------------------------------------------------- endpoints


class _Result:
    def __init__(self, items):
        self.items = items

    def scalar_one_or_none(self):
        return self.items[0] if self.items else None

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self.items))


class _FakeDb:
    def __init__(self, task, batch=None):
        self.task, self.batch, self.commits = task, batch, 0

    async def execute(self, stmt):
        text = str(stmt)
        if "dub_batches" in text and "dub_tasks" not in text.split("FROM")[1].split("WHERE")[0]:
            return _Result([self.batch] if self.batch else [])
        return _Result([self.task])

    async def get(self, model, key):
        return self.task if key == self.task.id else None

    async def commit(self):
        self.commits += 1


def test_ocr_config_frame_and_score_endpoints(tmp_path, monkeypatch):
    from backend.app.modules.ocr import router as ep
    from backend.app.modules.pipeline import batch_state
    from backend.app.modules.speakers import speaker_review

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(batch_state, "emit_task_update", _noop)
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    video = _make_two_position_video(tmp_path)
    srt_path = tmp_path / "two_positions.srt"
    srt_path.write_text(render_srt_cues([SrtCue(1, "00:00:00,000", "00:00:01,500", "HELLO WORLD")]), encoding="utf-8")
    ocr_quality.write_scores(srt_path, engine="hardsub_ocr", cue_scores=[
        {"start": 0, "end": 1500, "score": 42, "flags": ["low_ocr_confidence"], "digest": ocr_quality.text_digest("HELLO WORLD")}])
    monkeypatch.setattr(speaker_review, "video", lambda task: video)
    monkeypatch.setattr(speaker_review, "source", lambda task: srt_path)

    owner = SimpleNamespace(id=uuid4(), role="admin")
    task = SimpleNamespace(id=uuid4(), user_id=owner.id, ocr_config=None, srt_source_engine="hardsub_ocr",
                           batch_id=uuid4(), updated_at=None, asr_provider=None)
    db = _FakeDb(task)

    got = asyncio.run(ep.get_ocr_config(task.id, owner, db))
    assert got["isDefault"] and got["defaults"]["bands"][0]["w"] == 100.0

    payload = ep.OcrConfigPayload(bands=[ep.OcrBand(x=0, y=70, w=100, h=20)], zhBigram=False)
    saved = asyncio.run(ep.put_ocr_config(task.id, payload, owner, db))
    assert not saved["isDefault"] and task.ocr_config["bands"] == [{"x": 0.0, "y": 70.0, "w": 100.0, "h": 20.0}]
    assert task.ocr_config["zhBigram"] is False

    cleared = asyncio.run(ep.delete_ocr_config(task.id, owner, db))
    assert cleared["isDefault"] and task.ocr_config is None

    frame = asyncio.run(ep.get_task_frame(task.id, 2.0, 320, owner, db))
    assert frame.media_type == "image/png" and frame.body[:4] == b"\x89PNG"
    assert frame.headers["X-Video-Width"] == "640" and frame.headers["X-Video-Height"] == "360"

    score = asyncio.run(ep.get_srt_score(task.id, False, owner, db))
    assert score["available"] and score["summary"]["lowCount"] == 1 and score["cues"][0]["score"] == 42
    assert asyncio.run(ep.get_srt_score(task.id, True, owner, db))["cues"][0]["flags"] == ["low_ocr_confidence"]

    if ocr_hardsub.is_ocr_available():
        prev = asyncio.run(ep.preview_ocr(task.id, ep.OcrPreviewRequest(
            timeSec=0.5,
            config=ep.OcrConfigPayload(bands=[ep.OcrBand(x=0, y=0, w=100, h=22)], minConfidence=0.5),
        ), owner, db))
        assert "HELLO" in prev["text"].upper() and prev["frameWidth"] == 640


def test_ocr_rerun_switches_mode_and_requeues(monkeypatch):
    from backend.app.modules.ocr import router as ep
    from backend.app.modules.pipeline import transvoice_service

    calls = {}

    async def _retry(user_id, task_id, db):
        calls["retry"] = (user_id, task_id)
        return "queued"

    monkeypatch.setattr(transvoice_service, "retry_task", _retry)
    owner = SimpleNamespace(id=uuid4(), role="user")
    task = SimpleNamespace(id=uuid4(), user_id=owner.id, ocr_config=None, asr_provider="faster_whisper")
    out = asyncio.run(ep.rerun_ocr(task.id, ep.OcrRerunRequest(
        config=ep.OcrConfigPayload(bands=[ep.OcrBand(x=0, y=75, w=100, h=20)])), owner, _FakeDb(task)))
    assert out == "queued" and task.asr_provider == "hardsub_ocr" and task.ocr_config["bands"][0]["y"] == 75.0
    asyncio.run(ep.rerun_ocr(task.id, ep.OcrRerunRequest(mode="hybrid_ocr"), owner, _FakeDb(task)))
    assert task.asr_provider == "hybrid_ocr"


def test_speaker_analysis_summary_and_reanalysis_marker(tmp_path, monkeypatch):
    from backend.app.modules.speakers import router as ep
    from backend.app.modules.speakers import speaker_review

    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), user_id=uuid4(), status="completed")
    analysis = {
        "identityVersion": speaker_identity.IDENTITY_VERSION,
        "genderEngine": "f0",
        "characters": [{"id": 1, "gender": "male"}],
        "rows": [{"speaker": 1, "climaxScore": 0.9}, {"speaker": 0}, {"speaker": 2, "roleSource": "knn"}],
    }
    summary = ep.summarize_analysis(task, analysis)
    assert summary["analyzed"] and not summary["stale"] and summary["unresolvedCount"] == 1
    assert summary["knnResolvedCount"] == 1 and summary["climaxCandidateCount"] == 1
    assert ep.summarize_analysis(task, {**analysis, "identityVersion": 0})["stale"]

    assert not speaker_review.reanalysis_requested(task)
    speaker_review.request_reanalysis(task)
    assert speaker_review.reanalysis_requested(task)
    assert ep.summarize_analysis(task, None)["reanalysisPending"] is True
