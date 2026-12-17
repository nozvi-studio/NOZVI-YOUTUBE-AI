"""Google Drive link parsing, file metadata and folder/file video scanning."""

from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import httpx

from backend.app.core import config as config_module
from backend.app.modules.drive.drive_common import (
    GOOGLE_DRIVE_API_BASE,
    DriveAccessTokenExpiredError,
    DriveQuotaExceededError,
    _is_quota_error,
    validate_drive_outbound_url,
)


_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
_ALLOWED_DRIVE_LINK_HOSTS = frozenset({"drive.google.com", "docs.google.com"})
_SUPPORTED_VIDEO_MIMES = frozenset(
    {
        "video/mp4",
        "video/x-matroska",
        "video/webm",
        "video/quicktime",
        "video/x-msvideo",
        "video/mpeg",
        "video/ogg",
    }
)
_SUPPORTED_VIDEO_EXTS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"})
_MAX_SCAN_VIDEOS = 200


async def fetch_drive_file_metadata(access_token: str, file_id: str) -> dict[str, Any]:
    """Fetch Google Drive file metadata (id, name, size, mimeType) with supportsAllDrives=true."""
    safe_file_id = quote(file_id, safe="")
    url = f"{GOOGLE_DRIVE_API_BASE}/files/{safe_file_id}"
    validate_drive_outbound_url(url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            url,
            params={
                "fields": "id,name,size,mimeType",
                "supportsAllDrives": "true",
            },
            headers={"Authorization": f"Bearer {access_token}"},
        )

    if resp.status_code == 401:
        raise DriveAccessTokenExpiredError(
            "Mã truy cập tạm thời Google Drive đã hết hạn."
        )
    if _is_quota_error(resp):
        raise DriveQuotaExceededError(
            "Google Drive đang vượt hạn mức truy cập hoặc dung lượng. Vui lòng thử lại sau."
        )
    if resp.status_code == 404:
        raise FileNotFoundError(
            "Không tìm thấy file trên Google Drive hoặc ứng dụng chưa được cấp quyền đọc file này."
        )
    if resp.status_code != 200:
        raise RuntimeError("Không thể đọc thông tin file trên Google Drive.")

    data = resp.json()
    return data if isinstance(data, dict) else {}


def parse_google_drive_url(raw_url: str) -> tuple[str, str]:
    """Parse a Google Drive folder/file URL and return (kind_hint, validated_drive_id)."""
    text = (raw_url or "").strip()
    if not text:
        raise ValueError("Vui lòng nhập đường dẫn Google Drive.")

    parsed = urlparse(text)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Đường dẫn Google Drive phải bắt đầu bằng https://")
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in _ALLOWED_DRIVE_LINK_HOSTS:
        raise ValueError("Chỉ hỗ trợ đường dẫn từ drive.google.com.")

    path = parsed.path or ""
    folder_match = re.search(r"/folders/([A-Za-z0-9_-]{10,128})", path)
    if folder_match:
        return "folder", folder_match.group(1)

    file_match = re.search(r"/file/d/([A-Za-z0-9_-]{10,128})", path)
    if file_match:
        return "file", file_match.group(1)

    qs = parse_qs(parsed.query or "")
    for key in ("id", "folderId"):
        vals = qs.get(key)
        if vals and _DRIVE_ID_RE.match(vals[0].strip()):
            hint = "folder" if key == "folderId" else "unknown"
            return hint, vals[0].strip()

    raise ValueError(
        "Không nhận diện được mã folder hoặc file trong đường dẫn Google Drive. "
        "Hãy dán link dạng drive.google.com/drive/folders/... hoặc drive.google.com/file/d/..."
    )


def _is_supported_video_item(name: str, mime_type: str) -> bool:
    mime_lower = (mime_type or "").lower()
    if mime_lower in _SUPPORTED_VIDEO_MIMES or mime_lower.startswith("video/"):
        return True
    ext = Path(name or "").suffix.lower()
    return ext in _SUPPORTED_VIDEO_EXTS


