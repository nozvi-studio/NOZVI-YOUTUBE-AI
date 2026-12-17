"""Google OAuth for Drive: code exchange, token refresh/revoke, account email, scope checks."""

from typing import Any

import httpx

from backend.app.modules.drive.drive_common import (
    GOOGLE_DRIVE_API_BASE,
    GOOGLE_DRIVE_FULL_SCOPE,
    GOOGLE_DRIVE_READONLY_SCOPE,
    GOOGLE_OAUTH_REVOKE_URL,
    GOOGLE_OAUTH_TOKEN_URL,
    DriveAccessTokenExpiredError,
    DriveTokenRevokedError,
)


async def exchange_oauth_code(
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    """Exchange Google OAuth authorization code and PKCE verifier for token payload."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            GOOGLE_OAUTH_TOKEN_URL,
            data={
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    if resp.status_code != 200:
        raise RuntimeError(
            "Không thể hoàn tất xác thực với Google Drive. Vui lòng thử kết nối lại."
        )

    data = resp.json()
    if not isinstance(data, dict) or not data.get("access_token"):
        raise RuntimeError("Phản hồi xác thực từ Google Drive không đầy đủ.")
    return data


async def refresh_google_access_token(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    """Exchange encrypted refresh token for short-lived Google Drive access token."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            GOOGLE_OAUTH_TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    if resp.status_code in (400, 401):
        try:
            err_body = resp.json()
        except ValueError:
            err_body = {}
        if isinstance(err_body, dict) and err_body.get("error") == "invalid_grant":
            raise DriveTokenRevokedError(
                "Phiên kết nối Google Drive đã bị thu hồi hoặc hết hạn. Vui lòng kết nối lại Google Drive."
            )
        raise RuntimeError("Không thể làm mới quyền truy cập Google Drive.")

    if resp.status_code != 200:
        raise RuntimeError("Google Drive tạm thời không phản hồi khi làm mới quyền truy cập.")

    data = resp.json()
    if not isinstance(data, dict) or not data.get("access_token"):
        raise RuntimeError("Không nhận được mã truy cập tạm thời từ Google Drive.")
    return data


async def fetch_drive_user_email(access_token: str) -> str:
    """Fetch authenticated Google email via Drive API v3 about?fields=user(emailAddress)."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(
            f"{GOOGLE_DRIVE_API_BASE}/about",
            params={"fields": "user(emailAddress,displayName)"},
            headers={"Authorization": f"Bearer {access_token}"},
        )

    if resp.status_code == 401:
        raise DriveAccessTokenExpiredError(
            "Phiên truy cập tạm thời Google Drive đã hết hạn."
        )
    if resp.status_code != 200:
        raise RuntimeError("Không thể lấy thông tin tài khoản Google Drive.")

    data = resp.json()
    email = ((data or {}).get("user") or {}).get("emailAddress")
    if not email or not isinstance(email, str):
        raise RuntimeError("Tài khoản Google Drive không cung cấp địa chỉ email hợp lệ.")
    return email.strip()


async def revoke_google_token(token: str) -> None:
    """Best-effort revoke Google OAuth refresh or access token."""
    if not token:
        return
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            await client.post(
                GOOGLE_OAUTH_REVOKE_URL,
                data={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError:
        return


def has_drive_read_scope(scope: str | None) -> bool:
    """Return True if granted OAuth scope includes drive.readonly or full drive scope."""
    if not scope:
        return False
    tokens = {part.strip() for part in scope.split() if part.strip()}
    return (
        GOOGLE_DRIVE_READONLY_SCOPE in tokens
        or GOOGLE_DRIVE_FULL_SCOPE in tokens
    )
