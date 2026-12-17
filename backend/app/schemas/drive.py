from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


DriveCredentialStatus = Literal["active", "revoked", "error"]


class DriveConnectionStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    connected: bool
    google_email: str | None = Field(
        default=None,
        serialization_alias="googleEmail",
        validation_alias="google_email",
    )
    status: DriveCredentialStatus | None = None
    connected_at: datetime | None = Field(
        default=None,
        serialization_alias="connectedAt",
        validation_alias="connected_at",
    )
    has_read_scope: bool = Field(
        default=False,
        serialization_alias="hasReadScope",
        validation_alias="has_read_scope",
    )


class DriveScanLinkRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    url: str = Field(min_length=8, max_length=2048)


class DriveScannedVideoResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    file_id: str = Field(
        serialization_alias="fileId",
        validation_alias="file_id",
    )
    file_name: str = Field(
        serialization_alias="fileName",
        validation_alias="file_name",
    )
    file_size: int = Field(
        default=0,
        ge=0,
        serialization_alias="fileSize",
        validation_alias="file_size",
    )
    mime_type: str = Field(
        default="video/mp4",
        serialization_alias="mimeType",
        validation_alias="mime_type",
    )


class DriveScanLinkResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source_kind: Literal["folder", "file"] = Field(
        serialization_alias="sourceKind",
        validation_alias="source_kind",
    )
    source_id: str = Field(
        serialization_alias="sourceId",
        validation_alias="source_id",
    )
    source_name: str | None = Field(
        default=None,
        serialization_alias="sourceName",
        validation_alias="source_name",
    )
    videos: list[DriveScannedVideoResponse] = Field(default_factory=list)
    skipped_count: int = Field(
        default=0,
        ge=0,
        serialization_alias="skippedCount",
        validation_alias="skipped_count",
    )
    truncated: bool = False


class DriveOAuthStartResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    auth_url: str = Field(
        serialization_alias="authUrl",
        validation_alias="auth_url",
    )


class DrivePickerTokenResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    access_token: str = Field(
        serialization_alias="accessToken",
        validation_alias="access_token",
    )
    expires_in: int = Field(
        serialization_alias="expiresIn",
        validation_alias="expires_in",
    )
    google_email: str = Field(
        serialization_alias="googleEmail",
        validation_alias="google_email",
    )


class DriveDisconnectResponse(BaseModel):
    disconnected: bool = True
