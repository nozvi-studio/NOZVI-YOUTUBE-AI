"""OmniVoice TTS engine: remote clone API, batch/cue synthesis with retries, health check."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
import logging
from pathlib import Path
import time
from typing import Any

import httpx

from backend.app.core.config import settings
from backend.app.modules.tts import tts_qc
from backend.app.modules.tts.tts_audio import decode_wav_bytes_to_pcm24k, fit_pcm_to_window, trim_pcm_silence
from backend.app.modules.tts.tts_common import BYTES_PER_MS, MAX_NATURAL_ATEMPO, TtsEngineError
from backend.app.modules.tts.tts_omnivoice_local import _LOCAL_OMNIVOICE

logger = logging.getLogger(__name__)

GpuSlot = Callable[[], AbstractAsyncContextManager[Any]]

# How long a render waits for a starting OmniVoice server (model load) before giving up.
OMNIVOICE_READY_TIMEOUT_S = 180.0
_OMNIVOICE_NOT_READY_STATUSES = frozenset({502, 503, 504})


async def synthesize_omnivoice_remote_pcm(
    *,
    client: httpx.AsyncClient,
    api_url: str,
    api_key: str,
    text: str,
    ref_audio_path: Path | None,
    ref_text: str,
    voice_id: str = "",
    instruct: str = "",
    speed: float,
    duration: float | None,
    temp_dir: Path,
    cue_index: int,
    seed: int | None = None,
    num_step: int | None = None,
) -> bytes:
    """Call a remote OmniVoice HTTP server (/v1/audio/speech/clone) and return 24 kHz mono PCM."""
    endpoint = f"{api_url.rstrip('/')}/v1/audio/speech/clone"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    data: dict[str, str] = {
        "text": text,
        "speed": f"{float(speed):.3f}",
        "num_step": str(int(num_step or settings.OMNIVOICE_NUM_STEP)),
    }
    if voice_id:
        data["voice_id"] = voice_id
    if ref_text:
        data["ref_text"] = ref_text
    if instruct and not (voice_id or ref_audio_path):
        data["instruct"] = instruct
    if duration is not None:
        data["duration"] = f"{float(duration):.3f}"
    if seed is not None:
        data["seed"] = str(int(seed))

    files = None
    if ref_audio_path is not None and not voice_id:
        ref_bytes = await asyncio.to_thread(ref_audio_path.read_bytes)
        files = {"ref_audio": (ref_audio_path.name, ref_bytes, "audio/wav")}

    try:
        response = await client.post(
            endpoint,
            data=data,
            files=files,
            headers=headers,
            timeout=float(settings.OMNIVOICE_TIMEOUT_SECONDS),
        )
    except httpx.TimeoutException as exc:
        raise TtsEngineError(
            "Máy chủ OmniVoice phản hồi quá thời gian chờ. Vui lòng kiểm tra trạng thái máy chủ GPU."
        ) from exc
    except httpx.HTTPError as exc:
        raise TtsEngineError(
            f"Không thể kết nối máy chủ OmniVoice tại {api_url}."
        ) from exc

    if response.status_code >= 400:
        detail = response.text.strip()[:240]
        raise TtsEngineError(
            f"Máy chủ OmniVoice trả về lỗi ({response.status_code}): {detail or 'không xác định'}"
        )

    if not response.content:
        raise TtsEngineError("Máy chủ OmniVoice trả về dữ liệu âm thanh rỗng.")

    return await asyncio.to_thread(
        decode_wav_bytes_to_pcm24k,
        response.content,
        temp_dir,
        cue_index,
    )


async def register_omnivoice_voice(
    *,
    client: httpx.AsyncClient,
    api_url: str,
    api_key: str,
    ref_audio_path: Path,
    ref_text: str,
    ready_timeout_s: float = OMNIVOICE_READY_TIMEOUT_S,
    retry_interval_s: float = 3.0,
) -> str:
    """Upload a reference voice to the remote OmniVoice server and return its voice_id.

    A worker that resumes a job right after launch can get here before the server has
    loaded its model, so connection errors and 502/503/504 are retried until
    `ready_timeout_s`. Any other failure raises at once: synthesizing without the
    reference voice would give every cue a random voice.
    """
    endpoint = f"{api_url.rstrip('/')}/v1/voices/register"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    ref_bytes = await asyncio.to_thread(ref_audio_path.read_bytes)
    files = {"ref_audio": (ref_audio_path.name, ref_bytes, "audio/wav")}
    data = {"ref_text": ref_text} if ref_text else {}
    deadline = time.monotonic() + max(0.0, ready_timeout_s)
    while True:
        try:
            resp = await client.post(
                endpoint,
                data=data,
                files=files,
                headers=headers,
                timeout=60.0,
            )
        except httpx.TransportError as exc:
            not_ready = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code == 200:
                try:
                    body = resp.json()
                except ValueError:
                    body = None
                if isinstance(body, dict) and body.get("voice_id"):
                    return str(body["voice_id"])
                raise TtsEngineError(
                    "Máy chủ OmniVoice không trả về mã giọng mẫu. Vui lòng thử lại."
                )
            if resp.status_code not in _OMNIVOICE_NOT_READY_STATUSES:
                detail = resp.text.strip()[:240]
                raise TtsEngineError(
                    f"Máy chủ OmniVoice không nạp được giọng mẫu ({resp.status_code}): "
                    f"{detail or 'không xác định'}"
                )
            not_ready = f"HTTP {resp.status_code}"
        if time.monotonic() >= deadline:
            logger.warning("event=omnivoice_not_ready url=%s last_error=%s", api_url, not_ready)
            raise TtsEngineError(
                f"Máy chủ OmniVoice tại {api_url} chưa sẵn sàng sau {int(ready_timeout_s)} giây "
                "nên chưa nạp được giọng mẫu. Kiểm tra máy chủ giọng rồi chạy lại."
            )
        await asyncio.sleep(retry_interval_s)


_MIN_VALID_RETRY_PCM_BYTES = BYTES_PER_MS * 60  # 60ms minimum valid retry audio
_MIN_OMNIVOICE_DURATION_RETRY_SEC = 0.85
_DURATION_RETRY_OVERFLOW_RATIO = 1.95
_OMNIVOICE_EMPTY_RECOVERY_LADDER: tuple[tuple[float, float | None, int | None, int], ...] = (
    (1.0, None, None, 0),
    (0.85, None, 16, 1),
    (1.0, 1.8, 16, 2),
    (0.8, None, 16, 3),
)


def _offset_seed(seed: int | None, offset: int) -> int | None:
    if seed is None:
        return None
    return (int(seed) + int(offset)) % 2147483647


async def _fit_single_pcm_to_window(
    *,
    initial_pcm: bytes,
    max_duration_ms: int,
    retry_with_duration: Any,
    max_natural_atempo: float = MAX_NATURAL_ATEMPO,
    condense_and_resynth: Any = None,
    apply_deess: bool = False,
    normalize_loudness: bool = False,
) -> bytes:
    max_bytes = max(BYTES_PER_MS, int(max_duration_ms) * BYTES_PER_MS)
    cue_seconds = max(0.2, float(max_duration_ms) / 1000.0)
    natural_cap = max(1.05, min(MAX_NATURAL_ATEMPO, float(max_natural_atempo)))

    def _polish(buf: bytes) -> bytes:
        out = buf
        if apply_deess:
            out = tts_qc.apply_deess_pcm(out)
        if normalize_loudness:
            out = tts_qc.normalize_cue_pcm(out)
        return out

    pcm = trim_pcm_silence(initial_pcm)
    if len(pcm) <= max_bytes:
        return await asyncio.to_thread(_polish, pcm) if (apply_deess or normalize_loudness) else pcm

    # When speech exceeds the language's natural tempo ceiling, prefer condensing the text
    # once and re-synthesizing rather than distorting cadence with aggressive atempo.
    if (
        condense_and_resynth is not None
        and cue_seconds >= 0.9
        and len(pcm) > int(max_bytes * natural_cap)
    ):
        try:
            shortened_pcm = await condense_and_resynth(len(pcm), max_bytes)
            if shortened_pcm and len(shortened_pcm) >= _MIN_VALID_RETRY_PCM_BYTES:
                trimmed_short = trim_pcm_silence(shortened_pcm)
                if _MIN_VALID_RETRY_PCM_BYTES <= len(trimmed_short) < len(pcm):
                    pcm = trimmed_short
                    if len(pcm) <= max_bytes:
                        return (
                            await asyncio.to_thread(_polish, pcm)
                            if (apply_deess or normalize_loudness)
                            else pcm
                        )
        except Exception as exc:
            logger.debug("Optional cue condense-and-resynth skipped: %s", exc)

    target_sec = max(0.2, cue_seconds * 0.96)
    pcm_fitted = b""
    # Only incur a sequential single-cue GPU retry on severe overflow (>1.95x) where
    # single-pass natural FFmpeg atempo would otherwise sound rushed.
    if (
        target_sec >= _MIN_OMNIVOICE_DURATION_RETRY_SEC
        and len(pcm) > int(max_bytes * _DURATION_RETRY_OVERFLOW_RATIO)
    ):
        pcm_fitted = trim_pcm_silence(await retry_with_duration(target_sec))
        if _MIN_VALID_RETRY_PCM_BYTES <= len(pcm_fitted) <= max_bytes:
            return (
                await asyncio.to_thread(_polish, pcm_fitted)
                if (apply_deess or normalize_loudness)
                else pcm_fitted
            )

    best = (
        pcm_fitted
        if _MIN_VALID_RETRY_PCM_BYTES <= len(pcm_fitted) < len(pcm)
        else pcm
    )
    fitted = await fit_pcm_to_window(
        best,
        max_duration_ms,
        max_natural_atempo=natural_cap,
        allow_short_compress=True,
        allow_graceful_truncate=True,
    )
    return await asyncio.to_thread(_polish, fitted) if (apply_deess or normalize_loudness) else fitted


async def synthesize_omnivoice_batch_pcm(
    *,
    client: httpx.AsyncClient,
    api_url: str,
    api_key: str,
    items: list[dict[str, Any]],
    voice_id: str,
    ref_audio_path: Path | None,
    ref_text: str,
    instruct: str,
    speed: float,
    temp_dir: Path,
    seed: int | None = None,
    expected_role: str | None = None,
    max_natural_atempo: float = MAX_NATURAL_ATEMPO,
    condense_text_fn: Any = None,
    enable_qc: bool = False,
    qc_sink: dict[int, dict[str, Any]] | None = None,
    gpu_slot: GpuSlot = nullcontext,
) -> list[bytes]:
    """Synthesize a batch of same-voice cues in one GPU call, fitting each clip to its window.

    `gpu_slot` opens a resource slot around each synthesis request only, so quality checks
    and LLM condensing leave the GPU free for other work.
    """
    if not items:
        return []

    async def _remote_pcm(**kwargs: Any) -> bytes:
        async with gpu_slot():
            return await synthesize_omnivoice_remote_pcm(**kwargs)

    endpoint = f"{api_url.rstrip('/')}/v1/audio/speech/clone-batch"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: dict[str, Any] = {
        "texts": [item["text"] for item in items],
        "voice_id": voice_id,
        "instruct": "" if (voice_id or ref_audio_path) else instruct,
        "speed": round(float(speed), 3),
        "num_step": int(settings.OMNIVOICE_NUM_STEP),
    }
    if seed is not None:
        payload["seed"] = int(seed)

    raw_clips: list[bytes] | None = None
    try:
        async with gpu_slot():
            resp = await client.post(
                endpoint,
                json=payload,
                headers=headers,
                timeout=float(settings.OMNIVOICE_TIMEOUT_SECONDS),
            )
        if resp.status_code == 200:
            body = resp.json()
            clips_b64 = body.get("clips_b64") if isinstance(body, dict) else None
            if isinstance(clips_b64, list) and len(clips_b64) == len(items):
                raw_clips = [base64.b64decode(item) for item in clips_b64]
        elif resp.status_code not in (404, 405):
            detail = resp.text.strip()[:240]
            raise TtsEngineError(
                f"Máy chủ OmniVoice trả về lỗi ({resp.status_code}): {detail or 'không xác định'}"
            )
    except httpx.TimeoutException as exc:
        raise TtsEngineError(
            "Máy chủ OmniVoice phản hồi quá thời gian chờ. Vui lòng kiểm tra trạng thái máy chủ GPU."
        ) from exc
    except httpx.HTTPError as exc:
        raise TtsEngineError(
            f"Không thể kết nối máy chủ OmniVoice tại {api_url}."
        ) from exc

    # Graceful fallback when remote server does not yet implement /clone-batch
    if raw_clips is None:
        results: list[bytes] = []
        for item in items:
            pcm = await synthesize_omnivoice_cue_pcm(
                client=client,
                api_url=api_url,
                api_key=api_key,
                text=item["text"],
                ref_audio_path=ref_audio_path,
                ref_text=ref_text,
                voice_id=voice_id,
                instruct=instruct,
                speed=speed,
                max_duration_ms=item["max_duration_ms"],
                temp_dir=temp_dir,
                cue_index=item["cue_index"],
                seed=seed,
                expected_role=expected_role,
                max_natural_atempo=max_natural_atempo,
                condense_text_fn=condense_text_fn,
                enable_qc=enable_qc,
                qc_sink=qc_sink,
                gpu_slot=gpu_slot,
            )
            results.append(pcm)
        return results

    recovered_clips: list[bytes] = []
    qc_deess_flags: list[bool] = []
    for item, raw_pcm in zip(items, raw_clips):
        if len(raw_pcm) < _MIN_VALID_RETRY_PCM_BYTES:
            # Ultra-short 1-word cues can emit 0 frames at speed > 1.0 or low num_step;
            # step through slower / higher-step / shifted-seed fallbacks until audio clears the floor.
            for fallback_speed, fallback_dur, fallback_step, seed_off in _OMNIVOICE_EMPTY_RECOVERY_LADDER:
                candidate = await _remote_pcm(
                    client=client,
                    api_url=api_url,
                    api_key=api_key,
                    text=item["text"],
                    ref_audio_path=None if voice_id else ref_audio_path,
                    ref_text=ref_text,
                    voice_id=voice_id,
                    instruct="" if (voice_id or ref_audio_path) else instruct,
                    speed=fallback_speed,
                    duration=fallback_dur,
                    temp_dir=temp_dir,
                    cue_index=item["cue_index"],
                    seed=_offset_seed(seed, seed_off),
                    num_step=fallback_step,
                )
                if len(candidate) >= _MIN_VALID_RETRY_PCM_BYTES:
                    raw_pcm = candidate
                    break
        needs_deess = False
        if enable_qc and len(raw_pcm) >= _MIN_VALID_RETRY_PCM_BYTES:
            qc = await asyncio.to_thread(
                tts_qc.inspect_cue_pcm,
                raw_pcm,
                expected_role=expected_role,
                ref_audio_path=ref_audio_path,
            )
            needs_deess = qc.needs_deess
            retry_qc_report: tts_qc.QcReport | None = None
            used_retry = False
            if not qc.ok:
                logger.info(
                    "OmniVoice QC flagged cue %s (reason=%s, f0=%s, sim=%s, hi=%.2f, sil=%dms); retrying with shifted seed",
                    item["cue_index"],
                    qc.reason,
                    qc.median_f0_hz,
                    qc.speaker_similarity,
                    qc.high_band_ratio,
                    qc.max_internal_silence_ms,
                )
                retry_pcm = await _remote_pcm(
                    client=client,
                    api_url=api_url,
                    api_key=api_key,
                    text=item["text"],
                    ref_audio_path=None if voice_id else ref_audio_path,
                    ref_text=ref_text,
                    voice_id=voice_id,
                    instruct="" if (voice_id or ref_audio_path) else instruct,
                    speed=speed,
                    duration=None,
                    temp_dir=temp_dir,
                    cue_index=item["cue_index"],
                    seed=_offset_seed(seed, 7919),
                )
                if len(retry_pcm) >= _MIN_VALID_RETRY_PCM_BYTES:
                    retry_qc = await asyncio.to_thread(
                        tts_qc.inspect_cue_pcm,
                        retry_pcm,
                        expected_role=expected_role,
                        ref_audio_path=ref_audio_path,
                    )
                    retry_qc_report = retry_qc
                    if retry_qc.ok or (retry_qc.high_band_ratio < qc.high_band_ratio):
                        raw_pcm = retry_pcm
                        needs_deess = retry_qc.needs_deess
                        used_retry = True
            if qc_sink is not None:
                qc_sink[int(item["cue_index"])] = tts_qc.summarize_qc_outcome(
                    qc,
                    retry=retry_qc_report,
                    used_retry=used_retry,
                    retried=not qc.ok,
                )
        recovered_clips.append(raw_pcm)
        qc_deess_flags.append(needs_deess)

    async def _fit_one(item: dict[str, Any], raw_pcm: bytes, needs_deess: bool) -> bytes:
        async def _retry(target_sec: float, _item=item) -> bytes:
            return await _remote_pcm(
                client=client,
                api_url=api_url,
                api_key=api_key,
                text=_item["text"],
                ref_audio_path=None if voice_id else ref_audio_path,
                ref_text=ref_text,
                voice_id=voice_id,
                instruct="" if (voice_id or ref_audio_path) else instruct,
                speed=speed,
                duration=target_sec,
                temp_dir=temp_dir,
                cue_index=_item["cue_index"],
                seed=seed,
            )

        condense_helper = None
        if condense_text_fn is not None:
            async def _condense_and_resynth(
                current_bytes: int,
                target_bytes: int,
                _item=item,
            ) -> bytes | None:
                orig_text = (_item.get("text") or "").strip()
                if len(orig_text) < 12 or current_bytes <= 0:
                    return None
                ratio = float(target_bytes) / float(current_bytes)
                target_chars = max(6, int(len(orig_text) * ratio * 0.92))
                if target_chars >= len(orig_text) - 2:
                    return None
                shortened = await condense_text_fn(orig_text, target_chars)
                if not shortened or len(shortened.strip()) >= len(orig_text):
                    return None
                logger.info(
                    "Auto-condensed OmniVoice cue %s exceeding %.2fx ceiling (%d -> %d chars)",
                    _item["cue_index"],
                    max_natural_atempo,
                    len(orig_text),
                    len(shortened.strip()),
                )
                return await _remote_pcm(
                    client=client,
                    api_url=api_url,
                    api_key=api_key,
                    text=shortened.strip(),
                    ref_audio_path=None if voice_id else ref_audio_path,
                    ref_text=ref_text,
                    voice_id=voice_id,
                    instruct="" if (voice_id or ref_audio_path) else instruct,
                    speed=speed,
                    duration=None,
                    temp_dir=temp_dir,
                    cue_index=_item["cue_index"],
                    seed=seed,
                )

            condense_helper = _condense_and_resynth

        return await _fit_single_pcm_to_window(
            initial_pcm=raw_pcm,
            max_duration_ms=item["max_duration_ms"],
            retry_with_duration=_retry,
            max_natural_atempo=max_natural_atempo,
            condense_and_resynth=condense_helper,
            apply_deess=needs_deess,
            normalize_loudness=enable_qc,
        )

    return list(
        await asyncio.gather(
            *(
                _fit_one(item, raw_pcm, needs_deess)
                for item, raw_pcm, needs_deess in zip(items, recovered_clips, qc_deess_flags)
            )
        )
    )


async def synthesize_omnivoice_cue_pcm(
    *,
    client: httpx.AsyncClient | None,
    api_url: str,
    api_key: str,
    text: str,
    ref_audio_path: Path | None,
    ref_text: str,
    voice_id: str = "",
    instruct: str = "",
    speed: float,
    max_duration_ms: int,
    temp_dir: Path,
    cue_index: int,
    allow_graceful_truncate: bool = False,
    seed: int | None = None,
    expected_role: str | None = None,
    max_natural_atempo: float = MAX_NATURAL_ATEMPO,
    condense_text_fn: Any = None,
    enable_qc: bool = False,
    qc_sink: dict[int, dict[str, Any]] | None = None,
    gpu_slot: GpuSlot = nullcontext,
) -> bytes:
    """Synthesize a cue with OmniVoice and automatically fit it to the cue time window."""
    async def _generate(
        target_duration: float | None,
        *,
        override_text: str | None = None,
        override_speed: float | None = None,
        override_num_step: int | None = None,
        override_seed: int | None = None,
    ) -> bytes:
        run_text = text if override_text is None else override_text
        run_speed = speed if override_speed is None else override_speed
        run_seed = seed if override_seed is None else override_seed
        if api_url:
            if client is None:
                raise TtsEngineError("Thiếu phiên kết nối HTTP tới máy chủ OmniVoice.")
            return await synthesize_omnivoice_remote_pcm(
                client=client,
                api_url=api_url,
                api_key=api_key,
                text=run_text,
                ref_audio_path=None if voice_id else ref_audio_path,
                ref_text=ref_text,
                voice_id=voice_id,
                instruct="" if (voice_id or ref_audio_path) else instruct,
                speed=run_speed,
                duration=target_duration,
                temp_dir=temp_dir,
                cue_index=cue_index,
                seed=run_seed,
                num_step=override_num_step,
            )
        return await asyncio.to_thread(
            _LOCAL_OMNIVOICE.synthesize_pcm,
            text=run_text,
            ref_audio_path=ref_audio_path,
            ref_text=ref_text,
            instruct=instruct,
            speed=run_speed,
            duration=target_duration,
            seed=run_seed,
        )

    async def _run_once(target_duration: float | None, **overrides: Any) -> bytes:
        async with gpu_slot():
            return await _generate(target_duration, **overrides)

    pcm = await _run_once(None)
    if len(pcm) < _MIN_VALID_RETRY_PCM_BYTES:
        for fallback_speed, fallback_dur, fallback_step, seed_off in _OMNIVOICE_EMPTY_RECOVERY_LADDER:
            candidate = await _run_once(
                fallback_dur,
                override_speed=fallback_speed,
                override_num_step=fallback_step,
                override_seed=_offset_seed(seed, seed_off),
            )
            if len(candidate) >= _MIN_VALID_RETRY_PCM_BYTES:
                pcm = candidate
                break

    needs_deess = False
    if enable_qc and len(pcm) >= _MIN_VALID_RETRY_PCM_BYTES:
        qc = await asyncio.to_thread(
            tts_qc.inspect_cue_pcm,
            pcm,
            expected_role=expected_role,
            ref_audio_path=ref_audio_path,
        )
        needs_deess = qc.needs_deess
        retry_qc_report: tts_qc.QcReport | None = None
        used_retry = False
        if not qc.ok:
            retry_pcm = await _run_once(None, override_seed=_offset_seed(seed, 7919))
            if len(retry_pcm) >= _MIN_VALID_RETRY_PCM_BYTES:
                retry_qc = await asyncio.to_thread(
                    tts_qc.inspect_cue_pcm,
                    retry_pcm,
                    expected_role=expected_role,
                    ref_audio_path=ref_audio_path,
                )
                retry_qc_report = retry_qc
                if retry_qc.ok or (retry_qc.high_band_ratio < qc.high_band_ratio):
                    pcm = retry_pcm
                    needs_deess = retry_qc.needs_deess
                    used_retry = True
        if qc_sink is not None:
            qc_sink[int(cue_index)] = tts_qc.summarize_qc_outcome(
                qc,
                retry=retry_qc_report,
                used_retry=used_retry,
                retried=not qc.ok,
            )

    condense_helper = None
    if condense_text_fn is not None:
        async def _condense_and_resynth(current_bytes: int, target_bytes: int) -> bytes | None:
            orig_text = (text or "").strip()
            if len(orig_text) < 12 or current_bytes <= 0:
                return None
            ratio = float(target_bytes) / float(current_bytes)
            target_chars = max(6, int(len(orig_text) * ratio * 0.92))
            if target_chars >= len(orig_text) - 2:
                return None
            shortened = await condense_text_fn(orig_text, target_chars)
            if not shortened or len(shortened.strip()) >= len(orig_text):
                return None
            return await _run_once(None, override_text=shortened.strip())

        condense_helper = _condense_and_resynth

    return await _fit_single_pcm_to_window(
        initial_pcm=pcm,
        max_duration_ms=max_duration_ms,
        retry_with_duration=_run_once,
        max_natural_atempo=max_natural_atempo,
        condense_and_resynth=condense_helper,
        apply_deess=needs_deess,
        normalize_loudness=enable_qc,
    )


async def check_omnivoice_health(api_url: str, api_key: str = "") -> dict[str, Any]:
    """Probe remote OmniVoice server health endpoint (or report local runtime readiness)."""
    clean_url = (api_url or "").strip().rstrip("/")
    if not clean_url:
        try:
            import omnivoice  # noqa: F401
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"
            return {
                "ok": True,
                "mode": "local",
                "device": device,
                "model": settings.OMNIVOICE_MODEL_ID,
                "message": f"Sẵn sàng chạy cục bộ trên {device.upper()}.",
            }
        except ImportError:
            return {
                "ok": False,
                "mode": "unconfigured",
                "device": None,
                "model": settings.OMNIVOICE_MODEL_ID,
                "message": "Chưa cấu hình URL máy chủ OmniVoice và máy hiện tại chưa cài gói OmniVoice cục bộ.",
            }

    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{clean_url}/health", headers=headers)
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": None,
            "message": f"Không kết nối được máy chủ OmniVoice ({exc.__class__.__name__}).",
        }

    if resp.status_code >= 400:
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": None,
            "message": f"Máy chủ OmniVoice trả về mã lỗi {resp.status_code}.",
        }

    payload: dict[str, Any] = {}
    try:
        parsed = resp.json()
        if isinstance(parsed, dict):
            payload = parsed
    except Exception:
        payload = {}

    return {
        "ok": True,
        "mode": "remote",
        "device": payload.get("device"),
        "model": payload.get("model"),
        "message": "Kết nối máy chủ OmniVoice thành công.",
    }
