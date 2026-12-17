from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import config as config_module
from backend.app.models.transvoice import UserDriveCredential
from backend.app.modules.drive import drive_client
from backend.app.shared import token_crypto


class DriveAuthProvider(Protocol):
    """Abstract provider interface for Google Drive credentials (Option B default; Option A scale-out)."""

    async def get_access_token(self, user_id: UUID, db: AsyncSession) -> str:
        """Return a valid short-lived Google Drive access token for user_id."""
        ...

    async def mark_revoked(self, user_id: UUID, db: AsyncSession) -> None:
        """Mark user Google Drive credentials as revoked after invalid_grant."""
        ...


class PersonalOAuthDriveProvider:
    """Option B provider using per-user encrypted OAuth refresh tokens (drive.file scope only)."""

    async def get_credential_and_token(
        self,
        user_id: UUID,
        db: AsyncSession,
    ) -> tuple[UserDriveCredential, str, int]:
        stmt = select(UserDriveCredential).where(UserDriveCredential.user_id == user_id)
        result = await db.execute(stmt)
        credential = result.scalar_one_or_none()
        if credential is None:
            raise LookupError("Tài khoản chưa kết nối Google Drive.")

        if credential.status == "revoked":
            raise drive_client.DriveTokenRevokedError(
                "Phiên kết nối Google Drive đã bị thu hồi. Vui lòng kết nối lại Google Drive."
            )

        refresh_token = token_crypto.decrypt_refresh_token(
            credential.encrypted_refresh_token,
            str(user_id),
            config_module.settings.TOKEN_ENCRYPTION_KEY,
        )

        try:
            token_payload = await drive_client.refresh_google_access_token(
                refresh_token=refresh_token,
                client_id=config_module.settings.GOOGLE_CLIENT_ID,
                client_secret=config_module.settings.GOOGLE_CLIENT_SECRET,
            )
        except drive_client.DriveTokenRevokedError:
            await self.mark_revoked(user_id, db)
            raise

        access_token = str(token_payload.get("access_token") or "")
        expires_in = int(token_payload.get("expires_in") or 3600)
        if not access_token:
            raise RuntimeError("Không nhận được mã truy cập tạm thời từ Google Drive.")
        return credential, access_token, expires_in

    async def get_access_token(self, user_id: UUID, db: AsyncSession) -> str:
        _cred, access_token, _expires_in = await self.get_credential_and_token(user_id, db)
        return access_token

    async def mark_revoked(self, user_id: UUID, db: AsyncSession) -> None:
        stmt = select(UserDriveCredential).where(UserDriveCredential.user_id == user_id)
        result = await db.execute(stmt)
        credential = result.scalar_one_or_none()
        if credential is None:
            return
        credential.status = "revoked"
        credential.updated_at = datetime.now(timezone.utc)
        await db.commit()
