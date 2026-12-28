from datetime import datetime, timezone
from uuid import uuid4

import pytest

from backend.app.models.market import ApiUsageLog
from backend.app.modules.markets import market_service


def _row(service_type, cost):
    return ApiUsageLog(
        user_id=uuid4(), service_type=service_type, provider="anthropic", model_name="m", cost_usd=cost,
        input_tokens=10, cache_write_tokens=0, cache_read_tokens=0, output_tokens=5, characters_count=0,
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_srt_files_have_their_own_cost_and_still_count_as_translation():
    rows = [_row("translation", 0.5), _row("srt_translation", 0.2), _row("tts", 1.0)]

    class Db:
        async def execute(self, _stmt):
            return self

        def scalars(self):
            return self

        def all(self):
            return rows

        async def get(self, *_args):
            return None

    usage = await market_service.get_daily_api_usage(uuid4(), Db(), days=7)
    # The page picks its part out of `by_model`, so the two kinds must stay separate there.
    assert {i.service_type: i.cost_usd for i in usage.translation_days[0].by_model} == {
        "translation": 0.5, "srt_translation": 0.2
    }
    assert usage.translation_days[0].total_cost_usd == pytest.approx(0.7)
    assert usage.period_total_cost_usd == pytest.approx(1.7)
