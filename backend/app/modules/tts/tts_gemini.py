"""Gemini TTS engine: synthesis, pricing and health check."""

from __future__ import annotations

import asyncio
import base64
import logging
from pathlib import Path
from typing import Any

import httpx

from backend.app.core.config import settings
from backend.app.modules.tts.tts_audio import decode_wav_bytes_to_pcm24k, fit_pcm_to_window
from backend.app.modules.tts.tts_common import GeminiEmptyAudioError, TtsEngineError

logger = logging.getLogger(__name__)


_GEMINI_TTS_SAFETY_SETTINGS = [
    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_ONLY_HIGH"},
    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_ONLY_HIGH"},
    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_ONLY_HIGH"},
    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"},
]


GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_VOICE_MALE = "Puck"
DEFAULT_GEMINI_VOICE_FEMALE = "Kore"


def resolve_gemini_tts_rates(model: str | None) -> tuple[float, float]:
    """Return (input_text_cost_per_mtok, output_audio_cost_per_mtok) for a Gemini TTS model."""
    normalized = (model or "").strip().lower()
    if "pro" in normalized:
        return (
            float(getattr(settings, "GEMINI_TTS_PRO_INPUT_COST_PER_MTOK", 1.00)),
            float(getattr(settings, "GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK", 20.00)),
        )
    return (
        float(getattr(settings, "GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK", 0.50)),
        float(getattr(settings, "GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK", 10.00)),
    )


