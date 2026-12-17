from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.profile import Base

_JSONType = JSON().with_variant(JSONB, "postgresql")


class MarketGlobalConfig(Base):
    """Singleton configuration shared across all target markets (TTS provider & prompt)."""

    __tablename__ = "market_global_config"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_market_global_config_singleton"),
        {"schema": "public"},
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        default=1,
        server_default=text("1"),
    )
    tts_provider: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'omnivoice'"),
    )
    omnivoice_api_url: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    omnivoice_api_key: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    gemini_api_key_encrypted: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    gemini_tts_model: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="gemini-2.5-flash-preview-tts",
        server_default=text("'gemini-2.5-flash-preview-tts'"),
    )
    translation_prompt_template: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    translation_provider_chain: Mapped[list[str]] = mapped_column(
        _JSONType,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    openai_api_key_encrypted: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Market(Base):
    """Target market configuration for TransVoice translation and TTS steps."""

    __tablename__ = "markets"
    __table_args__ = (
        CheckConstraint(
            "tts_speaking_rate >= 0.5 AND tts_speaking_rate <= 2.0",
            name="ck_markets_tts_speaking_rate",
        ),
        CheckConstraint(
            "chars_per_second > 0 AND chars_per_second <= 50",
            name="ck_markets_chars_per_second",
        ),
        UniqueConstraint("user_id", "code", name="uq_markets_user_code"),
        Index("idx_markets_user_created", "user_id", text("created_at DESC")),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    target_language: Mapped[str] = mapped_column(Text, nullable=False)
    chars_per_second: Mapped[float] = mapped_column(
        Double,
        nullable=False,
        server_default=text("15.0"),
    )
    lang_notes: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("''"),
    )
    tts_voice_male: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("''"),
    )
    tts_voice_female: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("''"),
    )
    tts_ref_audio_male: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    tts_ref_text_male: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    tts_ref_audio_female: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    tts_ref_text_female: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    tts_speaking_rate: Mapped[float] = mapped_column(
        Double,
        nullable=False,
        server_default=text("1.0"),
    )
    # Climax voice settings (see services/climax_voice.py); NULL = defaults (disabled).
    tts_climax_config: Mapped[dict | None] = mapped_column(_JSONType, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ApiUsageLog(Base):
    """Per-request API usage and cost record for translation/TTS calls."""

    __tablename__ = "api_usage_logs"
    __table_args__ = (
        Index("idx_api_usage_logs_created_at", text("created_at DESC")),
        Index("idx_api_usage_logs_user_created", "user_id", text("created_at DESC")),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    market_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("public.markets.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Decoupled from local SQLite dub_tasks (migration 0023); retains local task UUID for correlation
    task_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    service_type: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    cache_read_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    characters_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    cost_usd: Mapped[float] = mapped_column(
        Double,
        nullable=False,
        server_default=text("0.0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class TranslationGlossaryTerm(Base):
    """Structured glossary entry injected into Step 2 translation prompts.

    `market_id IS NULL` means the term applies to every market of its owner.
    """

    __tablename__ = "translation_glossary_terms"
    __table_args__ = (
        CheckConstraint(
            "char_length(source_term) BETWEEN 1 AND 200",
            name="ck_glossary_source_term_len",
        ),
        CheckConstraint(
            "char_length(target_term) BETWEEN 1 AND 400",
            name="ck_glossary_target_term_len",
        ),
        Index("idx_glossary_user_market", "user_id", "market_id"),
        {"schema": "public"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("public.profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    market_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("public.markets.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_term: Mapped[str] = mapped_column(Text, nullable=False)
    target_term: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    case_sensitive: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
