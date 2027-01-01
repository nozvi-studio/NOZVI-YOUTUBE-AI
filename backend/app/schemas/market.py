from datetime import datetime
from uuid import UUID

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

TranslationProviderKey = Literal["anthropic", "openai", "gemini"]


def _normalize_market_code(value: str) -> str:
    clean = (value or "").strip().upper()
    if not clean:
        raise ValueError("Mã thị trường không được để trống.")
    if len(clean) > 32:
        raise ValueError("Mã thị trường tối đa 32 ký tự.")
    return clean


class TtsProviderOption(BaseModel):
    id: str
    # False when the program behind it is not running on this machine.
    ready: bool


class TtsProviderChoiceResponse(BaseModel):
    """The voice provider of this machine and what may be chosen instead."""

    model_config = ConfigDict(populate_by_name=True)

    provider: str
    is_saved: bool = Field(serialization_alias="isSaved")
    options: list[TtsProviderOption]
    # Market id -> language code vina-tts reads it in. OmniVoice takes over for the others.
    vina_languages: dict[UUID, str] = Field(serialization_alias="vinaLanguages")


class SaveTtsProviderRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=64)


class MarketGlobalConfigResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    tts_provider: str = Field(
        serialization_alias="ttsProvider",
        validation_alias=AliasChoices("ttsProvider", "tts_provider"),
    )
    omnivoice_api_url: str = Field(
        default="",
        serialization_alias="omnivoiceApiUrl",
        validation_alias=AliasChoices("omnivoiceApiUrl", "omnivoice_api_url"),
    )
    has_omnivoice_api_key: bool = Field(
        default=False,
        serialization_alias="hasOmnivoiceApiKey",
        validation_alias=AliasChoices("hasOmnivoiceApiKey", "has_omnivoice_api_key"),
    )
    has_gemini_api_key: bool = Field(
        default=False,
        serialization_alias="hasGeminiApiKey",
        validation_alias=AliasChoices("hasGeminiApiKey", "has_gemini_api_key"),
    )
    gemini_tts_model: str = Field(
        default="gemini-2.5-flash-preview-tts",
        serialization_alias="geminiTtsModel",
        validation_alias=AliasChoices("geminiTtsModel", "gemini_tts_model"),
    )
    tts_concurrency: int = Field(
        default=3,
        serialization_alias="ttsConcurrency",
        validation_alias=AliasChoices("ttsConcurrency", "tts_concurrency"),
    )
    translation_prompt_template: str = Field(
        serialization_alias="translationPromptTemplate",
        validation_alias=AliasChoices(
            "translationPromptTemplate", "translation_prompt_template"
        ),
    )
    default_translation_prompt_template: str = Field(
        serialization_alias="defaultTranslationPromptTemplate",
        validation_alias=AliasChoices(
            "defaultTranslationPromptTemplate", "default_translation_prompt_template"
        ),
    )
    translation_provider: str = Field(
        default="Anthropic Claude",
        serialization_alias="translationProvider",
        validation_alias=AliasChoices("translationProvider", "translation_provider"),
    )
    translation_model: str = Field(
        serialization_alias="translationModel",
        validation_alias=AliasChoices("translationModel", "translation_model"),
    )
    translation_provider_chain: list[str] = Field(
        default_factory=list,
        serialization_alias="translationProviderChain",
        validation_alias=AliasChoices("translationProviderChain", "translation_provider_chain"),
    )
    translation_providers: list["TranslationProviderInfo"] = Field(
        default_factory=list,
        serialization_alias="translationProviders",
        validation_alias=AliasChoices("translationProviders", "translation_providers"),
    )
    has_openai_api_key: bool = Field(
        default=False,
        serialization_alias="hasOpenaiApiKey",
        validation_alias=AliasChoices("hasOpenaiApiKey", "has_openai_api_key"),
    )
    updated_at: datetime = Field(
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )


class UpdateMarketGlobalConfigRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    tts_provider: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        validation_alias=AliasChoices("ttsProvider", "tts_provider"),
        serialization_alias="ttsProvider",
    )
    omnivoice_api_url: str | None = Field(
        default=None,
        max_length=512,
        validation_alias=AliasChoices("omnivoiceApiUrl", "omnivoice_api_url"),
        serialization_alias="omnivoiceApiUrl",
    )
    gemini_tts_model: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("geminiTtsModel", "gemini_tts_model"),
        serialization_alias="geminiTtsModel",
    )
    translation_prompt_template: str | None = Field(
        default=None,
        max_length=12000,
        validation_alias=AliasChoices(
            "translationPromptTemplate", "translation_prompt_template"
        ),
        serialization_alias="translationPromptTemplate",
    )
    translation_provider_chain: list[TranslationProviderKey] | None = Field(
        default=None,
        max_length=3,
        validation_alias=AliasChoices("translationProviderChain", "translation_provider_chain"),
        serialization_alias="translationProviderChain",
    )

    @field_validator("translation_provider_chain")
    @classmethod
    def _unique_chain(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(set(value)) != len(value):
            raise ValueError("Mỗi nhà cung cấp dịch chỉ được xuất hiện một lần trong chuỗi dự phòng.")
        return value


class CreateMarketRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    target_language: str = Field(
        min_length=2,
        max_length=64,
        validation_alias=AliasChoices("targetLanguage", "target_language"),
        serialization_alias="targetLanguage",
    )
    chars_per_second: float = Field(
        default=15.0,
        gt=0.0,
        le=50.0,
        validation_alias=AliasChoices("charsPerSecond", "chars_per_second"),
        serialization_alias="charsPerSecond",
    )
    lang_notes: str = Field(
        default="",
        max_length=4000,
        validation_alias=AliasChoices("langNotes", "lang_notes"),
        serialization_alias="langNotes",
    )
    tts_voice_male: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("ttsVoiceMale", "tts_voice_male"),
        serialization_alias="ttsVoiceMale",
    )
    tts_voice_female: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("ttsVoiceFemale", "tts_voice_female"),
        serialization_alias="ttsVoiceFemale",
    )
    tts_speaking_rate: float = Field(
        default=1.0,
        ge=0.5,
        le=2.0,
        validation_alias=AliasChoices("ttsSpeakingRate", "tts_speaking_rate"),
        serialization_alias="ttsSpeakingRate",
    )
    is_active: bool = Field(
        default=True,
        validation_alias=AliasChoices("isActive", "is_active"),
        serialization_alias="isActive",
    )

    @field_validator("code")
    @classmethod
    def check_code(cls, value: str) -> str:
        return _normalize_market_code(value)


class UpdateMarketRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    target_language: str | None = Field(
        default=None,
        min_length=2,
        max_length=64,
        validation_alias=AliasChoices("targetLanguage", "target_language"),
        serialization_alias="targetLanguage",
    )
    chars_per_second: float | None = Field(
        default=None,
        gt=0.0,
        le=50.0,
        validation_alias=AliasChoices("charsPerSecond", "chars_per_second"),
        serialization_alias="charsPerSecond",
    )
    lang_notes: str | None = Field(
        default=None,
        max_length=4000,
        validation_alias=AliasChoices("langNotes", "lang_notes"),
        serialization_alias="langNotes",
    )
    tts_voice_male: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("ttsVoiceMale", "tts_voice_male"),
        serialization_alias="ttsVoiceMale",
    )
    tts_voice_female: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("ttsVoiceFemale", "tts_voice_female"),
        serialization_alias="ttsVoiceFemale",
    )
    vina_voice_male: str | None = Field(
        default=None,
        max_length=8,
        validation_alias=AliasChoices("vinaVoiceMale", "vina_voice_male"),
        serialization_alias="vinaVoiceMale",
    )
    vina_voice_female: str | None = Field(
        default=None,
        max_length=8,
        validation_alias=AliasChoices("vinaVoiceFemale", "vina_voice_female"),
        serialization_alias="vinaVoiceFemale",
    )
    tts_ref_text_male: str | None = Field(
        default=None,
        max_length=2000,
        validation_alias=AliasChoices("ttsRefTextMale", "tts_ref_text_male"),
        serialization_alias="ttsRefTextMale",
    )
    tts_ref_text_female: str | None = Field(
        default=None,
        max_length=2000,
        validation_alias=AliasChoices("ttsRefTextFemale", "tts_ref_text_female"),
        serialization_alias="ttsRefTextFemale",
    )
    tts_speaking_rate: float | None = Field(
        default=None,
        ge=0.5,
        le=2.0,
        validation_alias=AliasChoices("ttsSpeakingRate", "tts_speaking_rate"),
        serialization_alias="ttsSpeakingRate",
    )
    tts_climax_config: dict | None = Field(
        default=None,
        validation_alias=AliasChoices("ttsClimaxConfig", "tts_climax_config"),
        serialization_alias="ttsClimaxConfig",
    )
    is_active: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("isActive", "is_active"),
        serialization_alias="isActive",
    )

    @field_validator("code")
    @classmethod
    def check_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_market_code(value)


class MarketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    user_id: UUID = Field(
        serialization_alias="userId",
        validation_alias=AliasChoices("userId", "user_id"),
    )
    # Whether the signed-in account may start or change work for this market.
    can_use: bool = Field(
        default=True,
        serialization_alias="canUse",
        validation_alias=AliasChoices("canUse", "can_use"),
    )
    code: str
    name: str
    target_language: str = Field(
        serialization_alias="targetLanguage",
        validation_alias=AliasChoices("targetLanguage", "target_language"),
    )
    chars_per_second: float = Field(
        serialization_alias="charsPerSecond",
        validation_alias=AliasChoices("charsPerSecond", "chars_per_second"),
    )
    lang_notes: str = Field(
        serialization_alias="langNotes",
        validation_alias=AliasChoices("langNotes", "lang_notes"),
    )
    tts_voice_male: str = Field(
        serialization_alias="ttsVoiceMale",
        validation_alias=AliasChoices("ttsVoiceMale", "tts_voice_male"),
    )
    tts_voice_female: str = Field(
        serialization_alias="ttsVoiceFemale",
        validation_alias=AliasChoices("ttsVoiceFemale", "tts_voice_female"),
    )
    vina_voice_male: str = Field(
        default="",
        validation_alias=AliasChoices("vinaVoiceMale", "vina_voice_male"),
        serialization_alias="vinaVoiceMale",
    )
    vina_voice_female: str = Field(
        default="",
        validation_alias=AliasChoices("vinaVoiceFemale", "vina_voice_female"),
        serialization_alias="vinaVoiceFemale",
    )
    tts_ref_audio_male: str = Field(
        default="",
        serialization_alias="ttsRefAudioMale",
        validation_alias=AliasChoices("ttsRefAudioMale", "tts_ref_audio_male"),
    )
    tts_ref_text_male: str = Field(
        default="",
        serialization_alias="ttsRefTextMale",
        validation_alias=AliasChoices("ttsRefTextMale", "tts_ref_text_male"),
    )
    tts_ref_audio_female: str = Field(
        default="",
        serialization_alias="ttsRefAudioFemale",
        validation_alias=AliasChoices("ttsRefAudioFemale", "tts_ref_audio_female"),
    )
    tts_ref_text_female: str = Field(
        default="",
        serialization_alias="ttsRefTextFemale",
        validation_alias=AliasChoices("ttsRefTextFemale", "tts_ref_text_female"),
    )
    tts_speaking_rate: float = Field(
        serialization_alias="ttsSpeakingRate",
        validation_alias=AliasChoices("ttsSpeakingRate", "tts_speaking_rate"),
    )
    tts_climax_config: dict | None = Field(
        default=None,
        serialization_alias="ttsClimaxConfig",
        validation_alias=AliasChoices("ttsClimaxConfig", "tts_climax_config"),
    )

    @field_validator("tts_climax_config", mode="after")
    @classmethod
    def _normalize_climax(cls, value: dict | None) -> dict:
        from backend.app.modules.speakers.climax_voice import normalize_climax_config

        return normalize_climax_config(value)
    is_active: bool = Field(
        serialization_alias="isActive",
        validation_alias=AliasChoices("isActive", "is_active"),
    )
    created_at: datetime = Field(
        serialization_alias="createdAt",
        validation_alias=AliasChoices("createdAt", "created_at"),
    )
    updated_at: datetime = Field(
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )


class DeleteMarketResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    deleted: bool = True
    market_id: UUID = Field(
        serialization_alias="marketId",
        validation_alias=AliasChoices("marketId", "market_id"),
    )


class DailyModelUsageItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    model_name: str = Field(
        serialization_alias="modelName",
        validation_alias=AliasChoices("modelName", "model_name"),
    )
    provider: str
    service_type: str = Field(
        serialization_alias="serviceType",
        validation_alias=AliasChoices("serviceType", "service_type"),
    )
    request_count: int = Field(
        serialization_alias="requestCount",
        validation_alias=AliasChoices("requestCount", "request_count"),
    )
    input_tokens: int = Field(
        serialization_alias="inputTokens",
        validation_alias=AliasChoices("inputTokens", "input_tokens"),
    )
    cache_write_tokens: int = Field(
        default=0,
        serialization_alias="cacheWriteTokens",
        validation_alias=AliasChoices("cacheWriteTokens", "cache_write_tokens"),
    )
    cache_read_tokens: int = Field(
        default=0,
        serialization_alias="cacheReadTokens",
        validation_alias=AliasChoices("cacheReadTokens", "cache_read_tokens"),
    )
    output_tokens: int = Field(
        serialization_alias="outputTokens",
        validation_alias=AliasChoices("outputTokens", "output_tokens"),
    )
    characters_count: int = Field(
        serialization_alias="charactersCount",
        validation_alias=AliasChoices("charactersCount", "characters_count"),
    )
    cost_usd: float = Field(
        serialization_alias="costUsd",
        validation_alias=AliasChoices("costUsd", "cost_usd"),
    )


