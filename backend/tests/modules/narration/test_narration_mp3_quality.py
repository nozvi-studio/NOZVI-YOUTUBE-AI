"""The narration MP3 feeds the final render, so it must not use FFmpeg's low default bitrate.

Without -b:a, libmp3lame encodes 24 kHz mono at 32 kbps, which sounds harsh after the
render re-encodes it to AAC.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import narration
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_gemini

CLIP = bytes([5, 0]) * 12000


@pytest.mark.asyncio
async def test_narration_mp3_is_encoded_at_128k(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    calls = []

    async def fake_media(*args, **kwargs):
        calls.append(args)
        args[-1].write_bytes(b"mp3")

    async def fake_synth(**kwargs):
        return CLIP

    monkeypatch.setattr(speaker_review, "command", fake_media)
    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth)
    task = SimpleNamespace(id=uuid4(), duration=4, file_name="TT1.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None)
    market = SimpleNamespace(id=uuid4(), code="VI", chars_per_second=15.0)
    draft = {"provider": "gemini_tts", "voices": {"1": "male"}, "voiceIds": {"male": "Puck"},
             "model": "gemini-2.5-flash-preview-tts", "rate": 1.0,
             "lines": [{"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "Xin chào."}]}

    await narration.render(task, market, draft, gemini_api_key="AQ.fake-key")

    encode = [args for args in calls if "libmp3lame" in args]
    assert len(encode) == 1
    args = list(encode[0])
    assert args[args.index("-b:a") + 1] == "128k"
