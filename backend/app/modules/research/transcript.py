import json
import re
from collections import OrderedDict
from html import unescape
import httpx

from backend.app.shared.url_validator import validate_outbound_youtube_url

GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_AUDIO_BYTES = 24 * 1024 * 1024  # 24MB limit for Groq Whisper API
TRANSCRIPT_CACHE = OrderedDict()
MAX_CACHE_SIZE = 200

INNERTUBE_CLIENTS = [
    {
        "userAgent": "com.google.android.youtube/20.10.38 (Linux; U; Android 14) gzip",
        "client": {
            "clientName": "ANDROID",
            "clientVersion": "20.10.38",
            "androidSdkVersion": 34,
            "hl": "en",
            "gl": "US",
        },
    },
    {
        "userAgent": "com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)",
        "client": {
            "clientName": "IOS",
            "clientVersion": "20.10.4",
            "deviceMake": "Apple",
            "deviceModel": "iPhone16,2",
            "osName": "iPhone",
            "osVersion": "18.3.2.22D82",
            "hl": "en",
            "gl": "US",
        },
    },
]


class TranscriptUnavailableError(Exception):
    def __init__(
        self,
        message: str = "Video này không bật phụ đề hoặc không có bản transcript nào.",
    ):
        super().__init__(message)


def clear_transcript_cache():
    TRANSCRIPT_CACHE.clear()


def format_timestamp(seconds: float) -> str:
    sec = max(0, int(seconds or 0))
    hours = sec // 3600
    minutes = (sec % 3600) // 60
    rem_sec = sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{rem_sec:02d}"
    return f"{minutes:02d}:{rem_sec:02d}"


def decode_transcript_entities(raw_text: str) -> str:
    if not raw_text:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", str(raw_text))
    cleaned = unescape(cleaned)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def parse_timed_text_payload(body_text: str) -> list[dict]:
    trimmed = str(body_text or "").strip()
    if not trimmed:
        return []

    if trimmed.startswith("{"):
        try:
            parsed = json.loads(trimmed)
            segments = []
            for ev in parsed.get("events", []):
                segs = ev.get("segs")
                if not isinstance(segs, list):
                    continue
                raw = "".join(s.get("utf8", "") for s in segs)
                text = decode_transcript_entities(raw)
                if not text:
                    continue
                start_sec = float(ev.get("tStartMs", 0)) / 1000.0
                segments.append(
                    {
                        "start": start_sec,
                        "timestamp": format_timestamp(start_sec),
                        "text": text,
                    }
                )
            if segments:
                return segments
        except Exception:
            pass

    segments = []
    text_tag_regex = re.compile(r"<text\b([^>]*)>([\s\S]*?)</text>", re.I)
    for match in text_tag_regex.finditer(trimmed):
        attrs = match.group(1) or ""
        content = match.group(2) or ""
        start_match = re.search(r'\bstart="([\d.]+)"', attrs, re.I)
        start_sec = float(start_match.group(1)) if start_match else 0.0
        text = decode_transcript_entities(content)
        if text:
            segments.append(
                {
                    "start": start_sec,
                    "timestamp": format_timestamp(start_sec),
                    "text": text,
                }
            )

    if segments:
        return segments

    p_tag_regex = re.compile(r"<p\b([^>]*)>([\s\S]*?)</p>", re.I)
    for match in p_tag_regex.finditer(trimmed):
        attrs = match.group(1) or ""
        content = match.group(2) or ""
        t_match = re.search(r'\bt="(\d+)"', attrs, re.I)
        start_sec = float(t_match.group(1)) / 1000.0 if t_match else 0.0
        text = decode_transcript_entities(content)
        if text:
            segments.append(
                {
                    "start": start_sec,
                    "timestamp": format_timestamp(start_sec),
                    "text": text,
                }
            )

    return segments


