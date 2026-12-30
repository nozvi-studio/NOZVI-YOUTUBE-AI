"""Which markets an account may start or change work for.

Admins may use every market; members only those granted in `Profile.allowed_market_ids`.
Viewing, downloading and stopping work are never checked. The worker does not check either:
work that is already queued finishes even if the grant was taken back.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeVar
from uuid import UUID

from fastapi import HTTPException, status

from backend.app.models.profile import Profile

MARKET_NOT_GRANTED_DETAIL = (
    "Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên."
)

MarketId = TypeVar("MarketId", UUID, str)


def can_use(profile: Profile, market_id: UUID | str) -> bool:
    if profile.role == "admin":
        return True
    return str(market_id) in (profile.allowed_market_ids or ())


def ensure_can_use(profile: Profile, market_ids: Iterable[UUID | str]) -> None:
    """Refuse the whole request when it names a market that was not granted."""
    if not all(can_use(profile, market_id) for market_id in market_ids):
        raise HTTPException(status.HTTP_403_FORBIDDEN, MARKET_NOT_GRANTED_DETAIL)


def usable(profile: Profile, market_ids: Iterable[MarketId]) -> list[MarketId]:
    """The granted ones, in the same order."""
    return [market_id for market_id in market_ids if can_use(profile, market_id)]
