"""Non-speech captions are not read aloud, and a cue with no audio no longer aborts the whole video."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import narration
from backend.app.modules.narration import narration_draft
from backend.app.modules.narration import narration_render
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_gemini
from backend.app.modules.tts import tts_omnivoice

CLIP = bytes([5, 0]) * 12000  # 0.5 s of 24 kHz mono PCM


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(Cười)", ""),
        ("(Tiếng súng)", ""),
        ("[Nhạc]", ""),
        ("（笑）", ""),
        ("【BGM】", ""),
        ("ー", ""),
        ("ーー…", ""),
        ("♪", ""),
        ("-", ""),
        ("(Cười) Thật à?", "Thật à?"),
        ("Anh ấy (nói nhỏ) đi rồi", "Anh ấy đi rồi"),
        ("♪ La la ♪", "La la"),
        ("スーパー", "スーパー"),
        ("Ừ", "Ừ"),
        ("1", "1"),
        ("여보세요", "여보세요"),
    ],
)
def test_speakable_text_drops_non_speech_captions(raw, expected):
    assert narration_draft.speakable_text(raw) == expected
    assert narration_draft._has_speakable_text(raw) is bool(expected)


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))

    async def fake_media(*args, **kwargs):
        args[-1].write_bytes(b"mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)
    task = SimpleNamespace(id=uuid4(), duration=4, file_name="TT1.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None)
    market = SimpleNamespace(id=uuid4(), code="VI", chars_per_second=15.0)
    return task, market


def _lines():
    return [
        {"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "(Cười)"},
        {"group": 1, "start": 1000, "end": 2000, "speaker": 1, "text": "(Cười) Thật à?"},
        {"group": 2, "start": 2000, "end": 3000, "speaker": 2, "text": "Vâng."},
    ]


@pytest.mark.asyncio
async def test_render_reads_only_the_spoken_part_of_captions(tmp_path, monkeypatch):
    task, market = _setup(tmp_path, monkeypatch)
    seen = []

    async def fake_synth(*, text, **kwargs):
        seen.append(text)
        return CLIP

    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth)
    draft = {"provider": "gemini_tts", "voices": {"1": "male", "2": "female"},
             "voiceIds": {"male": "Puck", "female": "Kore"}, "model": "gemini-2.5-flash-preview-tts",
             "rate": 1.0, "lines": _lines()}
    await narration.render(task, market, draft, gemini_api_key="AQ.fake-key")
    assert sorted(seen) == ["Thật à?", "Vâng."]


def _omnivoice_draft():
    return {"provider": "omnivoice", "voices": {"1": "male", "2": "female"}, "rate": 1.0, "lines": _lines()}


@pytest.mark.asyncio
async def test_omnivoice_batch_cue_without_audio_is_flagged_not_fatal(tmp_path, monkeypatch):
    task, market = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", 4)

    async def fake_register(**kwargs):
        return ""

    sent = []

    async def fake_batch(*, items, **kwargs):
        sent.extend(item["text"] for item in items)
        return [b"" if item["text"] == "Vâng." else CLIP for item in items]

    monkeypatch.setattr(tts_omnivoice, "register_omnivoice_voice", fake_register)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)
    await narration.render(task, market, _omnivoice_draft(), omnivoice_api_url="http://gpu.example:8880")

    assert sorted(sent) == ["Thật à?", "Vâng."]
    assert narration.output_path(task, market).read_bytes() == b"mp3"
    report = narration.load_qc_report(task, market)
    flagged = [c for c in report["cues"] if c["reason"] == "empty"]
    assert [(c["start"], c["status"]) for c in flagged] == [(2000, "flagged")]


@pytest.mark.asyncio
async def test_omnivoice_single_cue_without_audio_is_flagged_not_fatal(tmp_path, monkeypatch):
    task, market = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", 1)

    async def fake_register(**kwargs):
        return ""

    async def fake_cue(*, text, **kwargs):
        return b"" if text == "Vâng." else CLIP

    monkeypatch.setattr(tts_omnivoice, "register_omnivoice_voice", fake_register)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_cue_pcm", fake_cue)
    await narration.render(task, market, _omnivoice_draft(), omnivoice_api_url="http://gpu.example:8880")

    report = narration.load_qc_report(task, market)
    assert [c["start"] for c in report["cues"] if c["reason"] == "empty"] == [2000]