def extract_balanced_json_array(html: str, marker: str) -> list:
    idx = html.find(marker)
    if idx == -1:
        return []
    after = html[idx + len(marker) :].lstrip()
    if not after.startswith("["):
        return []

    depth = 0
    in_string = False
    escaped = False
    end_bracket = -1

    for i, ch in enumerate(after):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    end_bracket = i
                    break

    if end_bracket == -1:
        return []

    try:
        parsed = json.loads(after[: end_bracket + 1])
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def normalize_base_lang(raw_code: str) -> str:
    if not raw_code or not isinstance(raw_code, str):
        return ""
    cleaned = re.sub(r"^(?:a\.|\.)", "", raw_code.strip(), flags=re.I)
    cleaned = re.split(r"[-_.;]", cleaned)[0].lower()
    return cleaned if re.match(r"^[a-z]{2,3}$", cleaned) else ""


def infer_lang_from_text(text: str) -> str:
    sample = str(text or "").strip()
    if not sample:
        return ""
    if re.search(
        r"[ăâđêôơưáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]",
        sample,
        re.I,
    ):
        return "vi"
    if re.search(r"[\u0600-\u06FF]", sample):
        return "ar"
    if re.search(r"[\u3040-\u30FF]", sample):
        return "ja"
    if re.search(r"[\uAC00-\uD7AF]", sample):
        return "ko"
    if re.search(r"[\u4E00-\u9FFF]", sample):
        return "zh"
    if re.search(r"[\u0400-\u04FF]", sample):
        return "ru"
    if re.search(r"[\u0E00-\u0E7F]", sample):
        return "th"
    if re.search(r"[a-zA-Z]", sample):
        return "en"
    return ""


def detect_original_language_code(
    player_data: dict | None, tracks: list = [], adaptive_formats: list = []
) -> str:
    if player_data:
        micro = (
            player_data.get("microformat", {})
            .get("playerMicroformatRenderer", {})
        )
        from_micro = normalize_base_lang(
            micro.get("defaultAudioLanguage") or micro.get("defaultLanguage")
        )
        if from_micro:
            return from_micro

        tracklist = (
            player_data.get("captions", {}).get("playerCaptionsTracklistRenderer", {})
        )
        audio_tracks = tracklist.get("audioTracks")
        if isinstance(audio_tracks, list) and audio_tracks:
            default_audio = next(
                (
                    a
                    for a in audio_tracks
                    if a.get("hasDefaultTrack") is True
                    or re.search(r"original", str(a.get("audioTrackId") or ""), re.I)
                    or str(a.get("audioTrackId") or "").endswith(".4")
                ),
                audio_tracks[0],
            )
            from_audio_id = normalize_base_lang(default_audio.get("audioTrackId", ""))
            if from_audio_id:
                return from_audio_id

    # YouTube only generates ASR captions for the video's original spoken language
    asr_track = next(
        (
            t
            for t in tracks
            if t.get("kind") == "asr" or str(t.get("vssId", "")).startswith("a.")
        ),
        None,
    )
    if asr_track and asr_track.get("languageCode"):
        from_asr = normalize_base_lang(asr_track["languageCode"])
        if from_asr:
            return from_asr

    default_format = next(
        (
            f
            for f in adaptive_formats
            if f.get("audioTrack", {}).get("audioIsDefault") is True
            or re.search(
                r"original|gốc",
                str(f.get("audioTrack", {}).get("displayName") or ""),
                re.I,
            )
        ),
        None,
    )
    if default_format and default_format.get("audioTrack", {}).get("id"):
        from_format = normalize_base_lang(default_format["audioTrack"]["id"])
        if from_format:
            return from_format

    if player_data:
        details_text = f"{player_data.get('videoDetails', {}).get('title', '')} {player_data.get('videoDetails', {}).get('shortDescription', '')}".strip()
        from_details = infer_lang_from_text(details_text)
        if from_details:
            return from_details

    return ""


