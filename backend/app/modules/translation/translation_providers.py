"""Multi-provider LLM calls for Step 2 subtitle translation with an ordered fallback chain.

Every provider implements the same contract as `srt_translator._call_claude_messages`:

    await call(client, *, api_key, model_name, system_prompt, user_payload)
        -> (items: list[dict], input_tokens, output_tokens, cache_write_tokens, cache_read_tokens)

`items` is the `submit_srt_translations` tool payload: `[{"index": int, "text": str}, ...]`.
All providers force a single structured function/tool call so the output never depends on
free-form JSON parsing (free text is still parsed as a last resort).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any, Awaitable, Callable, Iterable

import httpx

from backend.app.core.config import settings
from backend.app.modules.translation.translation_prompt import estimate_claude_cost_usd

logger = logging.getLogger(__name__)

PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_OPENAI = "openai"
PROVIDER_GEMINI = "gemini"
SUPPORTED_TRANSLATION_PROVIDERS: tuple[str, ...] = (
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENAI,
    PROVIDER_GEMINI,
)
PROVIDER_LABELS: dict[str, str] = {
    PROVIDER_ANTHROPIC: "Anthropic Claude",
    PROVIDER_OPENAI: "OpenAI",
    PROVIDER_GEMINI: "Google Gemini",
}

OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_GENERATE_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

TOOL_NAME = "submit_srt_translations"
TOOL_DESCRIPTION = "Nộp danh sách các khối phụ đề đã dịch theo đúng index của từng khối."
TOOL_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    # Written before the text, so the model looks at the right line first.
                    "source": {
                        "type": "string",
                        "description": "Chép nguyên trường source của khối có cùng index.",
                    },
                    "text": {"type": "string"},
                },
                "required": ["index", "source", "text"],
            },
        }
    },
    "required": ["items"],
}



@dataclass(frozen=True, slots=True)
class ToolSpec:
    """The structured answer a call must give: `parameters` always hold one `items` list."""

    name: str
    description: str
    parameters: dict[str, Any]


TRANSLATION_TOOL = ToolSpec(TOOL_NAME, TOOL_DESCRIPTION, TOOL_PARAMETERS)

_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504, 529}
_MAX_ATTEMPTS = 3
_JSON_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)

CallResult = tuple[list[dict], int, int, int, int]
ProviderCall = Callable[..., Awaitable[CallResult]]


class TranslationProviderError(RuntimeError):
    """Raised when one provider (after its own retries) cannot return translations."""


def parse_provider_chain(raw: str | Iterable[str] | None) -> list[str]:
    """Normalize a comma string or list into an ordered, de-duplicated list of known providers."""
    if raw is None:
        return []
    parts = raw.split(",") if isinstance(raw, str) else list(raw)
    chain: list[str] = []
    for part in parts:
        key = str(part or "").strip().lower()
        if key in SUPPORTED_TRANSLATION_PROVIDERS and key not in chain:
            chain.append(key)
    return chain


def _coerce_items(value: Any) -> list[dict] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            match = _JSON_ARRAY_RE.search(value)
            if not match:
                return None
            try:
                value = json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    if isinstance(value, dict):
        value = value.get("items")
        if isinstance(value, str):
            return _coerce_items(value)
    if isinstance(value, list):
        return [entry for entry in value if isinstance(entry, dict)]
    return None


async def _post_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any],
    provider_label: str,
) -> dict[str, Any]:
    last_error = ""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            resp = await client.post(url, headers=headers, json=body)
        except httpx.HTTPError as err:
            last_error = f"Lỗi kết nối {provider_label}: {type(err).__name__}"
            if attempt < _MAX_ATTEMPTS:
                await asyncio.sleep(1.5 * attempt)
                continue
            raise TranslationProviderError(last_error) from err

        if resp.status_code in _RETRYABLE_STATUS and attempt < _MAX_ATTEMPTS:
            try:
                retry_after = float(resp.headers.get("retry-after", "0") or "0")
            except ValueError:
                retry_after = 0.0
            await asyncio.sleep(max(retry_after, 2.0 * attempt))
            continue

        if resp.status_code >= 400:
            detail = resp.text[:400]
            try:
                err_json = resp.json()
                err_obj = err_json.get("error") if isinstance(err_json, dict) else None
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = str(err_obj["message"])
            except ValueError:
                pass
            raise TranslationProviderError(
                f"{provider_label} trả về lỗi {resp.status_code}: {detail}"
            )
        try:
            data = resp.json()
        except ValueError as err:
            raise TranslationProviderError(
                f"{provider_label} trả về dữ liệu không phải JSON."
            ) from err
        return data if isinstance(data, dict) else {}
    raise TranslationProviderError(last_error or f"Không thể gọi {provider_label}.")


async def call_openai_chat(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_payload: str,
    tool: ToolSpec = TRANSLATION_TOOL,
) -> CallResult:
    """OpenAI Chat Completions with a forced named function call."""
    body = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
        ],
        "tool_choice": {"type": "function", "function": {"name": tool.name}},
        "max_completion_tokens": 16384,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        data = await _post_with_retries(
            client,
            OPENAI_CHAT_COMPLETIONS_URL,
            headers=headers,
            body=body,
            provider_label="OpenAI API",
        )
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or 0)
        usage_tuple = (max(0, prompt_tokens - cached), output_tokens, 0, cached)

        choices = data.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        for call in message.get("tool_calls") or []:
            fn = (call or {}).get("function") or {}
            if fn.get("name") == tool.name:
                items = _coerce_items(fn.get("arguments"))
                if items is not None:
                    return items, *usage_tuple
        items = _coerce_items(message.get("content") or "")
        if items is not None:
            return items, *usage_tuple
        logger.warning("OpenAI response missing tool call items (attempt=%d/%d)", attempt, _MAX_ATTEMPTS)
        if attempt < _MAX_ATTEMPTS:
            await asyncio.sleep(1.5 * attempt)
    raise TranslationProviderError("OpenAI không trả về danh sách phụ đề hợp lệ.")


async def call_gemini_generate(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_payload: str,
    tool: ToolSpec = TRANSLATION_TOOL,
) -> CallResult:
    """Gemini generateContent with function calling forced (`mode: ANY`)."""
    body = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
        "tools": [
            {
                "functionDeclarations": [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    }
                ]
            }
        ],
        "toolConfig": {
            "functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [tool.name]}
        },
        "generationConfig": {"maxOutputTokens": 16384},
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    url = GEMINI_GENERATE_URL_TEMPLATE.format(model=model_name.strip())
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        data = await _post_with_retries(
            client, url, headers=headers, body=body, provider_label="Gemini API"
        )
        usage = data.get("usageMetadata") or {}
        prompt_tokens = int(usage.get("promptTokenCount") or 0)
        cached = int(usage.get("cachedContentTokenCount") or 0)
        output_tokens = int(usage.get("candidatesTokenCount") or 0) + int(
            usage.get("thoughtsTokenCount") or 0
        )
        usage_tuple = (max(0, prompt_tokens - cached), output_tokens, 0, cached)

        text_parts: list[str] = []
        for candidate in data.get("candidates") or []:
            for part in ((candidate or {}).get("content") or {}).get("parts") or []:
                fn = (part or {}).get("functionCall")
                if isinstance(fn, dict) and fn.get("name") == tool.name:
                    items = _coerce_items(fn.get("args"))
                    if items is not None:
                        return items, *usage_tuple
                if isinstance((part or {}).get("text"), str):
                    text_parts.append(part["text"])
        items = _coerce_items("\n".join(text_parts)) if text_parts else None
        if items is not None:
            return items, *usage_tuple
        logger.warning("Gemini response missing function call items (attempt=%d/%d)", attempt, _MAX_ATTEMPTS)
        if attempt < _MAX_ATTEMPTS:
            await asyncio.sleep(1.5 * attempt)
    raise TranslationProviderError("Gemini không trả về danh sách phụ đề hợp lệ.")


@dataclass(frozen=True, slots=True)
class TranslationProviderConfig:
    name: str
    api_key: str
    model: str
    input_cost_per_mtok: float
    output_cost_per_mtok: float

    @property
    def usable(self) -> bool:
        return bool(self.api_key.strip() and self.model.strip())


@dataclass(slots=True)
class ProviderUsage:
    provider: str
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class TranslationProviderChain:
    """Ordered provider fallback. A provider that fails is skipped for the rest of the job."""

    providers: list[TranslationProviderConfig]
    callers: dict[str, ProviderCall] = field(default_factory=dict)
    _disabled: set[str] = field(default_factory=set)
    _usage: dict[str, ProviderUsage] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        defaults: dict[str, ProviderCall] = {
            PROVIDER_OPENAI: call_openai_chat,
            PROVIDER_GEMINI: call_gemini_generate,
        }
        for name, fn in defaults.items():
            self.callers.setdefault(name, fn)

    @property
    def usable_providers(self) -> list[TranslationProviderConfig]:
        return [p for p in self.providers if p.usable and p.name in self.callers]

    @property
    def primary(self) -> TranslationProviderConfig | None:
        usable = self.usable_providers
        return usable[0] if usable else None

    async def call(
        self,
        client: httpx.AsyncClient,
        *,
        system_prompt: str,
        user_payload: str,
        tool: ToolSpec = TRANSLATION_TOOL,
    ) -> CallResult:
        # Callers written before there was a second tool do not know the argument.
        extra = {} if tool is TRANSLATION_TOOL else {"tool": tool}
        errors: list[str] = []
        for provider in self.usable_providers:
            if provider.name in self._disabled:
                continue
            caller = self.callers[provider.name]
            try:
                result = await caller(
                    client,
                    api_key=provider.api_key,
                    model_name=provider.model,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    **extra,
                )
            except Exception as exc:  # noqa: BLE001 - any provider failure triggers fallback
                errors.append(f"{PROVIDER_LABELS.get(provider.name, provider.name)}: {exc}")
                async with self._lock:
                    self._disabled.add(provider.name)
                logger.warning(
                    "Translation provider %s (%s) failed, trying next in chain: %s",
                    provider.name,
                    provider.model,
                    exc,
                )
                continue
            await self._record(provider, result)
            return result
        if not errors:
            raise TranslationProviderError("Chưa cấu hình nhà cung cấp dịch thuật nào có API key.")
        raise TranslationProviderError(" | ".join(errors))

    async def _record(self, provider: TranslationProviderConfig, result: CallResult) -> None:
        _items, in_tok, out_tok, cw_tok, cr_tok = result
        async with self._lock:
            entry = self._usage.get(provider.name)
            if entry is None:
                entry = ProviderUsage(provider=provider.name, model=provider.model)
                self._usage[provider.name] = entry
            entry.calls += 1
            entry.input_tokens += int(in_tok)
            entry.output_tokens += int(out_tok)
            entry.cache_write_tokens += int(cw_tok)
            entry.cache_read_tokens += int(cr_tok)
            entry.cost_usd = estimate_claude_cost_usd(
                entry.input_tokens,
                entry.output_tokens,
                cache_creation_input_tokens=entry.cache_write_tokens,
                cache_read_input_tokens=entry.cache_read_tokens,
                input_cost_per_mtok=provider.input_cost_per_mtok,
                output_cost_per_mtok=provider.output_cost_per_mtok,
            )

    def usage_breakdown(self) -> list[ProviderUsage]:
        order = {p.name: i for i, p in enumerate(self.providers)}
        return sorted(self._usage.values(), key=lambda u: order.get(u.provider, 99))

    @property
    def model_label(self) -> str:
        used = self.usage_breakdown()
        if not used:
            primary = self.primary
            return primary.model if primary else ""
        return " + ".join(u.model for u in used)


def resolve_provider_configs(
    chain: Iterable[str],
    *,
    anthropic_api_key: str | None = None,
    openai_api_key: str | None = None,
    gemini_api_key: str | None = None,
) -> list[TranslationProviderConfig]:
    """Build provider configs (keys, models, rates) for an ordered chain from settings + overrides."""
    configs: list[TranslationProviderConfig] = []
    for name in parse_provider_chain(list(chain)):
        if name == PROVIDER_ANTHROPIC:
            configs.append(
                TranslationProviderConfig(
                    name=name,
                    api_key=(anthropic_api_key if anthropic_api_key is not None else settings.ANTHROPIC_API_KEY) or "",
                    model=settings.CLAUDE_TRANSLATION_MODEL,
                    input_cost_per_mtok=settings.CLAUDE_INPUT_COST_PER_MTOK,
                    output_cost_per_mtok=settings.CLAUDE_OUTPUT_COST_PER_MTOK,
                )
            )
        elif name == PROVIDER_OPENAI:
            configs.append(
                TranslationProviderConfig(
                    name=name,
                    api_key=(openai_api_key if openai_api_key is not None else settings.OPENAI_API_KEY) or "",
                    model=settings.OPENAI_TRANSLATION_MODEL,
                    input_cost_per_mtok=settings.OPENAI_INPUT_COST_PER_MTOK,
                    output_cost_per_mtok=settings.OPENAI_OUTPUT_COST_PER_MTOK,
                )
            )
        elif name == PROVIDER_GEMINI:
            configs.append(
                TranslationProviderConfig(
                    name=name,
                    api_key=(gemini_api_key if gemini_api_key is not None else settings.GEMINI_API_KEY) or "",
                    model=settings.GEMINI_TRANSLATION_MODEL,
                    input_cost_per_mtok=settings.GEMINI_TRANSLATION_INPUT_COST_PER_MTOK,
                    output_cost_per_mtok=settings.GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK,
                )
            )
    return configs


def default_provider_chain() -> list[str]:
    chain = parse_provider_chain(settings.TRANSLATION_PROVIDER_CHAIN)
    return chain or [PROVIDER_ANTHROPIC]
