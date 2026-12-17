import logging
import re
from typing import Any
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.core.database import get_db
from backend.app.models.profile import Profile

logger = logging.getLogger(__name__)
security_scheme = HTTPBearer(auto_error=False)

ASYMMETRIC_JWT_ALGORITHMS = ("ES256", "RS256")
LEGACY_HMAC_ALGORITHM = "HS256"
JWT_AUDIENCE = "authenticated"
REQUIRED_JWT_CLAIMS = ["exp", "sub", "aud", "iss"]
DEFAULT_JWT_LEEWAY_SECONDS = 30
MIN_JWT_LEEWAY_SECONDS = 0
MAX_JWT_LEEWAY_SECONDS = 60

INVALID_SESSION_DETAIL = "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."
INACTIVE_ACCOUNT_DETAIL = "Tài khoản chưa được kích hoạt hoặc đã bị vô hiệu hóa."
ADMIN_REQUIRED_DETAIL = "Bạn không có quyền quản trị để thực hiện thao tác này."

_LOG_FIELD_UNSAFE_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f]+")
_jwks_client_cache: dict[tuple[str, type], Any] = {}


def _sanitize_log_field(
    value: Any, *, default: str = "unknown", max_len: int = 64
) -> str:
    """Sanitize untrusted header metadata before structured logging (CWE-117)."""
    if value is None:
        return default
    cleaned = _LOG_FIELD_UNSAFE_RE.sub(" ", str(value)).strip()
    if not cleaned:
        return default
    return cleaned[:max_len]


def _get_jwt_leeway_seconds() -> int:
    raw = getattr(config_module.settings, "JWT_LEEWAY_SECONDS", DEFAULT_JWT_LEEWAY_SECONDS)
    if (
        not isinstance(raw, int)
        or isinstance(raw, bool)
        or raw < MIN_JWT_LEEWAY_SECONDS
        or raw > MAX_JWT_LEEWAY_SECONDS
    ):
        raise ValueError("JWT_LEEWAY_SECONDS phải nằm trong khoảng 0 đến 60 giây.")
    return raw


def _log_jwt_verification_failure(
    *,
    error_type: str,
    alg: Any,
    kid: Any,
    leeway_seconds: int,
) -> None:
    """Log non-sensitive JWT failure diagnostics aligned with OWASP guidelines."""
    logger.warning(
        "JWT verification failed: error_type=%s alg=%s kid=%s leeway_seconds=%d",
        _sanitize_log_field(error_type, default="UnknownError"),
        _sanitize_log_field(alg, default="unknown"),
        _sanitize_log_field(kid, default="none"),
        leeway_seconds,
    )


def _get_jwks_client(jwks_url: str) -> Any:
    client_cls = jwt.PyJWKClient
    cache_key = (jwks_url, client_cls)
    client = _jwks_client_cache.get(cache_key)
    if client is None:
        client = client_cls(jwks_url, cache_keys=True, lifespan=300)
        _jwks_client_cache[cache_key] = client
    return client


def decode_supabase_jwt(token: str) -> dict[str, Any]:
    """Verify Supabase JWT via JWKS (ES256/RS256) with optional HS256 fallback."""
    if not isinstance(token, str) or not token.strip():
        raise ValueError(INVALID_SESSION_DETAIL)

    leeway_seconds = _get_jwt_leeway_seconds()
    clean_token = token.strip()
    try:
        header = jwt.get_unverified_header(clean_token)
    except jwt.PyJWTError as err:
        _log_jwt_verification_failure(
            error_type=type(err).__name__,
            alg="unknown",
            kid="none",
            leeway_seconds=leeway_seconds,
        )
        raise ValueError(INVALID_SESSION_DETAIL) from err

    alg = str(header.get("alg") or "").strip()
    kid = header.get("kid")
    supabase_url = config_module.settings.SUPABASE_URL.strip().rstrip("/")
    if not supabase_url:
        raise ValueError("Chưa cấu hình SUPABASE_URL để xác thực phiên đăng nhập.")

    expected_issuer = f"{supabase_url}/auth/v1"
    decode_options = {
        "require": REQUIRED_JWT_CLAIMS,
        "verify_exp": True,
        "verify_iat": True,
        "verify_aud": True,
        "verify_iss": True,
    }

    try:
        if alg in ASYMMETRIC_JWT_ALGORITHMS:
            jwks_url = f"{expected_issuer}/.well-known/jwks.json"
            jwks_client = _get_jwks_client(jwks_url)
            signing_key = jwks_client.get_signing_key_from_jwt(clean_token).key
            payload = jwt.decode(
                clean_token,
                signing_key,
                algorithms=[alg],
                audience=JWT_AUDIENCE,
                issuer=expected_issuer,
                leeway=leeway_seconds,
                options=decode_options,
            )
        elif alg == LEGACY_HMAC_ALGORITHM:
            jwt_secret = config_module.settings.SUPABASE_JWT_SECRET.strip()
            if not jwt_secret:
                _log_jwt_verification_failure(
                    error_type="MissingLegacyJwtSecret",
                    alg=alg,
                    kid=kid,
                    leeway_seconds=leeway_seconds,
                )
                raise ValueError(INVALID_SESSION_DETAIL)
            payload = jwt.decode(
                clean_token,
                jwt_secret,
                algorithms=[LEGACY_HMAC_ALGORITHM],
                audience=JWT_AUDIENCE,
                issuer=expected_issuer,
                leeway=leeway_seconds,
                options=decode_options,
            )
        else:
            _log_jwt_verification_failure(
                error_type="UnsupportedAlgorithm",
                alg=alg,
                kid=kid,
                leeway_seconds=leeway_seconds,
            )
            raise ValueError(INVALID_SESSION_DETAIL)
    except ValueError:
        raise
    except Exception as err:
        _log_jwt_verification_failure(
            error_type=type(err).__name__,
            alg=alg,
            kid=kid,
            leeway_seconds=leeway_seconds,
        )
        raise ValueError(INVALID_SESSION_DETAIL) from err

    if not isinstance(payload, dict):
        _log_jwt_verification_failure(
            error_type="InvalidPayloadType",
            alg=alg,
            kid=kid,
            leeway_seconds=leeway_seconds,
        )
        raise ValueError(INVALID_SESSION_DETAIL)

    return payload


async def get_current_profile(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    db: AsyncSession = Depends(get_db),
) -> Profile:
    """Fail-closed active user profile guard backed by public.profiles."""
    if credentials is None or not credentials.credentials or not credentials.credentials.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_SESSION_DETAIL,
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_supabase_jwt(credentials.credentials)
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_SESSION_DETAIL,
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    try:
        user_uuid = uuid.UUID(str(payload.get("sub") or ""))
    except (ValueError, TypeError) as err:
        _log_jwt_verification_failure(
            error_type="InvalidSubjectClaim",
            alg="verified",
            kid="none",
            leeway_seconds=_get_jwt_leeway_seconds(),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_SESSION_DETAIL,
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    result = await db.execute(select(Profile).where(Profile.id == user_uuid))
    profile = result.scalar_one_or_none()
    if profile is None or not profile.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=INACTIVE_ACCOUNT_DETAIL,
        )

    return profile


async def require_admin(
    current_profile: Profile = Depends(get_current_profile),
) -> Profile:
    """Role-based access guard allowing only active admin profiles."""
    if current_profile.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ADMIN_REQUIRED_DETAIL,
        )
    return current_profile