def select_original_caption_track(
    tracks: list, original_lang_code: str = ""
) -> dict | None:
    if not isinstance(tracks, list) or not tracks:
        return None

    target_lang = normalize_base_lang(
        original_lang_code
    ) or detect_original_language_code(None, tracks, [])

    if target_lang:
        manual_original = next(
            (
                t
                for t in tracks
                if t.get("kind") != "asr"
                and not str(t.get("vssId", "")).startswith("a.")
                and normalize_base_lang(t.get("languageCode", "")) == target_lang
            ),
            None,
        )
        if manual_original:
            return manual_original

        asr_original = next(
            (
                t
                for t in tracks
                if normalize_base_lang(t.get("languageCode", "")) == target_lang
            ),
            None,
        )
        if asr_original:
            return asr_original

    labeled_original = next(
        (
            t
            for t in tracks
            if re.search(
                r"original|gốc",
                str(
                    t.get("name", {}).get("simpleText")
                    or (t.get("name", {}).get("runs") or [{}])[0].get("text", "")
                ),
                re.I,
            )
        ),
        None,
    )
    if labeled_original:
        return labeled_original

    if len(tracks) > 1 and normalize_base_lang(tracks[0].get("languageCode", "")) == "ar":
        vi_or_en = next(
            (
                t
                for t in tracks
                if normalize_base_lang(t.get("languageCode", "")) in ("vi", "en")
            ),
            None,
        )
        if vi_or_en:
            return vi_or_en

    return next((t for t in tracks if t.get("kind") != "asr"), tracks[0])


async def fetch_player_media_info(
    video_id: str, client: httpx.AsyncClient
) -> dict:
    tracks = []
    adaptive_formats = []
    active_user_agent = INNERTUBE_CLIENTS[0]["userAgent"]
    original_lang_code = ""

    for profile in INNERTUBE_CLIENTS:
        try:
            player_res = await client.post(
                "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": profile["userAgent"],
                },
                json={"context": {"client": profile["client"]}, "videoId": video_id},
                follow_redirects=False,
            )
            if player_res.is_success:
                player_data = player_res.json()
                player_tracks = (
                    player_data.get("captions", {})
                    .get("playerCaptionsTracklistRenderer", {})
                    .get("captionTracks")
                )
                formats = (
                    player_data.get("streamingData", {}).get("adaptiveFormats")
                )

                if (
                    isinstance(player_tracks, list)
                    and player_tracks
                    and not tracks
                ):
                    tracks = player_tracks
                    active_user_agent = profile["userAgent"]
                if isinstance(formats, list) and formats and not adaptive_formats:
                    adaptive_formats = formats
                    active_user_agent = profile["userAgent"]

                detected_lang = detect_original_language_code(
                    player_data, tracks, adaptive_formats
                )
                if detected_lang and not original_lang_code:
                    original_lang_code = detected_lang

                if tracks or adaptive_formats:
                    break
        except Exception:
            pass

    if tracks or adaptive_formats:
        return {
            "tracks": tracks,
            "adaptiveFormats": adaptive_formats,
            "userAgent": active_user_agent,
            "originalLangCode": original_lang_code,
        }

    # Fallback watch page HTML
    try:
        watch_res = await client.get(
            f"https://www.youtube.com/watch?v={video_id}",
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            follow_redirects=False,
        )
        if watch_res.is_success:
            html = watch_res.text
            if not tracks:
                tracks = extract_balanced_json_array(html, '"captionTracks":')
            if not adaptive_formats:
                adaptive_formats = extract_balanced_json_array(
                    html, '"adaptiveFormats":'
                )
            lang_match = re.search(r'"defaultAudioLanguage"\s*:\s*"([^"]+)"', html)
            original_lang_code = normalize_base_lang(
                lang_match.group(1) if lang_match else ""
            ) or detect_original_language_code(None, tracks, adaptive_formats)
    except Exception:
        pass

    return {
        "tracks": tracks,
        "adaptiveFormats": adaptive_formats,
        "userAgent": active_user_agent,
        "originalLangCode": original_lang_code,
    }


