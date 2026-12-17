"""Anthropic Messages API call for SRT batches and translation provider chain wiring."""

import asyncio
import json
import logging
import re

import httpx

from backend.app.core.config import settings
from backend.app.modules.translation import translation_providers

logger = logging.getLogger(__name__)


ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_API_VERSION = "2023-06-01"
_JSON_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)


SUBMIT_TRANSLATIONS_TOOL = {
    "name": "submit_srt_translations",
    "description": "Nộp danh sách các khối phụ đề đã dịch theo đúng index của từng khối.",
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer"},
                        "text": {"type": "string"},
                    },
                    "required": ["index", "text"],
                },
            }
        },
        "required": ["items"],
    },
}


class SrtTranslationError(RuntimeError):
    """Raised when Claude SRT translation fails."""


def _extract_json_array(raw_text: str) -> list[dict]:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for key in ("items", "translations", "cues", "subtitles"):
                if isinstance(parsed.get(key), list):
                    return parsed[key]
    except json.JSONDecodeError:
        pass

    match = _JSON_ARRAY_RE.search(cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
    raise SrtTranslationError(
        "Phản hồi từ Claude không đúng định dạng JSON mảng phụ đề."
    )


async def _call_claude_messages(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_payload: str,
) -> tuple[list[dict], int, int]:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_API_VERSION,
        "content-type": "application/json",
    }
    body = {
        "model": model_name,
        "max_tokens": 16384,
        "system": [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "tools": [SUBMIT_TRANSLATIONS_TOOL],
        "tool_choice": {"type": "tool", "name": "submit_srt_translations"},
        "messages": [{"role": "user", "content": user_payload}],
    }

    last_error = ""
    for attempt in range(1, 4):
        try:
            resp = await client.post(
                ANTHROPIC_MESSAGES_URL,
                headers=headers,
                json=body,
            )
        except httpx.HTTPError as err:
            last_error = f"Lỗi kết nối Anthropic API: {err}"
            if attempt < 3:
                await asyncio.sleep(1.5 * attempt)
                continue
            raise SrtTranslationError(last_error) from err

        if resp.status_code in {429, 500, 502, 503, 529} and attempt < 3:
            retry_after = float(resp.headers.get("retry-after", "0") or "0")
            await asyncio.sleep(max(retry_after, 2.0 * attempt))
            continue

        if resp.status_code >= 400:
            detail = resp.text[:400]
            try:
                err_json = resp.json()
                detail = err_json.get("error", {}).get("message") or detail
            except Exception:
                pass
            raise SrtTranslationError(
                f"Claude API trả về lỗi {resp.status_code}: {detail}"
            )

        data = resp.json()
        content_blocks = data.get("content") or []
        usage = data.get("usage") or {}
        input_tokens = int(usage.get("input_tokens") or 0)
        cache_write_tokens = int(usage.get("cache_creation_input_tokens") or 0)
        cache_read_tokens = int(usage.get("cache_read_input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        usage_tuple = (input_tokens, output_tokens, cache_write_tokens, cache_read_tokens)

        # Primary: structured tool_use block guaranteed by tool_choice
        for block in content_blocks:
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == "submit_srt_translations"
            ):
                tool_input = block.get("input") or {}
                items = tool_input.get("items") if isinstance(tool_input, dict) else None
                if isinstance(items, str):
                    try:
                        parsed_items = json.loads(items)
                        if isinstance(parsed_items, list):
                            return parsed_items, *usage_tuple
                    except json.JSONDecodeError:
                        try:
                            return _extract_json_array(items), *usage_tuple
                        except SrtTranslationError:
                            pass
                if isinstance(items, list):
                    return items, *usage_tuple

        # Fallback: parse text block if a custom proxy/mock returned text JSON
        text_parts = [
            block.get("text", "")
            for block in content_blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        raw_text = "\n".join(text_parts).strip()
        if raw_text:
            return _extract_json_array(raw_text), *usage_tuple

        logger.warning(
            "Claude response missing expected tool_use items (attempt=%d/3, stop_reason=%s)",
            attempt,
            data.get("stop_reason"),
        )
        last_error = "Claude không trả về danh sách phụ đề hợp lệ (có thể bị cắt ngắn)."
        if attempt < 3:
            await asyncio.sleep(1.5 * attempt)
            continue
        raise SrtTranslationError(last_error)

    raise SrtTranslationError(last_error or "Không thể gọi Claude API.")


async def _anthropic_provider_call(client: httpx.AsyncClient, **kwargs) -> tuple[list[dict], int, int, int, int]:
    # Resolved at call time so tests and callers can patch `_call_claude_messages`.
    return await _call_claude_messages(client, **kwargs)


def build_translation_chain(
    providers: list["translation_providers.TranslationProviderConfig"],
) -> "translation_providers.TranslationProviderChain":
    return translation_providers.TranslationProviderChain(
        providers=list(providers),
        callers={translation_providers.PROVIDER_ANTHROPIC: _anthropic_provider_call},
    )


def translation_chain_signature(
    providers: list["translation_providers.TranslationProviderConfig"],
) -> str:
    usable = [p for p in providers if p.usable] or providers
    return ",".join(f"{p.name}:{p.model}" for p in usable) or settings.CLAUDE_TRANSLATION_MODEL
