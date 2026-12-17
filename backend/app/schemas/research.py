from pydantic import BaseModel, Field


class ScanRequest(BaseModel):
    channels: list[str] = Field(..., min_length=1, max_length=20)
    scanLimit: int | None = 50


class ScanResponse(BaseModel):
    results: list[dict]


class StatusResponse(BaseModel):
    hasEnvApiKey: bool
    hasGroqApiKey: bool
    hasApiKey: bool
    hasGroqKey: bool
    defaultScanLimit: int = 50
    defaultTopLimit: int = 10
