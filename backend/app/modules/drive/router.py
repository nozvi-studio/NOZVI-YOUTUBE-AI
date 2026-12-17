import base64
from datetime import datetime, timezone
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote, urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.models.transvoice import UserDriveCredential
from backend.app.schemas.drive import (
    DriveConnectionStatusResponse,
    DriveDisconnectResponse,
    DriveOAuthStartResponse,
    DrivePickerTokenResponse,
    DriveScanLinkRequest,
    DriveScanLinkResponse,
    DriveScannedVideoResponse,
)
from backend.app.modules.drive import drive_client
from backend.app.modules.drive import drive_provider
from backend.app.shared import token_crypto

router = APIRouter()

GOOGLE_OAUTH_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH_CALLBACK_PATH = "/api/v1/drive/oauth/callback"


def _build_pkce_challenge(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _resolve_safe_return_origin(request: Request) -> str:
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin and origin in config_module.settings.CORS_ORIGINS:
        return origin
    return ""


def _build_return_url(return_origin: str, query_str: str) -> str:
    base = return_origin if (return_origin and return_origin in config_module.settings.CORS_ORIGINS) else ""
    return f"{base}/?{query_str}"


@router.get("/status", response_model=DriveConnectionStatusResponse)
async def get_drive_connection_status(
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DriveConnectionStatusResponse:
    """Return Google Drive OAuth connection status for authenticated user."""
    stmt = select(UserDriveCredential).where(
        UserDriveCredential.user_id == current_profile.id
    )
    result = await db.execute(stmt)
    cred = result.scalar_one_or_none()
    if cred is None:
        return DriveConnectionStatusResponse(
            connected=False,
            google_email=None,
            status=None,
            connected_at=None,
            has_read_scope=False,
        )
    return DriveConnectionStatusResponse(
        connected=True,
        google_email=cred.google_email,
        status=cred.status,
        connected_at=cred.connected_at,
        has_read_scope=drive_client.has_drive_read_scope(cred.scope),
    )


@router.post("/oauth/start", response_model=DriveOAuthStartResponse)
async def start_drive_oauth(
    request: Request,
    response: Response,
    current_profile: Profile = Depends(get_current_profile),
) -> DriveOAuthStartResponse:
    """Initiate Google OAuth 2.0 Authorization Code flow with PKCE S256 and encrypted state cookie."""
    active_settings = config_module.settings
    if not active_settings.GOOGLE_CLIENT_ID or not active_settings.TOKEN_ENCRYPTION_KEY:
        raise HTTPException(
            status_code=500,
            detail="Hệ thống chưa cấu hình đầy đủ kết nối Google Drive.",
        )

    state = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    code_challenge = _build_pkce_challenge(code_verifier)
    return_origin = _resolve_safe_return_origin(request)

    tx_payload = {
        "user_id": str(current_profile.id),
        "state": state,
        "code_verifier": code_verifier,
        "return_origin": return_origin,
        "exp": int(time.time()) + token_crypto.OAUTH_TX_TTL_SECONDS,
    }
    try:
        sealed_cookie = token_crypto.seal_oauth_transaction(
            tx_payload,
            active_settings.TOKEN_ENCRYPTION_KEY,
        )
    except ValueError as err:
        raise HTTPException(
            status_code=500,
            detail="Không thể khởi tạo phiên xác thực Google Drive.",
        ) from err

    response.set_cookie(
        key=token_crypto.OAUTH_TX_COOKIE_NAME,
        value=sealed_cookie,
        max_age=token_crypto.OAUTH_TX_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=active_settings.GOOGLE_OAUTH_REDIRECT_URI.startswith("https://"),
        path=OAUTH_CALLBACK_PATH,
    )

    params = urlencode(
        {
            "client_id": active_settings.GOOGLE_CLIENT_ID,
            "redirect_uri": active_settings.GOOGLE_OAUTH_REDIRECT_URI,
            "response_type": "code",
            "scope": drive_client.GOOGLE_DRIVE_OAUTH_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    return DriveOAuthStartResponse(auth_url=f"{GOOGLE_OAUTH_AUTHORIZE_URL}?{params}")


@router.get("/oauth/callback")
async def handle_drive_oauth_callback(
    request: Request,
    response: Response,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Handle Google OAuth callback, verify encrypted state cookie, store encrypted refresh token."""
    _ = response
    active_settings = config_module.settings
    raw_cookie = request.cookies.get(token_crypto.OAUTH_TX_COOKIE_NAME)

    if error:
        return_origin = ""
        if raw_cookie and active_settings.TOKEN_ENCRYPTION_KEY:
            try:
                tx_data = token_crypto.unseal_oauth_transaction(
                    raw_cookie, active_settings.TOKEN_ENCRYPTION_KEY
                )
                return_origin = str(tx_data.get("return_origin") or "")
            except ValueError:
                return_origin = ""
        redirect = RedirectResponse(
            url=_build_return_url(
                return_origin,
                f"workspace=transvoice&drive_error={quote(error, safe='')}",
            ),
            status_code=302,
        )
        redirect.delete_cookie(token_crypto.OAUTH_TX_COOKIE_NAME, path=OAUTH_CALLBACK_PATH)
        return redirect

    if not raw_cookie or not code or not state:
        raise HTTPException(
            status_code=400,
            detail="Phiên xác thực Google Drive không hợp lệ hoặc thiếu thông tin trạng thái.",
        )

    try:
        tx_data = token_crypto.unseal_oauth_transaction(
            raw_cookie, active_settings.TOKEN_ENCRYPTION_KEY
        )
    except ValueError as err:
        raise HTTPException(
            status_code=400,
            detail="Phiên xác thực Google Drive không hợp lệ hoặc đã hết hạn.",
        ) from err

    expected_state = str(tx_data.get("state") or "")
    code_verifier = str(tx_data.get("code_verifier") or "")
    user_id_str = str(tx_data.get("user_id") or "")
    return_origin = str(tx_data.get("return_origin") or "")

    if not expected_state or not hmac.compare_digest(expected_state, state):
        raise HTTPException(
            status_code=400,
            detail="Mã kiểm tra trạng thái Google Drive không khớp. Vui lòng thử kết nối lại.",
        )

    try:
        user_uuid = UUID(user_id_str)
    except ValueError as err:
        raise HTTPException(
            status_code=400,
            detail="Thông tin người dùng trong phiên xác thực Google Drive không hợp lệ.",
        ) from err

    try:
        token_payload = await drive_client.exchange_oauth_code(
            code=code,
            code_verifier=code_verifier,
            redirect_uri=active_settings.GOOGLE_OAUTH_REDIRECT_URI,
            client_id=active_settings.GOOGLE_CLIENT_ID,
            client_secret=active_settings.GOOGLE_CLIENT_SECRET,
        )
        access_token = str(token_payload.get("access_token") or "")
        refresh_token = str(token_payload.get("refresh_token") or "")
        granted_scope = str(
            token_payload.get("scope") or drive_client.GOOGLE_DRIVE_FILE_SCOPE
        )
        google_email = await drive_client.fetch_drive_user_email(access_token)
    except Exception as err:
        redirect = RedirectResponse(
            url=_build_return_url(
                return_origin,
                "workspace=transvoice&drive_error=exchange_failed",
            ),
            status_code=302,
        )
        redirect.delete_cookie(token_crypto.OAUTH_TX_COOKIE_NAME, path=OAUTH_CALLBACK_PATH)
        return redirect

    stmt = select(UserDriveCredential).where(UserDriveCredential.user_id == user_uuid)
    existing = (await db.execute(stmt)).scalar_one_or_none()

    if not refresh_token:
        if existing is None:
            redirect = RedirectResponse(
                url=_build_return_url(
                    return_origin,
                    "workspace=transvoice&drive_error=missing_refresh_token",
                ),
                status_code=302,
            )
            redirect.delete_cookie(
                token_crypto.OAUTH_TX_COOKIE_NAME, path=OAUTH_CALLBACK_PATH
            )
            return redirect
        encrypted_refresh_token = existing.encrypted_refresh_token
    else:
        encrypted_refresh_token = token_crypto.encrypt_refresh_token(
            refresh_token,
            str(user_uuid),
            active_settings.TOKEN_ENCRYPTION_KEY,
        )

    now = datetime.now(timezone.utc)
    if existing is not None:
        existing.google_email = google_email
        existing.encrypted_refresh_token = encrypted_refresh_token
        existing.scope = granted_scope
        existing.status = "active"
        existing.connected_at = now
        existing.updated_at = now
    else:
        db.add(
            UserDriveCredential(
                user_id=user_uuid,
                google_email=google_email,
                encrypted_refresh_token=encrypted_refresh_token,
                scope=granted_scope,
                status="active",
                connected_at=now,
                updated_at=now,
            )
        )
    await db.commit()

    redirect = RedirectResponse(
        url=_build_return_url(
            return_origin,
            "workspace=transvoice&drive_connected=1",
        ),
        status_code=302,
    )
    redirect.delete_cookie(token_crypto.OAUTH_TX_COOKIE_NAME, path=OAUTH_CALLBACK_PATH)
    return redirect


@router.post("/picker-token", response_model=DrivePickerTokenResponse)
async def issue_drive_picker_token(
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DrivePickerTokenResponse:
    """Mint short-lived Google access token for browser Google Picker (never exposes refresh_token)."""
    provider = drive_provider.PersonalOAuthDriveProvider()
    try:
        cred, access_token, expires_in = await provider.get_credential_and_token(
            current_profile.id, db
        )
    except LookupError as err:
        raise HTTPException(
            status_code=404,
            detail="Tài khoản chưa kết nối Google Drive. Vui lòng kết nối trước khi chọn file.",
        ) from err
    except drive_client.DriveTokenRevokedError as err:
        raise HTTPException(
            status_code=409,
            detail="Kết nối Google Drive đã hết hạn hoặc bị thu hồi. Vui lòng kết nối lại Google Drive.",
        ) from err
    except Exception as err:
        raise HTTPException(
            status_code=502,
            detail="Không thể cấp quyền truy cập tạm thời tới Google Drive. Vui lòng thử lại sau.",
        ) from err

    return DrivePickerTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        google_email=cred.google_email,
    )


@router.post("/scan-link", response_model=DriveScanLinkResponse)
async def scan_drive_link_endpoint(
    payload: DriveScanLinkRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DriveScanLinkResponse:
    """Scan direct video files from a Google Drive folder or single video file URL."""
    try:
        drive_client.parse_google_drive_url(payload.url)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    provider = drive_provider.PersonalOAuthDriveProvider()
    try:
        cred, access_token, _expires_in = await provider.get_credential_and_token(
            current_profile.id, db
        )
    except LookupError as err:
        raise HTTPException(
            status_code=409,
            detail="Vui lòng kết nối Google Drive trước khi quét video từ link.",
        ) from err
    except drive_client.DriveTokenRevokedError as err:
        raise HTTPException(
            status_code=409,
            detail="Kết nối Google Drive đã hết hạn hoặc bị thu hồi. Vui lòng kết nối lại Google Drive.",
        ) from err
    except Exception as err:
        raise HTTPException(
            status_code=502,
            detail="Không thể kết nối tới Google Drive. Vui lòng thử lại sau.",
        ) from err

    if not drive_client.has_drive_read_scope(cred.scope):
        raise HTTPException(
            status_code=409,
            detail="Kết nối Google Drive hiện tại chưa có quyền quét folder. Vui lòng kết nối lại Google Drive một lần để cấp quyền đọc.",
        )

    try:
        scanned = await drive_client.scan_drive_link(access_token, payload.url)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except drive_client.DriveQuotaExceededError as err:
        raise HTTPException(status_code=429, detail=str(err)) from err
    except drive_client.DriveAccessTokenExpiredError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except Exception as err:
        raise HTTPException(
            status_code=502,
            detail="Không thể quét danh sách video từ đường dẫn Google Drive này.",
        ) from err

    return DriveScanLinkResponse(
        source_kind=scanned["source_kind"],
        source_id=scanned["source_id"],
        source_name=scanned["source_name"],
        videos=[
            DriveScannedVideoResponse(**item)
            for item in scanned.get("videos", [])
        ],
        skipped_count=int(scanned.get("skipped_count") or 0),
        truncated=bool(scanned.get("truncated")),
    )


@router.delete("/connection", response_model=DriveDisconnectResponse)
async def disconnect_drive(
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DriveDisconnectResponse:
    """Revoke Google OAuth token best-effort and delete local credential record."""
    stmt = select(UserDriveCredential).where(
        UserDriveCredential.user_id == current_profile.id
    )
    cred = (await db.execute(stmt)).scalar_one_or_none()
    if cred is not None:
        try:
            plain_token = token_crypto.decrypt_refresh_token(
                cred.encrypted_refresh_token,
                str(current_profile.id),
                config_module.settings.TOKEN_ENCRYPTION_KEY,
            )
            await drive_client.revoke_google_token(plain_token)
        except Exception:
            pass
        await db.delete(cred)
        await db.commit()

    return DriveDisconnectResponse(disconnected=True)
