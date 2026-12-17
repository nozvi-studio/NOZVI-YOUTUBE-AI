"""Google Drive output: per-video subfolder creation and resumable SRT upload."""

import asyncio
from pathlib import Path

import httpx

from backend.app.modules.drive.drive_common import (
    GOOGLE_DRIVE_API_BASE,
    GOOGLE_DRIVE_UPLOAD_BASE,
    DriveAccessTokenExpiredError,
    DriveQuotaExceededError,
    _is_quota_error,
    validate_drive_outbound_url,
)


async def ensure_output_subfolder(
    access_token: str,
    parent_folder_id: str,
    folder_name: str,
) -> tuple[str, str]:
    """Create per-video output subfolder on Google Drive and return (folder_id, web_view_link)."""
    url = f"{GOOGLE_DRIVE_API_BASE}/files"
    validate_drive_outbound_url(url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            url,
            params={
                "supportsAllDrives": "true",
                "fields": "id,webViewLink",
            },
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "name": folder_name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_folder_id],
            },
        )

    if resp.status_code == 401:
        raise DriveAccessTokenExpiredError(
            "Mã truy cập tạm thời Google Drive đã hết hạn khi tạo folder đích."
        )
    if _is_quota_error(resp):
        raise DriveQuotaExceededError(
            "Google Drive đã hết dung lượng hoặc vượt hạn mức ghi file."
        )
    if resp.status_code not in (200, 201):
        raise RuntimeError("Không thể tạo folder đích cho video trên Google Drive.")

    data = resp.json()
    folder_id = str(data.get("id") or "").strip()
    if not folder_id:
        raise RuntimeError("Google Drive không trả về mã folder đích sau khi tạo.")
    web_link = str(data.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}")
    return folder_id, web_link


async def upload_srt_to_drive(
    access_token: str,
    folder_id: str,
    file_name: str,
    srt_path: Path,
) -> tuple[str, str]:
    """Upload .srt output file to Google Drive folder and return (file_id, web_view_link)."""
    srt_bytes = await asyncio.to_thread(srt_path.read_bytes)
    init_url = f"{GOOGLE_DRIVE_UPLOAD_BASE}/files"
    validate_drive_outbound_url(init_url)

    async with httpx.AsyncClient(timeout=60.0) as client:
        init_resp = await client.post(
            init_url,
            params={
                "uploadType": "resumable",
                "supportsAllDrives": "true",
                "fields": "id,webViewLink",
            },
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": "application/x-subrip; charset=utf-8",
                "X-Upload-Content-Length": str(len(srt_bytes)),
            },
            json={
                "name": file_name,
                "parents": [folder_id],
                "mimeType": "application/x-subrip",
            },
        )

        if init_resp.status_code == 401:
            raise DriveAccessTokenExpiredError(
                "Mã truy cập tạm thời Google Drive đã hết hạn khi khởi tạo tải phụ đề SRT."
            )
        if _is_quota_error(init_resp):
            raise DriveQuotaExceededError(
                "Google Drive đã hết dung lượng lưu trữ khi tải file phụ đề SRT lên."
            )
        if init_resp.status_code not in (200, 201):
            raise RuntimeError("Không thể khởi tạo phiên tải file SRT lên Google Drive.")

        session_uri = init_resp.headers.get("location")
        if not session_uri:
            raise RuntimeError("Google Drive không trả về đường dẫn tải lên hợp lệ.")
        validate_drive_outbound_url(session_uri)

        upload_resp = await client.put(
            session_uri,
            content=srt_bytes,
            headers={
                "Content-Type": "application/x-subrip; charset=utf-8",
                "Content-Length": str(len(srt_bytes)),
            },
        )

    if upload_resp.status_code == 401:
        raise DriveAccessTokenExpiredError(
            "Mã truy cập tạm thời Google Drive đã hết hạn khi tải file phụ đề SRT lên."
        )
    if _is_quota_error(upload_resp):
        raise DriveQuotaExceededError(
            "Google Drive đã hết dung lượng lưu trữ khi lưu file phụ đề SRT."
        )
    if upload_resp.status_code not in (200, 201):
        raise RuntimeError("Không thể tải file phụ đề SRT lên Google Drive.")

    data = upload_resp.json()
    uploaded_file_id = str(data.get("id") or "").strip()
    if not uploaded_file_id:
        raise RuntimeError("Google Drive không xác nhận mã file SRT vừa tải lên.")
    folder_web_link = f"https://drive.google.com/drive/folders/{folder_id}"
    return uploaded_file_id, folder_web_link
