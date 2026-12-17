import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
import httpx

from backend.app.core import config as config_module
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.schemas.research import ScanRequest, ScanResponse, StatusResponse
from backend.app.modules.research import transcript as transcript_service
from backend.app.modules.research import youtube as youtube_service

logger = logging.getLogger(__name__)

router = APIRouter()
SCAN_CONCURRENCY_LIMIT = 5
YOUTUBE_VIDEO_ID_PATTERN = r"^[A-Za-z0-9_-]{11}$"
SANITIZED_INTERNAL_ERROR_DETAIL = (
    "Đã xảy ra lỗi hệ thống khi xử lý yêu cầu. Vui lòng thử lại sau."
)


@router.post("/scan", response_model=ScanResponse, summary="Scan YouTube Channels")
async def scan_channels(
    payload: ScanRequest,
    _current_profile: Profile = Depends(get_current_profile),
) -> ScanResponse:
    api_key = config_module.settings.YOUTUBE_API_KEY
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="YOUTUBE_API_KEY chưa được cấu hình trong file .env máy chủ.",
        )

    channels = [str(c).strip() for c in payload.channels if str(c).strip()]
    if not channels:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng cung cấp ít nhất một đường dẫn hoặc @handle kênh YouTube.",
        )

    scan_limit = payload.scanLimit or 50
    semaphore = asyncio.Semaphore(SCAN_CONCURRENCY_LIMIT)

    async def scan_single(url: str, client: httpx.AsyncClient) -> dict:
        async with semaphore:
            return await youtube_service.fetch_channel_top_videos(
                raw_input=url,
                api_key=api_key,
                scan_limit=scan_limit,
                max_videos=10,
                client=client,
            )

    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
            tasks = [scan_single(ch, client) for ch in channels]
            results = await asyncio.gather(*tasks)
        return ScanResponse(results=list(results))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unhandled error while scanning YouTube channels")
        raise HTTPException(
            status_code=500,
            detail=SANITIZED_INTERNAL_ERROR_DETAIL,
        )


@router.get("/transcript/{video_id}", summary="Get Video Transcript")
async def get_transcript(
    video_id: Annotated[
        str,
        Path(
            pattern=YOUTUBE_VIDEO_ID_PATTERN,
            description="YouTube video ID gồm đúng 11 ký tự hợp lệ",
        ),
    ],
    lang: str = Query("", description="Mã ngôn ngữ phụ đề ưu tiên (vd: vi, en)"),
    _current_profile: Profile = Depends(get_current_profile),
) -> dict:
    try:
        return await transcript_service.fetch_video_transcript(
            video_id=video_id,
            preferred_lang=lang,
            groq_api_key=config_module.settings.GROQ_API_KEY,
        )
    except transcript_service.TranscriptUnavailableError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unhandled error while extracting transcript for %s", video_id)
        raise HTTPException(
            status_code=500,
            detail=SANITIZED_INTERNAL_ERROR_DETAIL,
        )


@router.get("/status", response_model=StatusResponse, summary="Check API Key Status")
def check_status(
    _current_profile: Profile = Depends(get_current_profile),
) -> StatusResponse:
    has_youtube_key = bool(config_module.settings.YOUTUBE_API_KEY)
    has_groq_key = bool(config_module.settings.GROQ_API_KEY)
    return StatusResponse(
        hasEnvApiKey=has_youtube_key,
        hasGroqApiKey=has_groq_key,
        hasApiKey=has_youtube_key,
        hasGroqKey=has_groq_key,
        defaultScanLimit=50,
        defaultTopLimit=10,
    )
