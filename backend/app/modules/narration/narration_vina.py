"""Narration lines spoken by the local vina-tts server, each fitted into its own time."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path

import httpx

from backend.app.core.config import settings
from backend.app.modules.narration.narration_cache import (
    _cue_cache_key,
    _read_cached_pcm,
    _write_cached_pcm,
)
from backend.app.modules.narration.narration_errors import ReviewError
from backend.app.modules.speakers import climax_voice
from backend.app.modules.translation.srt_translator import condense_single_cue_text
from backend.app.modules.tts import tts_qc, tts_vina
from backend.app.modules.tts.tts_common import BYTES_PER_MS, TtsEngineError
from backend.app.modules.tts.tts_omnivoice import _fit_single_pcm_to_window
from backend.app.shared import hardware_policy, resource_lanes

logger = logging.getLogger(__name__)

MAX_LINES_AT_ONCE = 4
# One limit for all narration jobs of the worker: more would keep the server from answering anyone.
_lane = resource_lanes.PriorityLane("vina_tts", MAX_LINES_AT_ONCE)
# Reading a line again faster sounds better than stretching it, up to this speed.
MAX_RETRY_SPEED = 2.0


def _lines_at_once() -> int:
    """The server computes on the CPU, so lighter hardware modes send it fewer lines."""
    threads = hardware_policy.get_active_hardware_limits().ffmpeg_threads
    return MAX_LINES_AT_ONCE if threads <= 0 else min(MAX_LINES_AT_ONCE, threads)


async def _speak_line(
    client: httpx.AsyncClient, entry: dict, *, voice: str, language: str, rate: float, market
) -> bytes:
    text = entry["text"]
    slot_ms = int(entry["max_duration_ms"])

    async def _say(words: str, speed: float) -> bytes:
        return await tts_vina.synthesize_vina_pcm(
            client=client,
            api_url=settings.VINA_TTS_API_URL,
            text=words,
            language=language,
            voice=voice,
            speed=speed,
        )

    first = await _say(text, rate)
    if not first:
        return b""

    async def _say_faster(target_seconds: float) -> bytes:
        seconds = len(first) / BYTES_PER_MS / 1000
        return await _say(text, min(MAX_RETRY_SPEED, max(rate, rate * seconds / target_seconds)))

    async def _say_shorter(current_bytes: int, target_bytes: int) -> bytes | None:
        target_chars = max(6, int(len(text) * target_bytes / current_bytes * 0.92))
        if len(text) < 12 or target_chars >= len(text) - 2:
            return None
        shorter = await condense_single_cue_text(
            text, max_chars=target_chars, target_language=getattr(market, "target_language", None)
        )
        if not shorter or len(shorter.strip()) >= len(text):
            return None
        return await _say(shorter.strip(), rate)

    return await _fit_single_pcm_to_window(
        initial_pcm=first,
        max_duration_ms=slot_ms,
        retry_with_duration=_say_faster,
        max_natural_atempo=tts_qc.resolve_max_natural_atempo(
            getattr(market, "code", None), getattr(market, "target_language", None)
        ),
        condense_and_resynth=_say_shorter,
        normalize_loudness=True,
    )


async def synthesize_entries(
    entries: list[dict],
    *,
    draft: dict,
    market,
    cache_root: Path,
    on_clip: Callable[[dict, bytes], Awaitable[None]],
) -> None:
    """Speak every sentence entry (`group_cue_entries`) and hand each clip to `on_clip`.

    Finished lines are cached, so a stopped or failed job continues where it was.
    """
    voices = draft.get("voiceIds") or {}
    language = draft["language"]
    rate = float(draft.get("rate") or 1.0)
    gain_db = float((draft.get("climax") or {}).get("gainDb") or 0.0)
    _lane.set_capacity(_lines_at_once())
    # Lines of an earlier job go first.
    order = _lane.ticket()
    await tts_vina.wait_until_up(settings.VINA_TTS_API_URL)

    async with httpx.AsyncClient() as client:

        async def _one(entry: dict) -> tuple[dict, bytes]:
            role = climax_voice.base_role(entry["role"])
            gain = gain_db if entry["role"] != role else 0.0
            voice = tts_vina.voice_or_default(voices.get(role), role)
            key = _cue_cache_key(
                provider=tts_vina.PROVIDER,
                model=tts_vina.MODEL,
                voice=f"{language}:{voice}:{gain:.1f}",
                rate=f"{rate:.3f}",
                text=entry["text"],
                max_duration_ms=entry["max_duration_ms"],
            )
            cached = _read_cached_pcm(cache_root, key)
            if cached is not None:
                return entry, cached
            async with _lane.hold(order=order):
                try:
                    clip = await _speak_line(
                        client, entry, voice=voice, language=language, rate=rate, market=market
                    )
                except tts_vina.LineRefusedError as err:
                    # Flagged for the review screen; one line must not cost the whole video.
                    logger.warning("vina-tts refused the line at %s: %s", entry["line"]["start"], err)
                    clip = b""
            if clip:
                clip = climax_voice.apply_gain_pcm(clip, gain)
                _write_cached_pcm(cache_root, key, clip)
            return entry, clip

        tasks = [asyncio.create_task(_one(entry)) for entry in entries]
        try:
            for done in asyncio.as_completed(tasks):
                await on_clip(*await done)
        except TtsEngineError as err:
            raise ReviewError(str(err)) from err
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
