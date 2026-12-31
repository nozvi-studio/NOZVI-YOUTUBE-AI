from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile, require_admin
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
    SaveTtsProviderRequest,
    TtsProviderChoiceResponse,
    UpdateGlossaryTermRequest,
    UpdateMarketGlobalConfigRequest,
    UpdateMarketRequest,
)
from backend.app.modules.translation import glossary_service
from backend.app.modules.markets import market_service
from backend.app.modules.tts import tts_vina
from backend.app.shared import market_access

router = APIRouter()

SWITCH_ADMIN_ONLY_DETAIL = "Chỉ quản trị viên được bật hoặc tắt thị trường."
SHARED_FIELDS_ADMIN_ONLY_DETAIL = (
    "Chỉ quản trị viên được đổi mã, tên, ngôn ngữ đích và ghi chú dịch của thị trường."
)


async def _editable_market(
    market_id: UUID,
    current_profile: Profile = Depends(get_current_profile),
) -> None:
    market_access.ensure_can_use(current_profile, [market_id])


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


@router.get("/tts-provider", response_model=TtsProviderChoiceResponse)
async def get_tts_provider(
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> TtsProviderChoiceResponse:
    """The voice provider this machine uses and the ones this account may choose."""
    return await market_service.get_tts_provider_choice(db, is_admin=current_profile.role == "admin")


@router.put("/tts-provider", response_model=TtsProviderChoiceResponse)
async def save_tts_provider(
    payload: SaveTtsProviderRequest,
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> TtsProviderChoiceResponse:
    """Choose the voice provider of this machine. Other machines are not affected."""
    return await market_service.save_tts_provider_choice(
        db, payload.provider, is_admin=current_profile.role == "admin"
    )


@router.get("/vina-voices")
async def list_vina_voices(
    _current_profile: Profile = Depends(get_current_profile),
) -> list[dict[str, str]]:
    """The built-in voices of vina-tts, the same ones for every language."""
    return [{"voiceId": v.voice_id, "label": v.label, "gender": v.gender} for v in tts_vina.VOICES]


@router.get("/vina-voices/{voice_id}/preview")
async def preview_vina_voice(
    voice_id: str,
    lang: str = Query(min_length=2, max_length=8),
    _current_profile: Profile = Depends(get_current_profile),
) -> FileResponse:
    """A short sentence in this voice and language."""
    return FileResponse(await market_service.get_vina_voice_preview(voice_id, lang), media_type="audio/wav")


@router.get("/glossary", response_model=list[GlossaryTermResponse])
async def list_glossary_terms(
    market_id: UUID | None = Query(default=None, alias="marketId"),
    scope: Literal["all", "global", "market"] = Query(default="all"),
    search: str | None = Query(default=None, max_length=200),
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> list[GlossaryTermResponse]:
    """List glossary terms (global, per market, or global + one market)."""
    return await glossary_service.list_terms(
        db,
        market_id=market_id,
        scope=scope,
        search=search,
    )


@router.post("/glossary", response_model=GlossaryTermResponse, status_code=201)
async def create_glossary_term(
    payload: CreateGlossaryTermRequest,
    admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> GlossaryTermResponse:
    """Create a glossary term (omit marketId for a global term)."""
    return await glossary_service.create_term(
        db,
        admin.id,
        payload,
    )


@router.patch("/glossary/{term_id}", response_model=GlossaryTermResponse)
async def update_glossary_term(
    term_id: UUID,
    payload: UpdateGlossaryTermRequest,
    _admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> GlossaryTermResponse:
    return await glossary_service.update_term(
        db,
        term_id,
        payload,
    )


@router.delete("/glossary/{term_id}", response_model=DeleteGlossaryTermResponse)
async def delete_glossary_term(
    term_id: UUID,
    _admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> DeleteGlossaryTermResponse:
    return await glossary_service.delete_term(
        db,
        term_id,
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
    _admin: Profile = Depends(require_admin),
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
    """List every market; `canUse` tells which ones this account may work with."""
    markets = await market_service.list_markets(
        db,
        search=search,
        is_active=isActive,
    )
    for market in markets:
        market.can_use = market_access.can_use(current_profile, market.id)
    return markets


@router.post("", response_model=MarketResponse, status_code=201)
async def create_market(
    payload: CreateMarketRequest,
    admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Create a target market (admins only: members work with the markets they were granted)."""
    return await market_service.create_market(admin.id, payload, db)


@router.patch("/{market_id}", response_model=MarketResponse)
async def update_market(
    market_id: UUID,
    payload: UpdateMarketRequest,
    _access: None = Depends(_editable_market),
    current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Update an existing target market configuration."""
    # These change the market for the whole team, so a grant is not enough.
    if current_profile.role != "admin":
        if payload.is_active is not None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, SWITCH_ADMIN_ONLY_DETAIL)
        shared = (payload.code, payload.name, payload.target_language, payload.lang_notes)
        if any(value is not None for value in shared):
            raise HTTPException(status.HTTP_403_FORBIDDEN, SHARED_FIELDS_ADMIN_ONLY_DETAIL)
    return await market_service.update_market(
        market_id,
        payload,
        db,
        actor_id=current_profile.id,
    )


@router.delete("/{market_id}", response_model=DeleteMarketResponse)
async def delete_market(
    market_id: UUID,
    admin: Profile = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> DeleteMarketResponse:
    """Delete a shared market (admins only: videos on every machine use it)."""
    return await market_service.delete_market(
        market_id,
        db,
        actor_id=admin.id,
    )


@router.post("/{market_id}/voice-sample/{gender}", response_model=MarketResponse)
async def upload_market_voice_sample(
    market_id: UUID,
    gender: Literal["male", "female"],
    file: UploadFile = File(...),
    ref_text: str | None = Form(default=None, alias="refText"),
    variant: Literal["climax"] | None = Query(default=None, description="climax = climax reference voice"),
    _access: None = Depends(_editable_market),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Upload and normalize a reference voice sample (WAV/MP3/M4A) for OmniVoice cloning."""
    raw_bytes = await file.read()
    return await market_service.upload_market_voice_sample(
        market_id,
        gender,
        raw_bytes,
        file.filename or f"{gender}.wav",
        ref_text,
        db,
        variant=variant,
    )


@router.post("/{market_id}/voice-sample/{gender}/preset", response_model=MarketResponse)
async def apply_market_voice_catalog_preset(
    market_id: UUID,
    gender: Literal["male", "female"],
    payload: ApplyVoiceCatalogPresetRequest,
    _access: None = Depends(_editable_market),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Apply a built-in catalog reference voice (WAV + transcript + optional CPS sync) to a market."""
    return await market_service.apply_market_voice_catalog_preset(
        market_id,
        gender,
        lang=payload.lang,
        voice_id=payload.voice_id,
        sync_cps=payload.sync_cps,
        db=db,
    )


@router.get("/{market_id}/voice-sample/{gender}")
async def get_market_voice_sample(
    market_id: UUID,
    gender: Literal["male", "female"],
    variant: Literal["climax"] | None = Query(default=None, description="climax = climax reference voice"),
    _current_profile: Profile = Depends(get_current_profile),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Stream the uploaded reference voice sample for preview playback."""
    sample_path = await market_service.get_market_voice_sample_path(
        market_id,
        gender,
        db,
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
    _access: None = Depends(_editable_market),
    db: AsyncSession = Depends(get_db),
) -> MarketResponse:
    """Delete the uploaded reference voice sample for a market gender role."""
    return await market_service.delete_market_voice_sample(
        market_id,
        gender,
        db,
        variant=variant,
    )
