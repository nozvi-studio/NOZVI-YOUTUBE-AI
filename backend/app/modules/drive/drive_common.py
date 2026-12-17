"""Shared Google Drive API constants, domain errors, quota detection and outbound URL validation."""

import httpx

from backend.app.shared import url_validator


GOOGLE_DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
GOOGLE_DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
GOOGLE_DRIVE_FULL_SCOPE = "https://www.googleapis.com/auth/drive"
GOOGLE_DRIVE_OAUTH_SCOPES = f"{GOOGLE_DRIVE_FILE_SCOPE} {GOOGLE_DRIVE_READONLY_SCOPE}"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_OAUTH_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
GOOGLE_DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"


ALLOWED_DRIVE_DOWNLOAD_DOMAINS: tuple[str, ...] = (
    "googleapis.com",
    "googleusercontent.com",
)


class DriveTokenRevokedError(Exception):
    """Raised when Google OAuth returns invalid_grant indicating revoked refresh token."""


class DriveAccessTokenExpiredError(Exception):
    """Raised when Google Drive REST API rejects a short-lived access token with HTTP 401."""


class DriveQuotaExceededError(Exception):
    """Raised when Google Drive rejects download or upload due to quota limits."""


def _is_quota_error(resp: httpx.Response) -> bool:
    if resp.status_code not in (403, 429, 507):
        return False
    text_lower = resp.text.lower()
    return any(
        marker in text_lower
        for marker in (
            "storagequotaexceeded",
            "quotaexceeded",
            "downloadquotaexceeded",
            "userratelimitexceeded",
            "quota",
        )
    )


def validate_drive_outbound_url(url: str) -> str:
    """Validate Google Drive download/redirect URL strictly against HTTPS Google hosts."""
    return url_validator.validate_outbound_https_url(
        url,
        allowed_hosts=ALLOWED_DRIVE_DOWNLOAD_DOMAINS,
        enforce_default_port=True,
        invalid_url_message="Địa chỉ tải xuống Google Drive không hợp lệ.",
        non_https_message="Chỉ chấp nhận kết nối HTTPS tới Google Drive.",
        embedded_creds_message="Địa chỉ tải xuống không được chứa thông tin đăng nhập nhúng.",
        missing_host_message="Thiếu tên miền trong địa chỉ tải xuống Google Drive.",
        ip_literal_message="Không cho phép truy cập trực tiếp địa chỉ IP.",
        invalid_port_message="Cổng kết nối không hợp lệ.",
        disallowed_host_message="Tên miền không nằm trong danh sách Google Drive được phép.",
    )
