import asyncio
import httpx
import pytest

from backend.app.modules.research.transcript import (
    clear_transcript_cache,
    decode_transcript_entities,
    fetch_video_transcript,
    format_timestamp,
    select_original_caption_track,
    TranscriptUnavailableError,
)


def test_format_timestamp():
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(65) == "01:05"
    assert format_timestamp(3665) == "01:01:05"


def test_decode_transcript_entities():
    raw = "&amp; &lt;b&gt;Hello&lt;/b&gt; &quot;World&quot; &#39;Test&#39;"
    assert decode_transcript_entities(raw) == '& Hello "World" \'Test\''
    assert decode_transcript_entities("<font color='red'>Text</font>") == "Text"


def test_select_original_caption_track():
    tracks = [
        {"languageCode": "ar", "name": {"simpleText": "Arabic"}},
        {"languageCode": "vi", "name": {"simpleText": "Vietnamese"}},
        {"languageCode": "en", "name": {"simpleText": "English"}},
    ]
    # Prefer original language vi over ar index 0
    selected = select_original_caption_track(tracks, "vi")
    assert selected["languageCode"] == "vi"

    # Fallback to vi or en when ar is index 0
    fallback = select_original_caption_track(tracks, "")
    assert fallback["languageCode"] in ("vi", "en")


def test_transcript_unavailable_error():
    err = TranscriptUnavailableError("Custom message")
    assert str(err) == "Custom message"
    clear_transcript_cache()


def test_fetch_video_transcript_mock():
    clear_transcript_cache()

    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "youtubei/v1/player" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "captions": {
                            "playerCaptionsTracklistRenderer": {
                                "captionTracks": [
                                    {
                                        "baseUrl": "https://www.youtube.com/api/timedtext?v=vid_test&lang=vi",
                                        "name": {"simpleText": "Vietnamese"},
                                        "languageCode": "vi",
                                        "vssId": ".vi",
                                    }
                                ]
                            }
                        }
                    },
                )
            if "timedtext" in url_str:
                body = (
                    '<transcript>'
                    '<text start="0.5" dur="2.0">Xin chào các bạn</text>'
                    '<text start="3.0" dur="2.5">Chào mừng đến với NOZVI</text>'
                    '</transcript>'
                )
                return httpx.Response(200, text=body)
            return httpx.Response(404)

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            res = await fetch_video_transcript("vid_test", client=client)

        assert res["videoId"] == "vid_test"
        assert res["languageCode"] == "vi"
        assert len(res["segments"]) == 2
        assert "Xin chào các bạn" in res["plainText"]

    asyncio.run(_run())
