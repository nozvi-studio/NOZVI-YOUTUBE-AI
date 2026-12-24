"""Pick the one market the team uses for each code.

Several accounts may have created the same code before markets were shared. The extra
copies stay in the database (paused), so videos made with them must follow the market
that is in use.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone

from backend.app.models.market import Market

_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


def _preference(market: Market) -> tuple[bool, datetime, str]:
    # The id only breaks ties, so every machine picks the same copy.
    updated_at = getattr(market, "updated_at", None) or _OLDEST
    return bool(market.is_active), updated_at, str(market.id)


def canonical_markets(markets: Iterable[Market]) -> dict[str, Market]:
    """One market per upper-cased code: active first, then latest `updated_at`."""
    chosen: dict[str, Market] = {}
    for market in markets:
        code = (market.code or "").strip().upper()
        if code and (code not in chosen or _preference(market) > _preference(chosen[code])):
            chosen[code] = market
    return chosen


def replaced_market_ids(markets: Iterable[Market]) -> dict[str, str]:
    """`str(id)` of every other copy -> `str(id)` of the market that replaces it."""
    rows = list(markets)
    canonical = canonical_markets(rows)
    replaced: dict[str, str] = {}
    for market in rows:
        keeper = canonical.get((market.code or "").strip().upper())
        if keeper is not None and keeper.id != market.id:
            replaced[str(market.id)] = str(keeper.id)
    return replaced
