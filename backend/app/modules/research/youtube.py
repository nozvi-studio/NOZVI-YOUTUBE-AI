import re
from datetime import datetime, timezone
from urllib.parse import urlparse, unquote
import httpx

YT_API_BASE = "https://www.googleapis.com/youtube/v3"


def parse_channel_identifier(raw_input: str) -> dict:
    """Normalize a raw YouTube channel link or handle into { type, value }.
    Supports @handle, /channel/UC..., /user/..., /c/..., with trailing path segments or query strings.
    """
    trimmed = str(raw_input or "").strip()
    if not trimmed:
        raise ValueError("Đường dẫn kênh không được để trống.")

    if trimmed.startswith("@"):
        handle_part = re.split(r"[/?#]", trimmed)[0]
        return {"type": "handle", "value": handle_part}

    if re.match(r"^UC[\w-]{20,}$", trimmed):
        return {"type": "id", "value": trimmed}

    pathname = trimmed
    try:
        with_protocol = (
            trimmed if re.match(r"^https?://", trimmed, re.I) else f"https://{trimmed}"
        )
        parsed = urlparse(with_protocol)
        pathname = unquote(parsed.path)
    except Exception:
        pathname = re.split(r"[?#]", trimmed)[0]

    segments = [s for s in pathname.split("/") if s]
    if not segments:
        raise ValueError(f"Không nhận diện được kênh từ: {raw_input}")

    if segments[0].startswith("@"):
        return {"type": "handle", "value": segments[0]}
    if segments[0] == "channel" and len(segments) > 1:
        return {"type": "id", "value": segments[1]}
    if segments[0] == "user" and len(segments) > 1:
        return {"type": "username", "value": segments[1]}
    if segments[0] == "c" and len(segments) > 1:
        return {"type": "custom", "value": segments[1]}

    return {"type": "custom", "value": segments[0]}


def parse_iso8601_duration(duration_str: str) -> int:
    """Parse ISO 8601 duration (e.g. PT12M30S, PT1H2M3S) into seconds."""
    if not duration_str or not isinstance(duration_str, str):
        return 0
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration_str)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def format_duration(total_seconds: int) -> str:
    """Format duration seconds into mm:ss or hh:mm:ss."""
    sec = max(0, int(total_seconds or 0))
    hours = sec // 3600
    minutes = (sec % 3600) // 60
    seconds = sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def calculate_view_velocity(
    view_count: int, published_at_iso: str, now: datetime | None = None
) -> dict:
    """Calculate elapsed hours (clamped to minimum 0.5h) and view velocity (views/hour)."""
    views = max(0, int(view_count or 0))
    if now is None:
        now = datetime.now(timezone.utc)

    try:
        published_date = datetime.fromisoformat(
            published_at_iso.replace("Z", "+00:00")
        )
    except Exception:
        published_date = now

    diff_seconds = (now - published_date).total_seconds()
    raw_hours = diff_seconds / 3600.0 if diff_seconds > 0 else 0.5
    elapsed_hours = max(0.5, round(raw_hours, 2))
    view_velocity = round((views / elapsed_hours), 1)
    return {"elapsedHours": elapsed_hours, "viewVelocity": view_velocity}


def clamp_scan_limit(raw_limit, default_limit: int = 50) -> int:
    """Clamp scanLimit into safe bounds [1, 200] with default 50."""
    try:
        val = int(raw_limit)
        return min(200, max(1, val))
    except (TypeError, ValueError):
        return default_limit


def calculate_engagement_metrics(
    view_count: int, raw_like_count=0, raw_comment_count=0
) -> dict:
    """Calculate likeCount, commentCount, engagementCount (like + comment), and engagementRate (%)."""
    views = max(0, int(view_count or 0))
    try:
        like_count = max(0, int(raw_like_count or 0))
    except (TypeError, ValueError):
        like_count = 0

    try:
        comment_count = max(0, int(raw_comment_count or 0))
    except (TypeError, ValueError):
        comment_count = 0

    engagement_count = like_count + comment_count
    engagement_rate = (
        round((engagement_count / views) * 100, 2) if views > 0 else 0.0
    )
    return {
        "likeCount": like_count,
        "commentCount": comment_count,
        "engagementCount": engagement_count,
        "engagementRate": engagement_rate,
    }


