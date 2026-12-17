from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.profile import Profile
from backend.app.schemas.market import (
    CreateGlossaryTermRequest,
    CreateMarketRequest,
    DailyApiUsageResponse,
    DeleteGlossaryTermResponse,
    DeleteMarketResponse,
    GlossaryTermResponse,
    MarketGlobalConfigResponse,
    MarketResponse,
    UpdateGlossaryTermRequest,
    UpdateMarketGlobalConfigRequest,
    UpdateMarketRequest,
)
from backend.app.modules.translation import glossary_service
from backend.app.modules.markets import market_service

router = APIRouter()


class ApplyVoiceCatalogPresetRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    lang: str = Field(..., min_length=2, max_length=16)
    voice_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        validation_alias=AliasChoices("voiceId", "voice_id"),
    )
    sync_cps: bool = Field(
        default=False,
        validation_alias=AliasChoices("syncCps", "sync_cps"),
    )


@router.get("/voice-catalog")
async def get_voice_catalog(
    lang: str | None = Query(default=None),
    gender: Literal["male", "female"] | None = Query(default=None),
    market_code: str | None = Query(default=None, alias="marketCode"),
    target_language: str | None = Query(default=None, alias="targetLanguage"),
    _current_profile: Profile = Depends(get_current_profile),
) -> dict[str, object]:
    """List built-in reference voice presets from voices/omnivoice/ with measured CPS."""
    return market_service.list_voice_catalog(
        lang=lang,
        gender=gender,
        market_code=market_code,
        target_language=target_language,
    )


@router.get("/voice-catalog/{lang}/{voice_id}/preview")
async def preview_voice_catalog_sample(
    lang: str,
    voice_id: str,
    _current_profile: Profile = Depends(get_current_profile),
) -> FileResponse:
    """Stream a built-in catalog reference voice WAV for preview playback."""
    sample_path = market_service.get_voice_catalog_preview_path(lang, voice_id)
    return FileResponse(sample_path, media_type="audio/wav", filename=f"{voice_id}.wav")


