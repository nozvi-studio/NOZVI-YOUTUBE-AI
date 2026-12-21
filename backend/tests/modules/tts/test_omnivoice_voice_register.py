"""Registering a reference voice must wait for the OmniVoice server and never fail silently.

A worker that resumes a job right after launch can reach the server before its model is
loaded. Returning an empty voice id there made a whole video speak in a random voice.
"""

import httpx
import pytest

from backend.app.modules.tts import tts_common
from backend.app.modules.tts import tts_omnivoice

URL = "http://127.0.0.1:8880"


def _ref(tmp_path):
    path = tmp_path / "ref.wav"
    path.write_bytes(b"RIFF-fake")
    return path


async def _register(tmp_path, handler, **kwargs):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await tts_omnivoice.register_omnivoice_voice(
            client=client,
            api_url=URL,
            api_key="",
            ref_audio_path=_ref(tmp_path),
            ref_text="xin chao",
            retry_interval_s=0.0,
            **kwargs,
        )


@pytest.mark.asyncio
async def test_waits_for_a_server_that_is_still_starting(tmp_path):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) < 3:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"voice_id": "v-1"})

    assert await _register(tmp_path, handler) == "v-1"
    assert calls == ["/v1/voices/register"] * 3


@pytest.mark.asyncio
async def test_waits_while_the_server_answers_unavailable(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, text="loading")
        return httpx.Response(200, json={"voice_id": "v-2"})

    assert await _register(tmp_path, handler) == "v-2"


@pytest.mark.asyncio
async def test_gives_up_with_a_clear_error_when_the_server_never_starts(tmp_path):
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(tts_common.TtsEngineError, match="chưa sẵn sàng"):
        await _register(tmp_path, handler, ready_timeout_s=0.05)


@pytest.mark.asyncio
async def test_registration_error_is_raised_without_waiting(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(500, json={"detail": "whisper model unavailable"})

    with pytest.raises(tts_common.TtsEngineError, match="whisper model unavailable"):
        await _register(tmp_path, handler, ready_timeout_s=30)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_answer_without_voice_id_is_an_error(tmp_path):
    def handler(request):
        return httpx.Response(200, json={})

    with pytest.raises(tts_common.TtsEngineError):
        await _register(tmp_path, handler)
