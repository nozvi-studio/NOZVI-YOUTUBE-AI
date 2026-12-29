from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest

from backend.app.shared import market_access

KR, JP, TH = uuid4(), uuid4(), uuid4()


def _member(*granted):
    return SimpleNamespace(role="member", allowed_market_ids=[str(m) for m in granted])


def test_a_member_may_use_only_granted_markets():
    member = _member(KR)
    assert market_access.can_use(member, KR)
    assert market_access.can_use(member, str(KR))
    assert not market_access.can_use(member, JP)


@pytest.mark.parametrize("stored", [None, []])
def test_an_admin_needs_no_grant(stored):
    assert market_access.can_use(SimpleNamespace(role="admin", allowed_market_ids=stored), KR)


@pytest.mark.parametrize("stored", [None, []])
def test_missing_grants_mean_no_market(stored):
    assert not market_access.can_use(SimpleNamespace(role="member", allowed_market_ids=stored), KR)


def test_one_market_not_granted_refuses_the_whole_request():
    market_access.ensure_can_use(_member(KR, JP), [KR, JP])
    market_access.ensure_can_use(_member(), [])
    with pytest.raises(HTTPException) as err:
        market_access.ensure_can_use(_member(KR), [KR, JP])
    assert err.value.status_code == 403
    assert err.value.detail == "Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên."


def test_usable_keeps_the_order_and_the_type():
    assert market_access.usable(_member(JP, KR), [KR, TH, JP]) == [KR, JP]
    assert market_access.usable(_member(KR), [str(TH), str(KR)]) == [str(KR)]
