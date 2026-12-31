"""The local vina-tts server: what is sent to it, and what the user reads when it does not answer."""

import json

import httpx
import pytest

from backend.app.modules.tts import tts_vina
from backend.app.modules.tts.tts_common import TtsEngineError

URL = "http://127.0.0.1:8088"


async def _speak(handler, **kwargs):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await tts_vina.synthesize_vina_pcm(
            client=client, api_url=URL, **{"text": "안녕하세요", "language": "ko", "voice": "F2", **kwargs}
        )


@pytest.mark.asyncio
async def test_request_asks_for_24k_pcm():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(200, content=b"\x01\x00\x02\x00")

    assert await _speak(handler) == b"\x01\x00\x02\x00"
    assert sent == {
        "path": "/v1/audio/speech", "input": "안녕하세요", "voice": "F2", "language": "ko",
        "response_format": "pcm", "speed": 1.0, "seed": 7, "loudness": None,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(("asked", "sent"), [(4.0, 2.5), (0.1, 0.5), (1.2, 1.2)])
async def test_speed_stays_within_what_the_server_accepts(asked, sent):
    speeds = []

    def handler(request):
        speeds.append(json.loads(request.content)["speed"])
        return httpx.Response(200, content=b"\x01\x00")

    await _speak(handler, speed=asked)
    assert speeds == [sent]


@pytest.mark.asyncio
async def test_stopped_server_gives_one_clear_message():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(TtsEngineError) as err:
        await _speak(handler)
    assert str(err.value) == "Không kết nối được vina-tts trên máy này. Hãy đóng app rồi mở lại."


@pytest.mark.asyncio
async def test_missing_language_model_says_to_install():
    with pytest.raises(TtsEngineError) as err:
        await _speak(lambda _r: httpx.Response(409, json={"error": {"message": "x"}}))
    assert str(err.value) == "Máy này chưa cài đủ vina-tts. Hãy mở setup-nozvi.bat để cài phần còn thiếu."


@pytest.mark.asyncio
async def test_a_refused_line_is_told_apart_from_a_broken_server():
    with pytest.raises(tts_vina.LineRefusedError):
        await _speak(lambda _r: httpx.Response(400))
    with pytest.raises(TtsEngineError) as err:
        await _speak(lambda _r: httpx.Response(500))
    assert not isinstance(err.value, tts_vina.LineRefusedError)


@pytest.mark.asyncio
async def test_waits_for_a_server_that_is_still_starting(monkeypatch):
    answers = [False, False, True]

    async def is_up(_url):
        return answers.pop(0)

    monkeypatch.setattr(tts_vina, "_is_up", is_up)
    await tts_vina.wait_until_up(URL, seconds=5, every=0)
    assert answers == []


@pytest.mark.parametrize(
    ("name", "gender", "voice"),
    [("Puck", "male", "M1"), ("F3", "male", "M1"), ("m4", "male", "M4"), (None, "female", "F1"), ("F5", "female", "F5")],
)
def test_voice_of_another_provider_falls_back(name, gender, voice):
    assert tts_vina.voice_or_default(name, gender) == voice


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "ready"),
    [
        (httpx.Response(200, json={"speech": {"ready": True}}), True),
        (httpx.Response(200, json={"speech": {"ready": False}}), False),
        (httpx.Response(200, text="another program"), False),
        (httpx.Response(500), False),
        (None, False),
    ],
)
async def test_ready_only_with_the_language_model(monkeypatch, answer, ready):
    def handler(request):
        if answer is None:
            raise httpx.ConnectError("refused")
        return answer

    real = httpx.AsyncClient
    monkeypatch.setattr(
        tts_vina.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    assert await tts_vina.is_ready(URL) is ready
