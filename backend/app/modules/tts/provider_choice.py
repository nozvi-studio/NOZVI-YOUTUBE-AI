"""Which engine reads a market aloud.

The user of a machine saves a provider for that machine. Without one the machine follows the
switch the admins set for the team. A language vina-tts cannot read goes to OmniVoice.
"""

from __future__ import annotations

import re
from typing import Any
import unicodedata

from backend.app.modules.tts import tts_vina, voice_catalog
from backend.app.shared import machine_settings

OMNIVOICE = "omnivoice"
GEMINI = "gemini_tts"
FREE_PROVIDERS = (OMNIVOICE, tts_vina.PROVIDER)

# Whole words that name a language vina-tts reads. A name found nowhere here goes to OmniVoice:
# guessing from a similar name would read the text in the wrong language.
_VINA_LANGUAGE_NAMES: dict[str, str] = {
    "en": "tiếng anh|tieng anh|tiếng mỹ|english",
    "ko": "tiếng hàn|tieng han|hàn quốc|korean",
    "ja": "tiếng nhật|tieng nhat|nhật bản|japanese",
    "id": "indonesia|indonesian",
    "es": "tây ban nha|tay ban nha|spanish|español|espanol",
    "fr": "tiếng pháp|tieng phap|french|français|francais",
    "ar": "ả rập|a rap|arabic",
    "hi": "hindi",
    "ru": "tiếng nga|tieng nga|russian",
    "tr": "thổ nhĩ kỳ|thổ nhĩ kì|tho nhi ky|turkish|türkçe",
}


def shared_provider(config: Any) -> str:
    raw = (getattr(config, "tts_provider", None) or OMNIVOICE).strip().lower()
    return OMNIVOICE if raw in ("", "edge_tts") else raw


def saved_provider() -> str | None:
    """The choice saved on this machine; None when there is none this version knows."""
    saved = machine_settings.load_tts_provider()
    return saved if saved in (*FREE_PROVIDERS, GEMINI) else None


def active_provider(config: Any) -> str:
    return saved_provider() or shared_provider(config)


def vina_language(market: Any) -> str | None:
    """The language vina-tts reads this market in, if it can. The language name decides."""
    name = unicodedata.normalize("NFC", getattr(market, "target_language", "") or "").strip().lower()
    if name in tts_vina.LANGUAGES:
        return name
    if name:
        for language, names in _VINA_LANGUAGE_NAMES.items():
            if re.search(rf"\b(?:{names})\b", name):
                return language
        return None
    language = voice_catalog.language_of_market_code(getattr(market, "code", ""))
    return language if language in tts_vina.LANGUAGES else None


def provider_for_market(provider: str, market: Any) -> str:
    if provider == tts_vina.PROVIDER and vina_language(market) is None:
        return OMNIVOICE
    return provider


def selectable_providers(config: Any, *, is_admin: bool) -> list[str]:
    """Gemini costs money: members may use it only where the team already does."""
    if is_admin or shared_provider(config) == GEMINI:
        return [*FREE_PROVIDERS, GEMINI]
    return list(FREE_PROVIDERS)