async def transcribe_with_groq_whisper(
    video_id: str,
    adaptive_formats: list,
    groq_api_key: str,
    client: httpx.AsyncClient,
    user_agent: str,
    original_lang_code: str = "",
) -> dict:
    all_audio_streams = [
        f
        for f in (adaptive_formats or [])
        if isinstance(f.get("mimeType"), str)
        and f["mimeType"].startswith("audio/")
        and f.get("url")
    ]

    original_audio_streams = [
        f
        for f in all_audio_streams
        if f.get("audioTrack", {}).get("audioIsDefault") is True
        or re.search(
            r"original|gốc",
            str(f.get("audioTrack", {}).get("displayName") or ""),
            re.I,
        )
    ]
    non_dubbed = [f for f in all_audio_streams if not f.get("audioTrack")]
    candidates = (
        original_audio_streams
        if original_audio_streams
        else non_dubbed
        if non_dubbed
        else all_audio_streams
    )

    audio_streams = sorted(
        candidates, key=lambda x: int(x.get("bitrate") or 999999999)
    )
    if not audio_streams:
        raise TranscriptUnavailableError(
            "Video không có phụ đề và không lấy được luồng âm thanh trực tiếp để chạy Whisper AI."
        )

    chosen = audio_streams[0]
    hinted_lang = normalize_base_lang(
        original_lang_code
    ) or normalize_base_lang(chosen.get("audioTrack", {}).get("id", ""))
    declared_len = int(chosen.get("contentLength") or 0)
    max_end = (
        min(declared_len - 1, MAX_AUDIO_BYTES - 1)
        if declared_len > 0
        else MAX_AUDIO_BYTES - 1
    )

    try:
        safe_audio_url = validate_outbound_youtube_url(chosen["url"])
    except ValueError as err:
        raise TranscriptUnavailableError(
            "Đường dẫn luồng âm thanh không thuộc nguồn YouTube hợp lệ."
        ) from err

    audio_res = await client.get(
        safe_audio_url,
        headers={"User-Agent": user_agent, "Range": f"bytes=0-{max_end}"},
        follow_redirects=False,
    )
    if not audio_res.is_success:
        raise TranscriptUnavailableError(
            f"Không tải được âm thanh để nhận diện giọng nói (HTTP {audio_res.status_code})."
        )

    audio_bytes = audio_res.content
    sliced = (
        audio_bytes[:MAX_AUDIO_BYTES]
        if len(audio_bytes) > MAX_AUDIO_BYTES
        else audio_bytes
    )

    is_webm = "webm" in chosen.get("mimeType", "")
    clean_mime = "audio/webm" if is_webm else "audio/mp4"
    file_name = "audio.webm" if is_webm else "audio.m4a"

    files = {"file": (file_name, sliced, clean_mime)}
    data = {
        "model": "whisper-large-v3-turbo",
        "response_format": "verbose_json",
    }
    if hinted_lang and len(hinted_lang) == 2:
        data["language"] = hinted_lang

    groq_res = await client.post(
        GROQ_TRANSCRIPTION_URL,
        headers={"Authorization": f"Bearer {groq_api_key}"},
        files=files,
        data=data,
        timeout=60.0,
        follow_redirects=False,
    )

    if not groq_res.is_success:
        err_msg = f"HTTP {groq_res.status_code}"
        try:
            err_msg = groq_res.json().get("error", {}).get("message", err_msg)
        except Exception:
            pass
        raise TranscriptUnavailableError(f"Lỗi Groq Whisper API: {err_msg}")

    groq_data = groq_res.json()
    raw_segments = groq_data.get("segments", [])
    segments = []
    for seg in raw_segments:
        start_sec = float(seg.get("start", 0))
        text = decode_transcript_entities(seg.get("text", ""))
        if text:
            segments.append(
                {
                    "start": start_sec,
                    "timestamp": format_timestamp(start_sec),
                    "text": text,
                }
            )

    plain_text = (
        " ".join(s["text"] for s in segments)
        if segments
        else decode_transcript_entities(groq_data.get("text", ""))
    )
    if not plain_text:
        raise TranscriptUnavailableError(
            "Whisper AI không nhận diện được lời thoại nào trong video này."
        )

    if not segments:
        segments.append({"start": 0, "timestamp": "00:00", "text": plain_text})

    lang_code = groq_data.get("language") or "auto"
    return {
        "videoId": video_id,
        "language": f"{lang_code} (Whisper AI)",
        "languageCode": lang_code,
        "isGenerated": True,
        "source": "groq-whisper",
        "plainText": plain_text,
        "segments": segments,
    }


