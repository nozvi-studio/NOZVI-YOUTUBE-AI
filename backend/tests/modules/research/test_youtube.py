import asyncio
from datetime import datetime, timezone
import httpx
import pytest

from backend.app.modules.research.youtube import (
    calculate_engagement_metrics,
    calculate_view_velocity,
    clamp_scan_limit,
    fetch_channel_top_videos,
    format_duration,
    parse_channel_identifier,
    parse_iso8601_duration,
)


def test_parse_channel_identifier():
    assert parse_channel_identifier(
        "https://www.youtube.com/@MrBeast/videos?view=0"
    ) == {"type": "handle", "value": "@MrBeast"}
    assert parse_channel_identifier("@veritasium") == {
        "type": "handle",
        "value": "@veritasium",
    }
    assert parse_channel_identifier(
        "https://youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA/featured"
    ) == {"type": "id", "value": "UCX6OQ3DkcsbYNE6H8uQQuVA"}
    assert parse_channel_identifier("https://www.youtube.com/user/LinusTechTips") == {
        "type": "username",
        "value": "LinusTechTips",
    }
    assert parse_channel_identifier("https://www.youtube.com/c/Fireship") == {
        "type": "custom",
        "value": "Fireship",
    }


def test_parse_iso8601_duration_and_format():
    assert parse_iso8601_duration("PT45S") == 45
    assert parse_iso8601_duration("PT1M") == 60
    assert parse_iso8601_duration("PT12M30S") == 750
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("P0D") == 0
    assert parse_iso8601_duration("") == 0

    assert format_duration(750) == "12:30"
    assert format_duration(3723) == "01:02:03"


def test_calculate_view_velocity():
    now = datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone.utc)
    # 10 minutes ago -> clamped to 0.5h -> 1000 / 0.5 = 2000 views/h
    res1 = calculate_view_velocity(1000, "2026-11-11T11:50:00Z", now)
    assert res1["elapsedHours"] == 0.5
    assert res1["viewVelocity"] == 2000.0

    # 2 hours ago -> 5000 / 2.0 = 2500 views/h
    res2 = calculate_view_velocity(5000, "2026-11-11T10:00:00Z", now)
    assert res2["elapsedHours"] == 2.0
    assert res2["viewVelocity"] == 2500.0


def test_calculate_engagement_metrics():
    res = calculate_engagement_metrics(1000, 50, 10)
    assert res["likeCount"] == 50
    assert res["commentCount"] == 10
    assert res["engagementCount"] == 60
    assert res["engagementRate"] == 6.0

    # Zero views
    res_zero = calculate_engagement_metrics(0, 0, 0)
    assert res_zero["engagementRate"] == 0.0


def test_clamp_scan_limit():
    assert clamp_scan_limit(10) == 10
    assert clamp_scan_limit(0) == 1
    assert clamp_scan_limit(300) == 200
    assert clamp_scan_limit("invalid") == 50


def test_fetch_channel_top_videos_mock():
    async def _run():
        now = datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone.utc)

        def mock_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "/channels" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "UC_TEST",
                                "snippet": {"title": "Test Channel"},
                                "contentDetails": {
                                    "relatedPlaylists": {"uploads": "UU_TEST"}
                                },
                            }
                        ]
                    },
                )
            if "/playlistItems" in url_str:
                items = [
                    {"contentDetails": {"videoId": "short_vid"}},
                    {"contentDetails": {"videoId": "live_vid"}},
                ]
                for i in range(1, 13):
                    items.append({"contentDetails": {"videoId": f"vid_{i}"}})
                return httpx.Response(200, json={"items": items})
            if "/videos" in url_str:
                video_items = [
                    {
                        "id": "short_vid",
                        "snippet": {
                            "title": "Short 59s",
                            "publishedAt": "2026-11-11T11:00:00Z",
                            "thumbnails": {},
                        },
                        "contentDetails": {"duration": "PT59S"},
                        "statistics": {"viewCount": "999999"},
                    },
                    {
                        "id": "live_vid",
                        "snippet": {
                            "title": "Upcoming Live",
                            "publishedAt": "2026-11-11T11:00:00Z",
                            "thumbnails": {},
                        },
                        "contentDetails": {"duration": "P0D"},
                        "statistics": {},
                    },
                ]
                for i in range(1, 13):
                    video_items.append(
                        {
                            "id": f"vid_{i}",
                            "snippet": {
                                "title": f"Long Video {i}",
                                "publishedAt": "2026-11-11T10:00:00Z",
                                "thumbnails": {
                                    "medium": {"url": f"https://img/{i}.jpg"}
                                },
                            },
                            "contentDetails": {"duration": "PT10M5S"},
                            "statistics": {"viewCount": str(i * 1000)},
                        }
                    )
                return httpx.Response(200, json={"items": video_items})
            return httpx.Response(404)

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            result = await fetch_channel_top_videos(
                "https://www.youtube.com/@TestChannel/videos",
                "FAKE_KEY",
                scan_limit=50,
                max_videos=10,
                client=client,
                now=now,
            )

        assert result["error"] is None
        assert result["channelTitle"] == "Test Channel"
        assert len(result["videos"]) == 10
        assert result["videos"][0]["videoId"] == "vid_12"
        assert result["videos"][0]["viewVelocity"] == 6000.0
        assert result["videos"][9]["videoId"] == "vid_3"
        assert all(v["durationSeconds"] >= 60 for v in result["videos"])

    asyncio.run(_run())
