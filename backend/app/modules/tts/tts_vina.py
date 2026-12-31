"""Speech in 10 languages from a local vina-tts server (vina-tts-langs, built-in voices only)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time

import httpx

from backend.app.modules.tts.tts_common import TtsEngineError, VoiceGender

PROVIDER = "vina_tts"
MODEL = "vina-tts-langs-0.3.0"
# The catalog languages this model can read. It has no Filipino, Thai or Vietnamese.
LANGUAGES = frozenset({"en", "ko", "ja", "id", "es", "fr", "ar", "hi", "ru", "tr"})

# The server refuses other speeds.
MIN_SPEED, MAX_SPEED = 0.5, 2.5
# The same line sounds the same every time it is made.
SEED = 7
REQUEST_TIMEOUT_SECONDS = 120.0

NOT_RUNNING = "Không kết nối được vina-tts trên máy này. Hãy đóng app rồi mở lại."
NOT_INSTALLED = "Máy này chưa cài đủ vina-tts. Hãy mở setup-nozvi.bat để cài phần còn thiếu."


class LineRefusedError(TtsEngineError):
    """The server works but will not read this one line."""


@dataclass(frozen=True)
class VinaVoice:
    voice_id: str
    label: str
    gender: VoiceGender


VOICES: tuple[VinaVoice, ...] = (
    *(VinaVoice(f"F{n}", f"Nữ {n}", "female") for n in range(1, 6)),
    *(VinaVoice(f"M{n}", f"Nam {n}", "male") for n in range(1, 6)),
)
DEFAULT_VOICES: dict[str, str] = {"female": "F1", "male": "M1"}

PREVIEW_TEXTS: dict[str, str] = {
    "en": "Hello, let me tell you a story today.",
    "ko": "안녕하세요, 오늘은 이야기를 하나 들려드릴게요.",
    "ja": "こんにちは、今日はひとつお話をしましょう。",
    "id": "Halo, hari ini saya akan menceritakan sebuah kisah.",
    "es": "Hola, hoy les voy a contar una historia.",
    "fr": "Bonjour, aujourd'hui je vais vous raconter une histoire.",
    "ar": "مرحبا، سأحكي لكم اليوم قصة.",
    "hi": "नमस्ते, आज मैं आपको एक कहानी सुनाऊँगी।",
    "ru": "Здравствуйте, сегодня я расскажу вам одну историю.",
    "tr": "Merhaba, bugün size bir hikâye anlatacağım.",
}


def is_voice(name: str | None, gender: VoiceGender) -> bool:
    return any(v.voice_id == name and v.gender == gender for v in VOICES)


def voice_or_default(name: str | None, gender: VoiceGender) -> str:
    """The chosen voice, or the default when none of this engine and gender was chosen."""
    clean = (name or "").strip().upper()
    return clean if is_voice(clean, gender) else DEFAULT_VOICES[gender]


async def synthesize_vina_pcm(
    *,
    client: httpx.AsyncClient,
    api_url: str,
    text: str,
    language: str,
    voice: str,
    speed: float = 1.0,
) -> bytes:
    """One line as 24 kHz mono 16-bit samples."""
    body = {
        "input": text,
        "voice": voice,
        "language": language,
        "response_format": "pcm",
        "speed": min(MAX_SPEED, max(MIN_SPEED, float(speed))),
        "seed": SEED,
        # Loudness is levelled for the whole narration afterwards.
        "loudness": None,
    }
    try:
        answer = await client.post(f"{api_url}/v1/audio/speech", json=body, timeout=REQUEST_TIMEOUT_SECONDS)
    except httpx.TimeoutException as err:
        raise TtsEngineError("vina-tts trả lời quá lâu. Hãy thử lại khi máy bớt bận.") from err
    except httpx.HTTPError as err:
        raise TtsEngineError(NOT_RUNNING) from err
    if answer.status_code == 409:
        raise TtsEngineError(NOT_INSTALLED)
    if 400 <= answer.status_code < 500:
        raise LineRefusedError(f"vina-tts không đọc được câu này (mã lỗi {answer.status_code}).")
    if answer.status_code >= 500:
        raise TtsEngineError(f"vina-tts gặp lỗi khi tạo giọng (mã lỗi {answer.status_code}). Hãy thử lại.")
    return answer.content


async def _is_up(api_url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            return (await client.get(f"{api_url}/health")).status_code == 200
    except httpx.HTTPError:
        return False


async def wait_until_up(api_url: str, *, seconds: float = 20.0, every: float = 0.5) -> None:
    """The app opens the worker and this server together: give the server time to start.

    Returns when the time is over too; the first line then reports that it does not run.
    """
    deadline = time.monotonic() + seconds
    while not await _is_up(api_url) and time.monotonic() < deadline:
        await asyncio.sleep(every)


async def is_ready(api_url: str) -> bool:
    """Whether the server runs on this machine and has the model for these languages."""
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            answer = await client.get(f"{api_url}/v1/languages")
        return answer.status_code == 200 and answer.json()["speech"]["ready"] is True
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return False
