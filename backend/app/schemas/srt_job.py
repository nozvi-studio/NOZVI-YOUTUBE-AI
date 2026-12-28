from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SrtJobMarketResponse(BaseModel):
    market_id: UUID = Field(serialization_alias="marketId")
    market_code: str = Field(serialization_alias="marketCode")
    status: str
    progress_pct: int = Field(serialization_alias="progressPct")
    error_message: str | None = Field(default=None, serialization_alias="errorMessage")
    has_output: bool = Field(serialization_alias="hasOutput")
    cost_usd: float = Field(serialization_alias="costUsd")


class SrtJobResponse(BaseModel):
    id: UUID
    file_name: str = Field(serialization_alias="fileName")
    cue_count: int = Field(serialization_alias="cueCount")
    created_at: datetime = Field(serialization_alias="createdAt")
    markets: list[SrtJobMarketResponse]


class RejectedSrtFile(BaseModel):
    file_name: str = Field(serialization_alias="fileName")
    reason: str


class SrtJobCreateResponse(BaseModel):
    jobs: list[SrtJobResponse]
    rejected: list[RejectedSrtFile]


class SrtJobTranslateRequest(BaseModel):
    market_ids: list[UUID] = Field(alias="marketIds", min_length=1)