async def resolve_channel_record(
    identifier: dict, api_key: str, client: httpx.AsyncClient
) -> dict | None:
    def build_channels_params(param_name: str, param_value: str) -> dict:
        return {
            "part": "snippet,contentDetails",
            param_name: param_value,
            "key": api_key,
        }

    id_type = identifier.get("type")
    id_val = identifier.get("value", "")

    if id_type == "handle":
        params = build_channels_params("forHandle", id_val)
    elif id_type == "id":
        params = build_channels_params("id", id_val)
    elif id_type == "username":
        params = build_channels_params("forUsername", id_val)
    else:
        params = build_channels_params(
            "forHandle", f"@{id_val.lstrip('@')}"
        )

    res = await client.get(f"{YT_API_BASE}/channels", params=params)
    if not res.is_success:
        err_msg = f"HTTP {res.status_code}"
        try:
            err_msg = res.json().get("error", {}).get("message", err_msg)
        except Exception:
            pass
        raise RuntimeError(f"Lỗi YouTube API (channels): {err_msg}")

    data = res.json()
    items = data.get("items", [])
    if isinstance(items, list) and len(items) > 0:
        return items[0]

    if id_type in ("custom", "username"):
        search_params = {
            "part": "snippet",
            "type": "channel",
            "maxResults": "1",
            "q": id_val,
            "key": api_key,
        }
        search_res = await client.get(f"{YT_API_BASE}/search", params=search_params)
        if search_res.is_success:
            s_data = search_res.json()
            s_items = s_data.get("items", [])
            if s_items:
                found_id = (
                    s_items[0].get("snippet", {}).get("channelId")
                    or s_items[0].get("id", {}).get("channelId")
                )
                if found_id:
                    by_id_res = await client.get(
                        f"{YT_API_BASE}/channels",
                        params=build_channels_params("id", found_id),
                    )
                    if by_id_res.is_success:
                        by_id_data = by_id_res.json()
                        b_items = by_id_data.get("items", [])
                        if b_items:
                            return b_items[0]

    return None


