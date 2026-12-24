"""A cloned-voice render must stop when the reference voice cannot be loaded.

Before this, a failed registration was ignored and every cue was synthesized without the
reference voice, then cached and reused on resume.
"""

import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import narration
from backend.app.modules.narration import narration_cache
from backend.app.modules.narration import narration_render
from backend.app.modules.narration.narration_errors import ReviewError
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_common
from backend.app.modules.tts import tts_omnivoice

CLIP = bytes([5, 0]) * 12000


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))

    async def fake_media(*args, **kwargs):
        args[-1].write_bytes(b"mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)
    ref = tmp_path / "male.wav"
    ref.write_bytes(b"RIFF-fake")
    monkeypatch.setattr(
        narration_render.tts_voice_samples, "resolve_voice_sample_file", lambda rel: ref
    )
    task = SimpleNamespace(id=uuid4(), duration=4, file_name="TT1.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None)
    market = SimpleNamespace(id=uuid4(), code="VI", chars_per_second=15.0)
    draft = {
        "provider": "omnivoice",
        "voices": {"1": "male"},
        "refAudio": {"male": "voices/male.wav"},
        "rate": 1.0,
        "lines": [{"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "Xin chào."}],
    }
    return task, market, draft


@pytest.mark.parametrize("batch_size", [1, 4])
@pytest.mark.asyncio
async def test_render_stops_when_the_reference_voice_cannot_be_loaded(tmp_path, monkeypatch, batch_size):
    task, market, draft = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", batch_size)
    synthesized = []

    async def fail_register(**kwargs):
        raise tts_common.TtsEngineError("Máy chủ OmniVoice chưa sẵn sàng.")

    async def fake_synth(**kwargs):
        synthesized.append(kwargs)
        return CLIP

    async def fake_batch(*, items, **kwargs):
        synthesized.append(items)
        return [CLIP for _ in items]

    monkeypatch.setattr(tts_omnivoice, "register_omnivoice_voice", fail_register)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_cue_pcm", fake_synth)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)

    with pytest.raises(ReviewError, match="chưa sẵn sàng"):
        await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")
    assert synthesized == []


@pytest.mark.asyncio
async def test_render_stops_when_registration_returns_no_voice_id(tmp_path, monkeypatch):
    task, market, draft = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", 4)

    async def empty_register(**kwargs):
        return ""

    async def fake_batch(*, items, **kwargs):
        raise AssertionError("must not synthesize without the reference voice")

    monkeypatch.setattr(tts_omnivoice, "register_omnivoice_voice", empty_register)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)

    with pytest.raises(ReviewError):
        await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")


@pytest.mark.parametrize("batch_size", [1, 4])
@pytest.mark.asyncio
async def test_render_stops_when_the_voice_file_disappeared_after_queueing(tmp_path, monkeypatch, batch_size):
    task, market, draft = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", batch_size)
    monkeypatch.setattr(narration_render.tts_voice_samples, "resolve_voice_sample_file", lambda rel: None)
    synthesized = []

    async def fake_synth(**kwargs):
        synthesized.append(kwargs)
        return CLIP

    async def fake_batch(*, items, **kwargs):
        synthesized.append(items)
        return [CLIP for _ in items]

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_cue_pcm", fake_synth)
    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)

    with pytest.raises(ReviewError, match="Máy này thiếu file giọng nam của thị trường VI"):
        await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")
    assert synthesized == []


def test_cue_cache_from_before_the_fix_is_not_reused():
    # Cues cached by older builds may have been synthesized without the reference voice.
    args = dict(provider="omnivoice", model="m", voice="male", rate="1.000",
                text="Xin chào.", max_duration_ms=1000, ref_hash="abc")
    old_raw = "omnivoice|m|male|1.000|1000|abc|Xin chào."
    old_key = hashlib.sha256(old_raw.encode("utf-8")).hexdigest()[:24]
    assert narration_cache._cue_cache_key(**args) != old_key
