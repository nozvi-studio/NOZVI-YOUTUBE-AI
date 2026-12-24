"""Find the market of a code, including the old copies that were merged into it.

Several accounts once had their own copy of a code. The copies are gone from the database,
but videos on a machine may still carry their ids and must follow the market in use.
"""

from __future__ import annotations

from collections.abc import Iterable

from backend.app.models.market import Market


def canonical_markets(markets: Iterable[Market]) -> dict[str, Market]:
    """The market of each upper-cased code."""
    return {code: market for market in markets if (code := (market.code or "").strip().upper())}


def replaced_market_ids(markets: Iterable[Market]) -> dict[str, str]:
    """`str(id)` of every merged copy -> `str(id)` of the market that replaces it."""
    return {str(old_id): str(market.id) for market in markets for old_id in market.previous_ids or ()}