async def list_drive_folder_videos(
    access_token: str,
    folder_id: str,
    *,
    max_items: int = _MAX_SCAN_VIDEOS,
) -> tuple[list[dict[str, Any]], int, bool]:
    """List direct video files in a Google Drive folder (non-recursive) with pagination."""
    if not _DRIVE_ID_RE.match(folder_id):
        raise ValueError("Mã folder Google Drive không hợp lệ.")

    url = f"{GOOGLE_DRIVE_API_BASE}/files"
    validate_drive_outbound_url(url)

    limit_bytes = max(1, int(config_module.settings.MAX_UPLOAD_FILE_SIZE_GB)) * 1024 * 1024 * 1024
    query = f"'{folder_id}' in parents and mimeType contains 'video/' and trashed = false"

    videos: list[dict[str, Any]] = []
    skipped_count = 0
    truncated = False
    page_token: str | None = None

    async with httpx.AsyncClient(timeout=30.0) as client:
        while True:
            params: dict[str, str] = {
                "q": query,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "corpora": "allDrives",
                "pageSize": "100",
                "orderBy": "name_natural",
                "fields": "nextPageToken,files(id,name,size,mimeType)",
            }
            if page_token:
                params["pageToken"] = page_token

            resp = await client.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code == 401:
                raise DriveAccessTokenExpiredError(
                    "Mã truy cập tạm thời Google Drive đã hết hạn."
                )
            if _is_quota_error(resp):
                raise DriveQuotaExceededError(
                    "Google Drive đang vượt hạn mức truy cập. Vui lòng thử lại sau."
                )
            if resp.status_code == 404:
                raise FileNotFoundError(
                    "Không tìm thấy folder Google Drive hoặc tài khoản chưa có quyền truy cập."
                )
            if resp.status_code != 200:
                raise RuntimeError("Không thể quét danh sách video trong folder Google Drive.")

            payload = resp.json() if resp.content else {}
            items = payload.get("files") or []
            for item in items:
                file_id = str(item.get("id") or "").strip()
                file_name = str(item.get("name") or "").strip()
                mime_type = str(item.get("mimeType") or "video/mp4").strip()
                try:
                    file_size = max(0, int(item.get("size") or 0))
                except (TypeError, ValueError):
                    file_size = 0

                if (
                    not _DRIVE_ID_RE.match(file_id)
                    or not file_name
                    or not _is_supported_video_item(file_name, mime_type)
                    or file_size > limit_bytes
                ):
                    skipped_count += 1
                    continue

                videos.append(
                    {
                        "file_id": file_id,
                        "file_name": file_name,
                        "file_size": file_size,
                        "mime_type": mime_type,
                    }
                )
                if len(videos) >= max_items:
                    truncated = True
                    return videos, skipped_count, truncated

            page_token = payload.get("nextPageToken")
            if not page_token:
                break

    return videos, skipped_count, truncated


async def scan_drive_link(
    access_token: str,
    raw_url: str,
) -> dict[str, Any]:
    """Scan a Google Drive folder or single video file link and return video descriptors."""
    _kind_hint, drive_id = parse_google_drive_url(raw_url)
    meta = await fetch_drive_file_metadata(access_token, drive_id)
    mime_type = str(meta.get("mimeType") or "").strip()
    source_name = str(meta.get("name") or "").strip() or None

    if mime_type == _DRIVE_FOLDER_MIME:
        videos, skipped_count, truncated = await list_drive_folder_videos(
            access_token, drive_id
        )
        return {
            "source_kind": "folder",
            "source_id": drive_id,
            "source_name": source_name,
            "videos": videos,
            "skipped_count": skipped_count,
            "truncated": truncated,
        }

    if not _is_supported_video_item(source_name or "", mime_type):
        raise ValueError(
            "Link Google Drive này không phải folder hoặc file video được hỗ trợ."
        )

    try:
        file_size = max(0, int(meta.get("size") or 0))
    except (TypeError, ValueError):
        file_size = 0
    limit_bytes = max(1, int(config_module.settings.MAX_UPLOAD_FILE_SIZE_GB)) * 1024 * 1024 * 1024
    if file_size > limit_bytes:
        limit_gb = max(1, int(config_module.settings.MAX_UPLOAD_FILE_SIZE_GB))
        raise ValueError(f"Dung lượng video vượt quá giới hạn tối đa {limit_gb} GB.")

    return {
        "source_kind": "file",
        "source_id": drive_id,
        "source_name": source_name,
        "videos": [
            {
                "file_id": drive_id,
                "file_name": source_name or f"{drive_id}.mp4",
                "file_size": file_size,
                "mime_type": mime_type or "video/mp4",
            }
        ],
        "skipped_count": 0,
        "truncated": False,
    }
