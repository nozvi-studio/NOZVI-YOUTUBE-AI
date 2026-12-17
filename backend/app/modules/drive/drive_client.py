"""Google Drive client public entry point.

Re-exports the Drive names used by routers, the Drive provider and worker stages, which look
them up as `drive_client.<name>` at call time. Implementations live in:
`drive_common` (constants, errors, URL validation), `drive_oauth`, `drive_scan`,
`drive_download` and `drive_upload`.
"""

from backend.app.modules.drive.drive_common import (
    GOOGLE_DRIVE_FILE_SCOPE,
    GOOGLE_DRIVE_OAUTH_SCOPES,
    DriveAccessTokenExpiredError,
    DriveQuotaExceededError,
    DriveTokenRevokedError,
)
from backend.app.modules.drive.drive_download import download_drive_file_resumable
from backend.app.modules.drive.drive_oauth import (
    exchange_oauth_code,
    fetch_drive_user_email,
    has_drive_read_scope,
    refresh_google_access_token,
    revoke_google_token,
)
from backend.app.modules.drive.drive_scan import (
    fetch_drive_file_metadata,
    parse_google_drive_url,
    scan_drive_link,
)

__all__ = [
    "GOOGLE_DRIVE_FILE_SCOPE",
    "GOOGLE_DRIVE_OAUTH_SCOPES",
    "DriveAccessTokenExpiredError",
    "DriveQuotaExceededError",
    "DriveTokenRevokedError",
    "download_drive_file_resumable",
    "exchange_oauth_code",
    "fetch_drive_file_metadata",
    "fetch_drive_user_email",
    "has_drive_read_scope",
    "parse_google_drive_url",
    "refresh_google_access_token",
    "revoke_google_token",
    "scan_drive_link",
]