class DailyApiUsageDay(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    date: str
    total_cost_usd: float = Field(
        serialization_alias="totalCostUsd",
        validation_alias=AliasChoices("totalCostUsd", "total_cost_usd"),
    )
    request_count: int = Field(
        serialization_alias="requestCount",
        validation_alias=AliasChoices("requestCount", "request_count"),
    )
    input_tokens: int = Field(
        serialization_alias="inputTokens",
        validation_alias=AliasChoices("inputTokens", "input_tokens"),
    )
    cache_write_tokens: int = Field(
        default=0,
        serialization_alias="cacheWriteTokens",
        validation_alias=AliasChoices("cacheWriteTokens", "cache_write_tokens"),
    )
    cache_read_tokens: int = Field(
        default=0,
        serialization_alias="cacheReadTokens",
        validation_alias=AliasChoices("cacheReadTokens", "cache_read_tokens"),
    )
    output_tokens: int = Field(
        serialization_alias="outputTokens",
        validation_alias=AliasChoices("outputTokens", "output_tokens"),
    )
    characters_count: int = Field(
        serialization_alias="charactersCount",
        validation_alias=AliasChoices("charactersCount", "characters_count"),
    )
    by_model: list[DailyModelUsageItem] = Field(
        default_factory=list,
        serialization_alias="byModel",
        validation_alias=AliasChoices("byModel", "by_model"),
    )


class DailyApiUsageResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    translation_provider: str = Field(
        default="Anthropic Claude",
        serialization_alias="translationProvider",
        validation_alias=AliasChoices("translationProvider", "translation_provider"),
    )
    translation_model: str = Field(
        serialization_alias="translationModel",
        validation_alias=AliasChoices("translationModel", "translation_model"),
    )
    input_cost_per_mtok: float = Field(
        serialization_alias="inputCostPerMtok",
        validation_alias=AliasChoices("inputCostPerMtok", "input_cost_per_mtok"),
    )
    output_cost_per_mtok: float = Field(
        serialization_alias="outputCostPerMtok",
        validation_alias=AliasChoices("outputCostPerMtok", "output_cost_per_mtok"),
    )
    days_count: int = Field(
        serialization_alias="daysCount",
        validation_alias=AliasChoices("daysCount", "days_count"),
    )
    today_cost_usd: float = Field(
        serialization_alias="todayCostUsd",
        validation_alias=AliasChoices("todayCostUsd", "today_cost_usd"),
    )
    period_total_cost_usd: float = Field(
        serialization_alias="periodTotalCostUsd",
        validation_alias=AliasChoices("periodTotalCostUsd", "period_total_cost_usd"),
    )
    tts_provider: str = Field(
        default="omnivoice",
        serialization_alias="ttsProvider",
        validation_alias=AliasChoices("ttsProvider", "tts_provider"),
    )
    tts_model: str = Field(
        default="",
        serialization_alias="ttsModel",
        validation_alias=AliasChoices("ttsModel", "tts_model"),
    )
    tts_is_paid: bool = Field(
        default=False,
        serialization_alias="ttsIsPaid",
        validation_alias=AliasChoices("ttsIsPaid", "tts_is_paid"),
    )
    tts_input_cost_per_mtok: float = Field(
        default=0.0,
        serialization_alias="ttsInputCostPerMtok",
        validation_alias=AliasChoices("ttsInputCostPerMtok", "tts_input_cost_per_mtok"),
    )
    tts_output_cost_per_mtok: float = Field(
        default=0.0,
        serialization_alias="ttsOutputCostPerMtok",
        validation_alias=AliasChoices("ttsOutputCostPerMtok", "tts_output_cost_per_mtok"),
    )
    tts_today_cost_usd: float = Field(
        default=0.0,
        serialization_alias="ttsTodayCostUsd",
        validation_alias=AliasChoices("ttsTodayCostUsd", "tts_today_cost_usd"),
    )
    tts_period_total_cost_usd: float = Field(
        default=0.0,
        serialization_alias="ttsPeriodTotalCostUsd",
        validation_alias=AliasChoices(
            "ttsPeriodTotalCostUsd", "tts_period_total_cost_usd"
        ),
    )
    days: list[DailyApiUsageDay] = Field(default_factory=list)
    translation_days: list[DailyApiUsageDay] = Field(
        default_factory=list,
        serialization_alias="translationDays",
        validation_alias=AliasChoices("translationDays", "translation_days"),
    )
    tts_days: list[DailyApiUsageDay] = Field(
        default_factory=list,
        serialization_alias="ttsDays",
        validation_alias=AliasChoices("ttsDays", "tts_days"),
    )


class TranslationProviderInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    label: str
    model: str
    configured: bool


MarketGlobalConfigResponse.model_rebuild()


def _clean_term(value: str, *, field_label: str, max_len: int) -> str:
    clean = " ".join((value or "").split())
    if not clean:
        raise ValueError(f"{field_label} không được để trống.")
    if len(clean) > max_len:
        raise ValueError(f"{field_label} tối đa {max_len} ký tự.")
    return clean


class GlossaryTermResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    market_id: UUID | None = Field(
        default=None,
        serialization_alias="marketId",
        validation_alias=AliasChoices("marketId", "market_id"),
    )
    source_term: str = Field(
        serialization_alias="sourceTerm",
        validation_alias=AliasChoices("sourceTerm", "source_term"),
    )
    target_term: str = Field(
        serialization_alias="targetTerm",
        validation_alias=AliasChoices("targetTerm", "target_term"),
    )
    note: str = ""
    case_sensitive: bool = Field(
        default=False,
        serialization_alias="caseSensitive",
        validation_alias=AliasChoices("caseSensitive", "case_sensitive"),
    )
    is_active: bool = Field(
        default=True,
        serialization_alias="isActive",
        validation_alias=AliasChoices("isActive", "is_active"),
    )
    created_at: datetime = Field(
        serialization_alias="createdAt",
        validation_alias=AliasChoices("createdAt", "created_at"),
    )
    updated_at: datetime = Field(
        serialization_alias="updatedAt",
        validation_alias=AliasChoices("updatedAt", "updated_at"),
    )


class CreateGlossaryTermRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    market_id: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("marketId", "market_id"),
    )
    source_term: str = Field(
        min_length=1,
        max_length=200,
        validation_alias=AliasChoices("sourceTerm", "source_term"),
    )
    target_term: str = Field(
        min_length=1,
        max_length=400,
        validation_alias=AliasChoices("targetTerm", "target_term"),
    )
    note: str = Field(default="", max_length=500)
    case_sensitive: bool = Field(
        default=False,
        validation_alias=AliasChoices("caseSensitive", "case_sensitive"),
    )
    is_active: bool = Field(
        default=True,
        validation_alias=AliasChoices("isActive", "is_active"),
    )

    @field_validator("source_term")
    @classmethod
    def _source(cls, value: str) -> str:
        return _clean_term(value, field_label="Thuật ngữ gốc", max_len=200)

    @field_validator("target_term")
    @classmethod
    def _target(cls, value: str) -> str:
        return _clean_term(value, field_label="Bản dịch thuật ngữ", max_len=400)

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        return (value or "").strip()


class UpdateGlossaryTermRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source_term: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        validation_alias=AliasChoices("sourceTerm", "source_term"),
    )
    target_term: str | None = Field(
        default=None,
        min_length=1,
        max_length=400,
        validation_alias=AliasChoices("targetTerm", "target_term"),
    )
    note: str | None = Field(default=None, max_length=500)
    case_sensitive: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("caseSensitive", "case_sensitive"),
    )
    is_active: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("isActive", "is_active"),
    )

    @field_validator("source_term")
    @classmethod
    def _source(cls, value: str | None) -> str | None:
        return None if value is None else _clean_term(value, field_label="Thuật ngữ gốc", max_len=200)

    @field_validator("target_term")
    @classmethod
    def _target(cls, value: str | None) -> str | None:
        return None if value is None else _clean_term(value, field_label="Bản dịch thuật ngữ", max_len=400)


class DeleteGlossaryTermResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    deleted: bool = True
    id: UUID
