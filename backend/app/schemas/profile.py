from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserProfileResponse(BaseModel):
    """Public API response contract for authenticated user profile."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    email: str
    full_name: str = Field(
        default="",
        serialization_alias="fullName",
        validation_alias="full_name",
    )
    role: Literal["admin", "member"]
    is_active: bool = Field(
        serialization_alias="isActive",
        validation_alias="is_active",
    )
    created_at: datetime = Field(
        serialization_alias="createdAt",
        validation_alias="created_at",
    )

    @field_validator("full_name", mode="before")
    @classmethod
    def _normalize_null_full_name(cls, value: str | None) -> str:
        return value if isinstance(value, str) else ""