def estimate_gemini_tts_cost_usd(
    model: str | None,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Compute exact USD cost for Gemini TTS using official text-input and audio-output rates."""
    in_rate, out_rate = resolve_gemini_tts_rates(model)
    in_cost = (max(0, int(input_tokens)) / 1_000_000.0) * in_rate
    out_cost = (max(0, int(output_tokens)) / 1_000_000.0) * out_rate
    return round(in_cost + out_cost, 6)


async def synthesize_gemini_tts_pcm(
    *,
    client: httpx.AsyncClient,
    api_key: str,
    model: str,
    text: str,
    voice_name: str,
    rate: float,
    max_duration_ms: int,
    temp_dir: Path,
    cue_index: int,
    allow_graceful_truncate: bool = False,
    usage_out: dict[str, int] | None = None,
    style: str = "",
) -> bytes:
    """Synthesize a cue via Gemini TTS REST API (returns 24 kHz 16-bit mono PCM).

    `style` is a natural-language delivery instruction (climax lines) placed before the text.
    """
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise TtsEngineError(
            "Chưa cấu hình API key Gemini. Vui lòng nhập API key trong mục Thị trường."
        )
    clean_model = (model or "").strip() or settings.GEMINI_TTS_MODEL
    endpoint = f"{GEMINI_API_BASE_URL}/{clean_model}:generateContent"
    resolved_voice = (voice_name or "").strip() or DEFAULT_GEMINI_VOICE_FEMALE
    clean_style = (style or "").strip()
    if clean_style:
        prompt_variants = [
            (
                f"{clean_style}\n"
                "Read the following line aloud verbatim without replying or adding any extra words:\n"
                f"{text}"
            ),
            f"{clean_style} {text}",
            (
                "Read the following line aloud verbatim without replying or adding any extra words:\n"
                f"{text}"
            ),
            text,
        ]
    else:
        prompt_variants = [
            (
                "Read the following line aloud verbatim without replying or adding any extra words:\n"
                f"{text}"
            ),
            f"Say aloud: {text}",
            text,
        ]
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": clean_key,
    }

    raw_audio_bytes: bytes | None = None
    mime_type = ""
    last_finish_reason = ""
    last_block_reason = ""

    for prompt_idx, tts_prompt in enumerate(prompt_variants):
        payload = {
            "contents": [{"role": "user", "parts": [{"text": tts_prompt}]}],
            "safetySettings": _GEMINI_TTS_SAFETY_SETTINGS,
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": resolved_voice,
                        }
                    }
                },
            },
        }

        last_error: Exception | None = None
        response: httpx.Response | None = None
        for attempt in range(4):
            try:
                response = await client.post(
                    endpoint,
                    json=payload,
                    headers=headers,
                    timeout=float(settings.GEMINI_TTS_TIMEOUT_SECONDS),
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt < 3:
                    await asyncio.sleep(1.0 * (2**attempt))
                    continue
                raise TtsEngineError(
                    "Máy chủ Gemini TTS phản hồi quá thời gian chờ. Vui lòng thử lại."
                ) from exc
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < 3:
                    await asyncio.sleep(1.0 * (2**attempt))
                    continue
                raise TtsEngineError(
                    "Không thể kết nối tới máy chủ Gemini TTS. Vui lòng kiểm tra kết nối mạng."
                ) from exc

            if response.status_code in (429, 500, 502, 503, 504):
                if attempt < 3:
                    retry_after = response.headers.get("Retry-After")
                    delay = (
                        min(15.0, float(retry_after))
                        if retry_after and retry_after.replace(".", "", 1).isdigit()
                        else min(12.0, 1.2 * (2**attempt))
                    )
                    await asyncio.sleep(delay)
                    continue
                detail = response.text.strip()[:200]
                raise TtsEngineError(
                    f"Gemini TTS đang quá tải hoặc vượt hạn mức ({response.status_code}): {detail or 'thử lại sau'}"
                )

            if response.status_code in (401, 403):
                raise TtsEngineError(
                    "API key Gemini không hợp lệ hoặc không có quyền truy cập mô hình tạo giọng đọc."
                )

            if response.status_code >= 400:
                detail = response.text.strip()[:240]
                raise TtsEngineError(
                    f"Gemini TTS trả về lỗi ({response.status_code}): {detail or 'không xác định'}"
                )
            break

        if response is None:
            raise TtsEngineError(
                f"Không nhận được phản hồi từ Gemini TTS: {last_error or 'lỗi kết nối'}"
            )

        try:
            body = response.json()
        except Exception as exc:
            raise TtsEngineError("Phản hồi từ Gemini TTS không đúng định dạng JSON.") from exc

        block_reason = ""
        finish_reason = ""
        if isinstance(body, dict):
            prompt_feedback = body.get("promptFeedback")
            if isinstance(prompt_feedback, dict):
                block_reason = str(prompt_feedback.get("blockReason") or "")

        # Prompt-level blocks are not billed by Google Gemini API.
        if usage_out is not None and isinstance(body, dict) and not block_reason:
            meta = body.get("usageMetadata")
            if isinstance(meta, dict):
                prompt_toks = int(meta.get("promptTokenCount") or 0)
                cand_toks = int(meta.get("candidatesTokenCount") or 0)
                usage_out["input_tokens"] = usage_out.get("input_tokens", 0) + max(0, prompt_toks)
                usage_out["output_tokens"] = usage_out.get("output_tokens", 0) + max(0, cand_toks)

        candidates = body.get("candidates") if isinstance(body, dict) else None
        if isinstance(candidates, list):
            for cand in candidates:
                if not finish_reason and isinstance(cand, dict) and cand.get("finishReason"):
                    finish_reason = str(cand.get("finishReason"))
                content = cand.get("content") if isinstance(cand, dict) else None
                parts = content.get("parts") if isinstance(content, dict) else None
                if not isinstance(parts, list):
                    continue
                for part in parts:
                    inline = part.get("inlineData") if isinstance(part, dict) else None
                    if isinstance(inline, dict) and inline.get("data"):
                        raw_audio_bytes = base64.b64decode(str(inline["data"]))
                        mime_type = str(inline.get("mimeType") or "").lower()
                        break
                if raw_audio_bytes:
                    break

        if raw_audio_bytes:
            break

        last_finish_reason = finish_reason
        last_block_reason = block_reason
        logger.warning(
            "Gemini TTS returned empty audio (cue=%d prompt_variant=%d/%d finish_reason=%s block_reason=%s text=%r)",
            cue_index,
            prompt_idx + 1,
            len(prompt_variants),
            finish_reason or "unknown",
            block_reason or "none",
            text[:80],
        )
        if prompt_idx + 1 < len(prompt_variants):
            await asyncio.sleep(0.6 * (prompt_idx + 1))

    if not raw_audio_bytes:
        raise GeminiEmptyAudioError(
            "Gemini TTS không trả về dữ liệu âm thanh cho câu thoại này.",
            finish_reason=last_finish_reason,
            block_reason=last_block_reason,
        )

    if "audio/l16" in mime_type or "codec=pcm" in mime_type or not mime_type:
        pcm = raw_audio_bytes
    else:
        pcm = await asyncio.to_thread(
            decode_wav_bytes_to_pcm24k,
            raw_audio_bytes,
            temp_dir,
            cue_index,
        )

    return await fit_pcm_to_window(
        pcm,
        max_duration_ms,
        base_tempo=float(rate),
        allow_short_compress=True,
        allow_graceful_truncate=allow_graceful_truncate,
    )


async def check_gemini_tts_health(
    api_key: str,
    model: str = "",
) -> dict[str, Any]:
    """Verify Gemini TTS API key and model by synthesizing a short probe phrase."""
    clean_key = (api_key or "").strip()
    clean_model = (model or "").strip() or settings.GEMINI_TTS_MODEL
    if not clean_key:
        return {
            "ok": False,
            "mode": "unconfigured",
            "device": None,
            "model": clean_model,
            "message": "Chưa cấu hình API key Gemini.",
        }

    endpoint = f"{GEMINI_API_BASE_URL}/{clean_model}:generateContent"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": "Read the following line aloud verbatim without replying:\nXin chào"
                    }
                ],
            }
        ],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": DEFAULT_GEMINI_VOICE_FEMALE}
                }
            },
        },
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                endpoint,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": clean_key,
                },
            )
    except httpx.TimeoutException:
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": clean_model,
            "message": "Kết nối tới Gemini TTS bị quá thời gian chờ.",
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": clean_model,
            "message": f"Không thể kết nối tới Gemini TTS ({exc.__class__.__name__}).",
        }

    if resp.status_code in (401, 403):
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": clean_model,
            "message": "API key Gemini không hợp lệ hoặc chưa được bật quyền cho mô hình này.",
        }
    if resp.status_code == 429:
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": clean_model,
            "message": "API key Gemini đang vượt hạn mức gọi (429). Vui lòng kiểm tra quota.",
        }
    if resp.status_code >= 400:
        detail = resp.text.strip()[:180]
        return {
            "ok": False,
            "mode": "remote",
            "device": None,
            "model": clean_model,
            "message": f"Gemini TTS trả về lỗi ({resp.status_code}): {detail or 'không xác định'}",
        }

    return {
        "ok": True,
        "mode": "remote",
        "device": "cloud",
        "model": clean_model,
        "message": f"Kết nối Gemini TTS thành công ({clean_model}).",
    }
