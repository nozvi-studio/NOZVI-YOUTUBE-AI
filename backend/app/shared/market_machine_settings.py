"""How a market is read aloud is set per machine; everything else is shared by the team.

The shared `Market` row only provides the starting speed and characters per second; voices
and climax settings exist on the machine alone. Code that translates or speaks
must read the market through `with_machine_settings`.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from backend.app.models.market import Market
from backend.app.shared import machine_settings

_TEXT_FIELDS = (
    "tts_voice_male",
    "tts_voice_female",
    "tts_ref_audio_male",
    "tts_ref_text_male",
    "tts_ref_audio_female",
    "tts_ref_text_female",
    "vina_voice_male",
    "vina_voice_female",
)
# Same limits as the market form.
_NUMBER_LIMITS = {"chars_per_second": (0.1, 50.0), "tts_speaking_rate": (0.5, 2.0)}

MACHINE_MARKET_FIELDS: tuple[str, ...] = (*_NUMBER_LIMITS, *_TEXT_FIELDS, "tts_climax_config")


def _is_valid(name: str, value: Any) -> bool:
    if name in _NUMBER_LIMITS:
        low, high = _NUMBER_LIMITS[name]
        return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
    if name in _TEXT_FIELDS:
        return isinstance(value, str)
    return name == "tts_climax_config" and isinstance(value, dict)


def with_machine_settings(market: Any) -> SimpleNamespace:
    """A read-only copy of the market with this machine's reading settings applied.

    It is a copy on purpose: changing the ORM row would publish the values to every machine
    on the next commit.
    """
    values = {
        column.key: getattr(market, column.key)
        for column in Market.__table__.columns
        if hasattr(market, column.key)
    }
    # `market` may already be such a copy, so keep the voices it carries.
    values.update({name: getattr(market, name, "") for name in _TEXT_FIELDS})
    values["tts_climax_config"] = getattr(market, "tts_climax_config", None)
    saved = machine_settings.load_market_settings(str(values.get("code") or ""))
    values.update({name: value for name, value in saved.items() if _is_valid(name, value)})
    return SimpleNamespace(**values)


def save_machine_settings(market: Any, **changes: Any) -> None:
    """Store reading settings of this market's code on this machine only."""
    unknown = set(changes) - set(MACHINE_MARKET_FIELDS)
    if unknown:
        raise ValueError(f"Not a per-machine market field: {sorted(unknown)}")
    machine_settings.save_market_settings(market.code, changes)