def save_to_transcript_cache(video_id: str, result: dict):
    if len(TRANSCRIPT_CACHE) >= MAX_CACHE_SIZE:
        TRANSCRIPT_CACHE.popitem(last=False)
    TRANSCRIPT_CACHE[video_id] = result


async def fetch_video_transcript(
    video_id: str,
    preferred_lang: str = "",
    groq_api_key: str = "",
    client: httpx.AsyncClient | None = None,
) -> dict:
    clean_id = str(video_id or "").strip()
    if not clean_id:
        raise TranscriptUnavailableError("Thiếu mã video (videoId).")

    pref_norm = normalize_base_lang(preferred_lang)
    if clean_id in TRANSCRIPT_CACHE:
        cached = TRANSCRIPT_CACHE[clean_id]
        cached_lang = normalize_base_lang(cached.get("languageCode", ""))
        if not pref_norm or not cached_lang or cached_lang == pref_norm:
            return cached

    should_close = False
    if client is None:
        client = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        should_close = True

    try:
        media_info = await fetch_player_media_info(clean_id, client)
        tracks = media_info["tracks"]
        adaptive_formats = media_info["adaptiveFormats"]
        user_agent = media_info["userAgent"]
        original_lang = media_info["originalLangCode"]
        resolved_lang = pref_norm or original_lang

        if isinstance(tracks, list) and tracks:
            chosen_track = select_original_caption_track(tracks, resolved_lang)
            if chosen_track and chosen_track.get("baseUrl"):
                try:
                    safe_caption_url = validate_outbound_youtube_url(
                        chosen_track["baseUrl"]
                    )
                except ValueError:
                    safe_caption_url = ""
                if safe_caption_url:
                    sub_res = await client.get(
                        safe_caption_url,
                        headers={"User-Agent": user_agent},
                        follow_redirects=False,
                    )
                    if sub_res.is_success:
                        raw_body = sub_res.text
                        segments = parse_timed_text_payload(raw_body)
                        if segments:
                            language = (
                                chosen_track.get("name", {}).get("simpleText")
                                or (chosen_track.get("name", {}).get("runs") or [{}])[
                                    0
                                ].get("text")
                                or chosen_track.get("languageCode")
                                or "Original"
                            )
                            result = {
                                "videoId": clean_id,
                                "language": language,
                                "languageCode": chosen_track.get("languageCode")
                                or "und",
                                "isGenerated": chosen_track.get("kind") == "asr"
                                or str(chosen_track.get("vssId", "")).startswith(
                                    "a."
                                ),
                                "source": "youtube-captions",
                                "plainText": " ".join(s["text"] for s in segments),
                                "segments": segments,
                            }
                            save_to_transcript_cache(clean_id, result)
                            return result

        # Fallback to Groq Whisper
        if groq_api_key:
            whisper_res = await transcribe_with_groq_whisper(
                clean_id,
                adaptive_formats,
                groq_api_key,
                client,
                user_agent,
                resolved_lang,
            )
            save_to_transcript_cache(clean_id, whisper_res)
            return whisper_res

        raise TranscriptUnavailableError(
            "Video này không bật phụ đề trên YouTube. (Điền thêm GROQ_API_KEY vào file .env để tự động bóc lời thoại bằng Whisper AI)."
        )
    finally:
        if should_close:
            await client.aclose()