async def fetch_channel_top_videos(
    raw_input: str,
    api_key: str,
    scan_limit: int = 50,
    max_videos: int = 10,
    client: httpx.AsyncClient | None = None,
    now: datetime | None = None,
) -> dict:
    if now is None:
        now = datetime.now(timezone.utc)

    scan_limit_clamped = clamp_scan_limit(scan_limit, 50)
    max_videos_clamped = max(1, int(max_videos or 10))

    should_close_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=30.0)
        should_close_client = True

    try:
        identifier = parse_channel_identifier(raw_input)
        channel_item = await resolve_channel_record(identifier, api_key, client)

        if not channel_item:
            return {
                "inputUrl": raw_input,
                "channelId": None,
                "channelTitle": raw_input,
                "scannedCount": 0,
                "videos": [],
                "error": "Không tìm thấy kênh YouTube này.",
            }

        channel_id = channel_item.get("id")
        channel_title = channel_item.get("snippet", {}).get("title") or raw_input
        uploads_playlist_id = (
            channel_item.get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )

        if not uploads_playlist_id:
            return {
                "inputUrl": raw_input,
                "channelId": channel_id,
                "channelTitle": channel_title,
                "scannedCount": 0,
                "videos": [],
                "error": "Kênh không có danh sách video tải lên.",
            }

        video_ids = []
        next_page_token = ""

        while len(video_ids) < scan_limit_clamped:
            remaining = scan_limit_clamped - len(video_ids)
            batch_size = min(50, remaining)

            pl_params = {
                "part": "contentDetails",
                "playlistId": uploads_playlist_id,
                "maxResults": str(batch_size),
                "key": api_key,
            }
            if next_page_token:
                pl_params["pageToken"] = next_page_token

            pl_res = await client.get(
                f"{YT_API_BASE}/playlistItems", params=pl_params
            )
            if not pl_res.is_success:
                err_msg = f"HTTP {pl_res.status_code}"
                try:
                    err_msg = pl_res.json().get("error", {}).get("message", err_msg)
                except Exception:
                    pass
                raise RuntimeError(f"Lỗi lấy playlistItems ({err_msg})")

            pl_data = pl_res.json()
            items = pl_data.get("items", [])
            page_ids = [
                it.get("contentDetails", {}).get("videoId")
                for it in items
                if it.get("contentDetails", {}).get("videoId")
            ]

            if not page_ids:
                break

            for vid in page_ids:
                if len(video_ids) < scan_limit_clamped:
                    video_ids.append(vid)

            next_page_token = pl_data.get("nextPageToken", "")
            if not next_page_token:
                break

        if not video_ids:
            return {
                "inputUrl": raw_input,
                "channelId": channel_id,
                "channelTitle": channel_title,
                "scannedCount": 0,
                "videos": [],
                "error": None,
            }

        long_videos = []

        for offset in range(0, len(video_ids), 50):
            chunk_ids = video_ids[offset : offset + 50]
            vid_params = {
                "part": "snippet,contentDetails,statistics",
                "id": ",".join(chunk_ids),
                "key": api_key,
            }
            vid_res = await client.get(f"{YT_API_BASE}/videos", params=vid_params)
            if not vid_res.is_success:
                err_msg = f"HTTP {vid_res.status_code}"
                try:
                    err_msg = vid_res.json().get("error", {}).get("message", err_msg)
                except Exception:
                    pass
                raise RuntimeError(f"Lỗi lấy videos ({err_msg})")

            vid_data = vid_res.json()
            v_items = vid_data.get("items", [])

            for v in v_items:
                content_details = v.get("contentDetails", {})
                duration_str = content_details.get("duration", "")
                duration_seconds = parse_iso8601_duration(duration_str)

                # Filter out Shorts (< 60s) and upcoming/live (0s)
                if duration_seconds < 60:
                    continue

                stats = v.get("statistics", {})
                if stats.get("viewCount") is None:
                    continue

                try:
                    view_count = int(stats.get("viewCount", 0))
                except Exception:
                    view_count = 0

                snippet = v.get("snippet", {})
                published_at = snippet.get("publishedAt") or now.isoformat()

                velocity_res = calculate_view_velocity(
                    view_count, published_at, now
                )
                engagement_res = calculate_engagement_metrics(
                    view_count, stats.get("likeCount"), stats.get("commentCount")
                )

                thumbs = snippet.get("thumbnails", {})
                thumbnail_url = (
                    thumbs.get("medium", {}).get("url")
                    or thumbs.get("high", {}).get("url")
                    or thumbs.get("default", {}).get("url")
                    or ""
                )
                default_lang = (
                    snippet.get("defaultAudioLanguage")
                    or snippet.get("defaultLanguage")
                    or ""
                )

                long_videos.append(
                    {
                        "videoId": v.get("id"),
                        "title": snippet.get("title") or v.get("id"),
                        "thumbnailUrl": thumbnail_url,
                        "publishedAt": published_at,
                        "durationSeconds": duration_seconds,
                        "durationLabel": format_duration(duration_seconds),
                        "viewCount": view_count,
                        "likeCount": engagement_res["likeCount"],
                        "commentCount": engagement_res["commentCount"],
                        "engagementCount": engagement_res["engagementCount"],
                        "engagementRate": engagement_res["engagementRate"],
                        "elapsedHours": velocity_res["elapsedHours"],
                        "viewVelocity": velocity_res["viewVelocity"],
                        "defaultLanguage": default_lang,
                        "videoUrl": f"https://www.youtube.com/watch?v={v.get('id')}",
                    }
                )

        long_videos.sort(key=lambda x: x["viewVelocity"], reverse=True)

        return {
            "inputUrl": raw_input,
            "channelId": channel_id,
            "channelTitle": channel_title,
            "scannedCount": len(video_ids),
            "videos": long_videos[:max_videos_clamped],
            "error": None,
        }
    except Exception as err:
        return {
            "inputUrl": raw_input,
            "channelId": None,
            "channelTitle": raw_input,
            "scannedCount": 0,
            "videos": [],
            "error": str(err),
        }
    finally:
        if should_close_client:
            await client.aclose()