@router.get("/glossary", response_model=list[GlossaryTermResponse])
async def list_glossary_terms(
    market_id: UUID | None = Query(default=None, alias="marketId"),
    scope: Literal["all", "global", "market"] = Query(default="all"),
    search: str | None = Query(default=None, max_length=200),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> list[GlossaryTermResponse]:
    """List glossary terms (global, per market, or global + one market)."""
    return await glossary_service.list_terms(
        db,
        current_profile.id,
        is_admin=current_profile.role == "admin",
        market_id=market_id,
        scope=scope,
        search=search,
    )


@router.post("/glossary", response_model=GlossaryTermResponse, status_code=201)
async def create_glossary_term(
    payload: CreateGlossaryTermRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> GlossaryTermResponse:
    """Create a glossary term (omit marketId for a global term)."""
    return await glossary_service.create_term(
        db,
        current_profile.id,
        payload,
        is_admin=current_profile.role == "admin",
    )


@router.patch("/glossary/{term_id}", response_model=GlossaryTermResponse)
async def update_glossary_term(
    term_id: UUID,
    payload: UpdateGlossaryTermRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> GlossaryTermResponse:
    return await glossary_service.update_term(
        db,
        current_profile.id,
        term_id,
        payload,
        is_admin=current_profile.role == "admin",
    )


@router.delete("/glossary/{term_id}", response_model=DeleteGlossaryTermResponse)
async def delete_glossary_term(
    term_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DeleteGlossaryTermResponse:
    return await glossary_service.delete_term(
        db,
        current_profile.id,
        term_id,
        is_admin=current_profile.role == "admin",
    )


@router.get("/config", response_model=MarketGlobalConfigResponse)
async def get_market_global_config(
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketGlobalConfigResponse:
    """Get shared TTS provider, shared translation prompt template, and active Claude model."""
    return await market_service.get_global_config(db)


@router.patch("/config", response_model=MarketGlobalConfigResponse)
async def update_market_global_config(
    payload: UpdateMarketGlobalConfigRequest,
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketGlobalConfigResponse:
    """Update shared TTS provider and/or shared translation prompt template."""
    return await market_service.update_global_config(payload, db)


class OmnivoiceHealthRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    omnivoice_api_url: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("omnivoiceApiUrl", "omnivoice_api_url"),
    )
    omnivoice_api_key: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("omnivoiceApiKey", "omnivoice_api_key"),
    )


@router.post("/config/omnivoice-health")
async def test_omnivoice_health(
    payload: OmnivoiceHealthRequest | None = None,
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Check connectivity to the configured OmniVoice GPU server (or local runtime)."""
    return await market_service.check_omnivoice_connection(
        db,
        override_url=payload.omnivoice_api_url if payload else None,
        override_api_key=payload.omnivoice_api_key if payload else None,
    )


class TtsHealthRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    tts_provider: str | None = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("ttsProvider", "tts_provider"),
    )
    omnivoice_api_url: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("omnivoiceApiUrl", "omnivoice_api_url"),
    )
    omnivoice_api_key: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("omnivoiceApiKey", "omnivoice_api_key"),
    )
    gemini_api_key: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("geminiApiKey", "gemini_api_key"),
    )
    gemini_tts_model: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("geminiTtsModel", "gemini_tts_model"),
    )


@router.post("/config/tts-health")
async def test_tts_health(
    payload: TtsHealthRequest | None = None,
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Check connectivity for the active or selected TTS provider (Edge TTS, Gemini TTS, OmniVoice)."""
    return await market_service.check_tts_connection(
        db,
        provider=payload.tts_provider if payload else None,
        override_url=payload.omnivoice_api_url if payload else None,
        override_api_key=payload.omnivoice_api_key if payload else None,
        override_gemini_api_key=payload.gemini_api_key if payload else None,
        override_gemini_model=payload.gemini_tts_model if payload else None,
    )


@router.get("/usage/daily", response_model=DailyApiUsageResponse)
async def get_daily_api_usage(
    days: int = Query(default=7, ge=1, le=30),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DailyApiUsageResponse:
    """Get daily API cost and model usage summary."""
    return await market_service.get_daily_api_usage(
        current_profile.id,
        db,
        is_admin=current_profile.role == "admin",
        days=days,
    )


@router.get("", response_model=list[MarketResponse])
async def list_markets(
    search: str | None = Query(default=None),
    isActive: bool | None = Query(default=None),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> list[MarketResponse]:
    """List configured target markets for translation and TTS."""
    return await market_service.list_markets(
        current_profile.id,
        db,
        is_admin=current_profile.role == "admin",
        search=search,
        is_active=isActive,
    )


@router.post("", response_model=MarketResponse, status_code=201)
async def create_market(
    payload: CreateMarketRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Create a target market configuration."""
    return await market_service.create_market(current_profile.id, payload, db)


@router.patch("/{market_id}", response_model=MarketResponse)
async def update_market(
    market_id: UUID,
    payload: UpdateMarketRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Update an existing target market configuration."""
    return await market_service.update_market(
        current_profile.id,
        market_id,
        payload,
        db,
        is_admin=current_profile.role == "admin",
    )


@router.delete("/{market_id}", response_model=DeleteMarketResponse)
async def delete_market(
    market_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> DeleteMarketResponse:
    """Delete a target market configuration."""
    return await market_service.delete_market(
        current_profile.id,
        market_id,
        db,
        is_admin=current_profile.role == "admin",
    )


@router.post("/{market_id}/voice-sample/{gender}", response_model=MarketResponse)
async def upload_market_voice_sample(
    market_id: UUID,
    gender: Literal["male", "female"],
    file: UploadFile = File(...),
    ref_text: str | None = Form(default=None, alias="refText"),
    variant: Literal["climax"] | None = Query(default=None, description="climax = climax reference voice"),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Upload and normalize a reference voice sample (WAV/MP3/M4A) for OmniVoice cloning."""
    raw_bytes = await file.read()
    return await market_service.upload_market_voice_sample(
        current_profile.id,
        market_id,
        gender,
        raw_bytes,
        file.filename or f"{gender}.wav",
        ref_text,
        db,
        is_admin=current_profile.role == "admin",
        variant=variant,
    )


@router.post("/{market_id}/voice-sample/{gender}/preset", response_model=MarketResponse)
async def apply_market_voice_catalog_preset(
    market_id: UUID,
    gender: Literal["male", "female"],
    payload: ApplyVoiceCatalogPresetRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Apply a built-in catalog reference voice (WAV + transcript + optional CPS sync) to a market."""
    return await market_service.apply_market_voice_catalog_preset(
        current_profile.id,
        market_id,
        gender,
        lang=payload.lang,
        voice_id=payload.voice_id,
        sync_cps=payload.sync_cps,
        db=db,
        is_admin=current_profile.role == "admin",
    )


@router.get("/{market_id}/voice-sample/{gender}")
async def get_market_voice_sample(
    market_id: UUID,
    gender: Literal["male", "female"],
    variant: Literal["climax"] | None = Query(default=None, description="climax = climax reference voice"),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Stream the uploaded reference voice sample for preview playback."""
    sample_path = await market_service.get_market_voice_sample_path(
        current_profile.id,
        market_id,
        gender,
        db,
        is_admin=current_profile.role == "admin",
        variant=variant,
    )
    return FileResponse(
        sample_path,
        media_type="audio/wav",
        filename=f"{gender}_climax.wav" if variant == "climax" else f"{gender}.wav",
    )


@router.delete("/{market_id}/voice-sample/{gender}", response_model=MarketResponse)
async def delete_market_voice_sample(
    market_id: UUID,
    gender: Literal["male", "female"],
    variant: Literal["climax"] | None = Query(default=None, description="climax = climax reference voice"),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Delete the uploaded reference voice sample for a market gender role."""
    return await market_service.delete_market_voice_sample(
        current_profile.id,
        market_id,
        gender,
        db,
        is_admin=current_profile.role == "admin",
        variant=variant,
    )
