from collections import defaultdict
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.market import ApiUsageLog, Market, MarketGlobalConfig
from backend.app.schemas.market import (
    CreateMarketRequest,
    DailyApiUsageDay,
    DailyApiUsageResponse,
    DailyModelUsageItem,
    DeleteMarketResponse,
    MarketGlobalConfigResponse,
    MarketResponse,
    UpdateMarketGlobalConfigRequest,
    UpdateMarketRequest,
)
from backend.app.modules.translation.translation_prompt import (
    DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
)
from backend.app.shared import token_crypto
from backend.app.modules.translation import translation_providers
from backend.app.modules.tts import tts_engines


GEMINI_API_KEY_AAD = "market_global_config:gemini_api_key"
OPENAI_API_KEY_AAD = "market_global_config:openai_api_key"


def resolve_openai_api_key(config: MarketGlobalConfig | None) -> str:
    encrypted = (getattr(config, "openai_api_key_encrypted", "") or "").strip() if config else ""
    if encrypted:
        try:
            return token_crypto.decrypt_secret(
                encrypted,
                OPENAI_API_KEY_AAD,
                settings.TOKEN_ENCRYPTION_KEY,
            )
        except ValueError:
            return settings.OPENAI_API_KEY
    return settings.OPENAI_API_KEY


def resolve_translation_chain(config: MarketGlobalConfig | None) -> list[str]:
    """Admin-configured provider order, falling back to TRANSLATION_PROVIDER_CHAIN."""
    stored = translation_providers.parse_provider_chain(
        getattr(config, "translation_provider_chain", None) or []
    )
    return stored or translation_providers.default_provider_chain()


def resolve_translation_provider_configs(
    config: MarketGlobalConfig | None,
) -> list["translation_providers.TranslationProviderConfig"]:
    return translation_providers.resolve_provider_configs(
        resolve_translation_chain(config),
        openai_api_key=resolve_openai_api_key(config),
        gemini_api_key=resolve_gemini_api_key(config),
    )


def _describe_translation_providers(config: MarketGlobalConfig) -> list[dict[str, object]]:
    configs = translation_providers.resolve_provider_configs(
        translation_providers.SUPPORTED_TRANSLATION_PROVIDERS,
        openai_api_key=resolve_openai_api_key(config),
        gemini_api_key=resolve_gemini_api_key(config),
    )
    return [
        {
            "id": cfg.name,
            "label": translation_providers.PROVIDER_LABELS[cfg.name],
            "model": cfg.model,
            "configured": cfg.usable,
        }
        for cfg in configs
    ]


def resolve_gemini_api_key(config: MarketGlobalConfig | None) -> str:
    encrypted = (getattr(config, "gemini_api_key_encrypted", "") or "").strip() if config else ""
    if encrypted:
        try:
            return token_crypto.decrypt_secret(
                encrypted,
                GEMINI_API_KEY_AAD,
                settings.TOKEN_ENCRYPTION_KEY,
            )
        except ValueError:
            return settings.GEMINI_API_KEY
    return settings.GEMINI_API_KEY


def serialize_market(market: Market) -> MarketResponse:
    return MarketResponse.model_validate(market)


def _serialize_global_config(config: MarketGlobalConfig) -> MarketGlobalConfigResponse:
    effective_url = (getattr(config, "omnivoice_api_url", "") or "").strip() or settings.OMNIVOICE_API_URL
    has_key = bool((getattr(config, "omnivoice_api_key", "") or "").strip() or settings.OMNIVOICE_API_KEY)
    has_gemini_key = bool(
        (getattr(config, "gemini_api_key_encrypted", "") or "").strip()
        or settings.GEMINI_API_KEY
    )
    effective_gemini_model = (
        (getattr(config, "gemini_tts_model", "") or "").strip()
        or settings.GEMINI_TTS_MODEL
    )
    raw_provider = (config.tts_provider or "omnivoice").strip().lower()
    provider_key = "omnivoice" if raw_provider in ("", "edge_tts") else raw_provider
    if provider_key == "gemini_tts":
        effective_tts_concurrency = int(settings.GEMINI_TTS_CONCURRENCY)
    else:
        effective_tts_concurrency = int(settings.OMNIVOICE_BATCH_SIZE)
    chain = resolve_translation_chain(config)
    provider_infos = _describe_translation_providers(config)
    primary_info = next(
        (info for info in provider_infos if info["id"] == chain[0]),
        provider_infos[0],
    )
    has_openai_key = bool(
        (getattr(config, "openai_api_key_encrypted", "") or "").strip()
        or settings.OPENAI_API_KEY
    )
    return MarketGlobalConfigResponse(
        tts_provider=provider_key,
        omnivoice_api_url=effective_url,
        has_omnivoice_api_key=has_key,
        has_gemini_api_key=has_gemini_key,
        gemini_tts_model=effective_gemini_model,
        tts_concurrency=effective_tts_concurrency,
        translation_prompt_template=config.translation_prompt_template,
        default_translation_prompt_template=DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
        translation_provider=str(primary_info["label"]),
        translation_model=str(primary_info["model"]),
        translation_provider_chain=chain,
        translation_providers=provider_infos,
        has_openai_api_key=has_openai_key,
        updated_at=config.updated_at,
    )


async def _get_or_create_global_config(db: AsyncSession) -> MarketGlobalConfig:
    stmt = select(MarketGlobalConfig).where(MarketGlobalConfig.id == 1)
    config = (await db.execute(stmt)).scalar_one_or_none()
    if config is None:
        now = datetime.now(timezone.utc)
        config = MarketGlobalConfig(
            id=1,
            tts_provider="omnivoice",
            translation_prompt_template=DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
            updated_at=now,
        )
        db.add(config)
        await db.commit()
    return config


async def get_global_config(db: AsyncSession) -> MarketGlobalConfigResponse:
    config = await _get_or_create_global_config(db)
    return _serialize_global_config(config)


async def update_global_config(
    payload: UpdateMarketGlobalConfigRequest,
    db: AsyncSession,
) -> MarketGlobalConfigResponse:
    config = await _get_or_create_global_config(db)
    if payload.tts_provider is not None:
        clean_provider = payload.tts_provider.strip()
        if not clean_provider:
            raise HTTPException(
                status_code=422,
                detail="Nhà cung cấp giọng đọc không được để trống.",
            )
        config.tts_provider = clean_provider

    if payload.omnivoice_api_url is not None:
        clean_url = payload.omnivoice_api_url.strip().rstrip("/")
        if clean_url and not (
            clean_url.startswith("http://") or clean_url.startswith("https://")
        ):
            raise HTTPException(
                status_code=422,
                detail="URL máy chủ OmniVoice phải bắt đầu bằng http:// hoặc https://.",
            )
        config.omnivoice_api_url = clean_url

    if payload.omnivoice_api_key is not None:
        config.omnivoice_api_key = payload.omnivoice_api_key.strip()

    if payload.gemini_api_key is not None:
        clean_gemini_key = payload.gemini_api_key.strip()
        if not clean_gemini_key:
            config.gemini_api_key_encrypted = ""
        else:
            try:
                config.gemini_api_key_encrypted = token_crypto.encrypt_secret(
                    clean_gemini_key,
                    GEMINI_API_KEY_AAD,
                    settings.TOKEN_ENCRYPTION_KEY,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=500,
                    detail=f"Không thể mã hóa API key Gemini: {exc}",
                ) from exc

    if payload.openai_api_key is not None:
        clean_openai_key = payload.openai_api_key.strip()
        if not clean_openai_key:
            config.openai_api_key_encrypted = ""
        else:
            try:
                config.openai_api_key_encrypted = token_crypto.encrypt_secret(
                    clean_openai_key,
                    OPENAI_API_KEY_AAD,
                    settings.TOKEN_ENCRYPTION_KEY,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=500,
                    detail=f"Không thể mã hóa API key OpenAI: {exc}",
                ) from exc

    if payload.translation_provider_chain is not None:
        if not payload.translation_provider_chain:
            raise HTTPException(
                status_code=422,
                detail="Chuỗi nhà cung cấp dịch phải có ít nhất một nhà cung cấp.",
            )
        config.translation_provider_chain = list(payload.translation_provider_chain)

    if payload.gemini_tts_model is not None:
        clean_model = payload.gemini_tts_model.strip()
        config.gemini_tts_model = clean_model or settings.GEMINI_TTS_MODEL

    if payload.translation_prompt_template is not None:
        clean_prompt = payload.translation_prompt_template.strip()
        config.translation_prompt_template = (
            clean_prompt or DEFAULT_TRANSLATION_PROMPT_TEMPLATE
        )

    config.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return _serialize_global_config(config)


async def check_omnivoice_connection(
    db: AsyncSession,
    *,
    override_url: str | None = None,
    override_api_key: str | None = None,
) -> dict[str, object]:
    config = await _get_or_create_global_config(db)
    api_url = (
        override_url.strip().rstrip("/")
        if override_url is not None
        else ((config.omnivoice_api_url or "").strip() or settings.OMNIVOICE_API_URL)
    )
    api_key = (
        override_api_key.strip()
        if override_api_key is not None and override_api_key.strip()
        else ((config.omnivoice_api_key or "").strip() or settings.OMNIVOICE_API_KEY)
    )
    return await tts_engines.check_omnivoice_health(api_url, api_key)


async def check_tts_connection(
    db: AsyncSession,
    *,
    provider: str | None = None,
    override_url: str | None = None,
    override_api_key: str | None = None,
    override_gemini_api_key: str | None = None,
    override_gemini_model: str | None = None,
) -> dict[str, object]:
    config = await _get_or_create_global_config(db)
    raw_target = (provider or config.tts_provider or "omnivoice").strip().lower()
    target = "omnivoice" if raw_target in ("", "edge_tts") else raw_target
    if target == "gemini_tts":
        api_key = (
            override_gemini_api_key.strip()
            if override_gemini_api_key is not None and override_gemini_api_key.strip()
            else resolve_gemini_api_key(config)
        )
        model = (
            override_gemini_model.strip()
            if override_gemini_model is not None and override_gemini_model.strip()
            else ((getattr(config, "gemini_tts_model", "") or "").strip() or settings.GEMINI_TTS_MODEL)
        )
        return await tts_engines.check_gemini_tts_health(api_key, model)
    if target == "omnivoice":
        return await check_omnivoice_connection(
            db,
            override_url=override_url,
            override_api_key=override_api_key,
        )
    return {
        "ok": False,
        "mode": "unsupported",
        "device": None,
        "model": None,
        "message": "Hiện hệ thống hỗ trợ kiểm tra kết nối cho Gemini TTS và OmniVoice.",
    }


async def record_api_usage(
    db: AsyncSession,
    *,
    user_id: UUID,
    service_type: str,
    provider: str,
    model_name: str,
    cost_usd: float,
    input_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
    output_tokens: int = 0,
    characters_count: int = 0,
    market_id: UUID | None = None,
    task_id: UUID | None = None,
) -> ApiUsageLog:
    row = ApiUsageLog(
        id=uuid4(),
        user_id=user_id,
        market_id=market_id,
        task_id=task_id,
        service_type=service_type.strip(),
        provider=provider.strip(),
        model_name=model_name.strip(),
        input_tokens=max(0, int(input_tokens)),
        cache_write_tokens=max(0, int(cache_write_tokens)),
        cache_read_tokens=max(0, int(cache_read_tokens)),
        output_tokens=max(0, int(output_tokens)),
        characters_count=max(0, int(characters_count)),
        cost_usd=round(max(0.0, float(cost_usd)), 6),
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    await db.commit()
    return row


def _aggregate_usage_days(
    rows: list[ApiUsageLog],
    *,
    today_date,
    safe_days: int,
) -> tuple[list[DailyApiUsageDay], float, float]:
    day_totals: dict[str, dict[str, float | int]] = {}
    day_models: dict[str, dict[tuple[str, str, str], dict[str, float | int]]] = (
        defaultdict(dict)
    )

    for offset in range(safe_days):
        day_str = (today_date - timedelta(days=offset)).isoformat()
        day_totals[day_str] = {
            "total_cost_usd": 0.0,
            "request_count": 0,
            "input_tokens": 0,
            "cache_write_tokens": 0,
            "cache_read_tokens": 0,
            "output_tokens": 0,
            "characters_count": 0,
        }

    for row in rows:
        created = row.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        day_str = created.astimezone(timezone.utc).date().isoformat()
        if day_str not in day_totals:
            continue

        cw = int(getattr(row, "cache_write_tokens", 0) or 0)
        cr = int(getattr(row, "cache_read_tokens", 0) or 0)

        day_bucket = day_totals[day_str]
        day_bucket["total_cost_usd"] = round(
            float(day_bucket["total_cost_usd"]) + float(row.cost_usd), 6
        )
        day_bucket["request_count"] = int(day_bucket["request_count"]) + 1
        day_bucket["input_tokens"] = int(day_bucket["input_tokens"]) + int(
            row.input_tokens
        )
        day_bucket["cache_write_tokens"] = int(day_bucket["cache_write_tokens"]) + cw
        day_bucket["cache_read_tokens"] = int(day_bucket["cache_read_tokens"]) + cr
        day_bucket["output_tokens"] = int(day_bucket["output_tokens"]) + int(
            row.output_tokens
        )
        day_bucket["characters_count"] = int(day_bucket["characters_count"]) + int(
            row.characters_count
        )

        key = (row.model_name, row.provider, row.service_type)
        model_bucket = day_models[day_str].get(key)
        if model_bucket is None:
            model_bucket = {
                "request_count": 0,
                "input_tokens": 0,
                "cache_write_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "characters_count": 0,
                "cost_usd": 0.0,
            }
            day_models[day_str][key] = model_bucket

        model_bucket["request_count"] = int(model_bucket["request_count"]) + 1
        model_bucket["input_tokens"] = int(model_bucket["input_tokens"]) + int(
            row.input_tokens
        )
        model_bucket["cache_write_tokens"] = int(
            model_bucket["cache_write_tokens"]
        ) + cw
        model_bucket["cache_read_tokens"] = int(
            model_bucket["cache_read_tokens"]
        ) + cr
        model_bucket["output_tokens"] = int(model_bucket["output_tokens"]) + int(
            row.output_tokens
        )
        model_bucket["characters_count"] = int(model_bucket["characters_count"]) + int(
            row.characters_count
        )
        model_bucket["cost_usd"] = round(
            float(model_bucket["cost_usd"]) + float(row.cost_usd), 6
        )

    day_entries: list[DailyApiUsageDay] = []
    period_total = 0.0
    today_key = today_date.isoformat()
    today_cost = 0.0

    for offset in range(safe_days):
        day_str = (today_date - timedelta(days=offset)).isoformat()
        totals = day_totals[day_str]
        cost_val = round(float(totals["total_cost_usd"]), 6)
        period_total = round(period_total + cost_val, 6)
        if day_str == today_key:
            today_cost = cost_val

        by_model_items = [
            DailyModelUsageItem(
                model_name=model_name,
                provider=provider,
                service_type=service_type,
                request_count=int(stats["request_count"]),
                input_tokens=int(stats["input_tokens"]),
                cache_write_tokens=int(stats["cache_write_tokens"]),
                cache_read_tokens=int(stats["cache_read_tokens"]),
                output_tokens=int(stats["output_tokens"]),
                characters_count=int(stats["characters_count"]),
                cost_usd=round(float(stats["cost_usd"]), 6),
            )
            for (model_name, provider, service_type), stats in sorted(
                day_models[day_str].items(),
                key=lambda item: float(item[1]["cost_usd"]),
                reverse=True,
            )
        ]

        day_entries.append(
            DailyApiUsageDay(
                date=day_str,
                total_cost_usd=cost_val,
                request_count=int(totals["request_count"]),
                input_tokens=int(totals["input_tokens"]),
                cache_write_tokens=int(totals["cache_write_tokens"]),
                cache_read_tokens=int(totals["cache_read_tokens"]),
                output_tokens=int(totals["output_tokens"]),
                characters_count=int(totals["characters_count"]),
                by_model=by_model_items,
            )
        )

    return day_entries, today_cost, period_total


async def get_daily_api_usage(
    user_id: UUID,
    db: AsyncSession,
    *,
    is_admin: bool = False,
    days: int = 7,
) -> DailyApiUsageResponse:
    safe_days = max(1, min(30, int(days)))
    now_utc = datetime.now(timezone.utc)
    today_date = now_utc.date()
    start_date = today_date - timedelta(days=safe_days - 1)
    start_dt = datetime(
        start_date.year,
        start_date.month,
        start_date.day,
        tzinfo=timezone.utc,
    )

    stmt = (
        select(ApiUsageLog)
        .where(ApiUsageLog.created_at >= start_dt)
        .order_by(desc(ApiUsageLog.created_at))
    )
    if not is_admin:
        stmt = stmt.where(ApiUsageLog.user_id == user_id)

    rows = list((await db.execute(stmt)).scalars().all())
    global_cfg = await db.get(MarketGlobalConfig, 1)
    raw_tts_provider = (
        (getattr(global_cfg, "tts_provider", "") or "omnivoice").strip().lower()
        if global_cfg
        else "omnivoice"
    )
    tts_provider = "omnivoice" if raw_tts_provider in ("", "edge_tts") else raw_tts_provider
    tts_model = (
        (getattr(global_cfg, "gemini_tts_model", "") or settings.GEMINI_TTS_MODEL).strip()
        if tts_provider == "gemini_tts"
        else settings.OMNIVOICE_MODEL_ID
    )
    tts_is_paid = tts_provider == "gemini_tts"
    if tts_is_paid:
        from backend.app.modules.tts import tts_engines

        tts_in_rate, tts_out_rate = tts_engines.resolve_gemini_tts_rates(tts_model)
    else:
        tts_in_rate, tts_out_rate = 0.0, 0.0

    day_entries, today_cost, period_total = _aggregate_usage_days(
        rows, today_date=today_date, safe_days=safe_days
    )
    translation_rows = [r for r in rows if (r.service_type or "").lower() != "tts"]
    tts_rows = [r for r in rows if (r.service_type or "").lower() == "tts"]

    translation_days, _, _ = _aggregate_usage_days(
        translation_rows, today_date=today_date, safe_days=safe_days
    )
    tts_days, tts_today_cost, tts_period_total = _aggregate_usage_days(
        tts_rows, today_date=today_date, safe_days=safe_days
    )

    return DailyApiUsageResponse(
        translation_provider="Anthropic Claude",
        translation_model=settings.CLAUDE_TRANSLATION_MODEL,
        input_cost_per_mtok=settings.CLAUDE_INPUT_COST_PER_MTOK,
        output_cost_per_mtok=settings.CLAUDE_OUTPUT_COST_PER_MTOK,
        days_count=safe_days,
        today_cost_usd=today_cost,
        period_total_cost_usd=period_total,
        tts_provider=tts_provider,
        tts_model=tts_model,
        tts_is_paid=tts_is_paid,
        tts_input_cost_per_mtok=tts_in_rate,
        tts_output_cost_per_mtok=tts_out_rate,
        tts_today_cost_usd=tts_today_cost,
        tts_period_total_cost_usd=tts_period_total,
        days=day_entries,
        translation_days=translation_days,
        tts_days=tts_days,
    )


async def list_markets(
    user_id: UUID,
    db: AsyncSession,
    *,
    is_admin: bool = False,
    search: str | None = None,
    is_active: bool | None = None,
) -> list[MarketResponse]:
    stmt = select(Market).order_by(desc(Market.created_at))
    if not is_admin:
        stmt = stmt.where(Market.user_id == user_id)
    if is_active is not None:
        stmt = stmt.where(Market.is_active == is_active)
    clean_search = (search or "").strip()
    if clean_search:
        pattern = f"%{clean_search}%"
        stmt = stmt.where(
            or_(
                Market.code.ilike(pattern),
                Market.name.ilike(pattern),
                Market.target_language.ilike(pattern),
            )
        )
    rows = list((await db.execute(stmt)).scalars().all())
    return [serialize_market(item) for item in rows]


async def _find_market(
    user_id: UUID,
    market_id: UUID,
    db: AsyncSession,
    *,
    is_admin: bool = False,
) -> Market:
    stmt = select(Market).where(Market.id == market_id)
    if not is_admin:
        stmt = stmt.where(Market.user_id == user_id)
    market = (await db.execute(stmt)).scalar_one_or_none()
    if market is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thị trường này.")
    return market


async def create_market(
    user_id: UUID,
    payload: CreateMarketRequest,
    db: AsyncSession,
) -> MarketResponse:
    dup_stmt = select(Market).where(
        Market.user_id == user_id,
        Market.code == payload.code,
    )
    existing = (await db.execute(dup_stmt)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Mã thị trường '{payload.code}' đã tồn tại.",
        )

    now = datetime.now(timezone.utc)
    market = Market(
        id=uuid4(),
        user_id=user_id,
        code=payload.code,
        name=payload.name.strip(),
        target_language=payload.target_language.strip(),
        chars_per_second=float(payload.chars_per_second),
        lang_notes=payload.lang_notes.strip(),
        tts_voice_male=payload.tts_voice_male.strip(),
        tts_voice_female=payload.tts_voice_female.strip(),
        tts_speaking_rate=float(payload.tts_speaking_rate),
        is_active=bool(payload.is_active),
        created_at=now,
        updated_at=now,
    )
    db.add(market)
    try:
        await db.commit()
    except IntegrityError as err:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Mã thị trường '{payload.code}' đã tồn tại.",
        ) from err
    return serialize_market(market)


async def update_market(
    user_id: UUID,
    market_id: UUID,
    payload: UpdateMarketRequest,
    db: AsyncSession,
    *,
    is_admin: bool = False,
) -> MarketResponse:
    market = await _find_market(user_id, market_id, db, is_admin=is_admin)

    if payload.code is not None and payload.code != market.code:
        dup_stmt = select(Market).where(
            Market.user_id == market.user_id,
            Market.code == payload.code,
            Market.id != market.id,
        )
        if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Mã thị trường '{payload.code}' đã tồn tại.",
            )
        market.code = payload.code

    if payload.name is not None:
        market.name = payload.name.strip()
    if payload.target_language is not None:
        market.target_language = payload.target_language.strip()
    if payload.chars_per_second is not None:
        market.chars_per_second = float(payload.chars_per_second)
    if payload.lang_notes is not None:
        market.lang_notes = payload.lang_notes.strip()
    if payload.tts_voice_male is not None:
        market.tts_voice_male = payload.tts_voice_male.strip()
    if payload.tts_voice_female is not None:
        market.tts_voice_female = payload.tts_voice_female.strip()
    if payload.tts_ref_text_male is not None:
        market.tts_ref_text_male = payload.tts_ref_text_male.strip()
    if payload.tts_ref_text_female is not None:
        market.tts_ref_text_female = payload.tts_ref_text_female.strip()
    if payload.tts_speaking_rate is not None:
        market.tts_speaking_rate = float(payload.tts_speaking_rate)
    if payload.tts_climax_config is not None:
        from backend.app.modules.speakers import climax_voice

        current = climax_voice.normalize_climax_config(market.tts_climax_config)
        incoming = dict(payload.tts_climax_config)
        # Reference samples are managed by the voice-sample endpoints, never by this PATCH.
        incoming.pop("refAudio", None)
        merged = climax_voice.normalize_climax_config({**current, **incoming})
        merged["refAudio"] = current["refAudio"]
        if not isinstance(incoming.get("refText"), dict):
            merged["refText"] = current["refText"]
        market.tts_climax_config = merged
    if payload.is_active is not None:
        market.is_active = bool(payload.is_active)

    market.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError as err:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Mã thị trường bị trùng lặp.",
        ) from err
    return serialize_market(market)


async def delete_market(
    user_id: UUID,
    market_id: UUID,
    db: AsyncSession,
    *,
    is_admin: bool = False,
) -> DeleteMarketResponse:
    market = await _find_market(user_id, market_id, db, is_admin=is_admin)
    await db.delete(market)
    await db.commit()
    for gender in ("male", "female"):
        try:
            tts_engines.delete_voice_sample_file(market_id, gender)
        except Exception:
            pass
    return DeleteMarketResponse(deleted=True, market_id=market_id)


async def upload_market_voice_sample(
    user_id: UUID,
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    raw_bytes: bytes,
    filename: str,
    ref_text: str | None,
    db: AsyncSession,
    *,
    is_admin: bool = False,
    variant: str | None = None,
) -> MarketResponse:
    market = await _find_market(user_id, market_id, db, is_admin=is_admin)
    slot = f"{gender}_climax" if variant == "climax" else gender
    try:
        meta = tts_engines.normalize_voice_sample(
            raw_bytes,
            market_id=market.id,
            gender=slot,
            original_filename=filename,
        )
    except tts_engines.TtsEngineError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err

    if variant == "climax":
        from backend.app.modules.speakers import climax_voice

        cfg = climax_voice.normalize_climax_config(market.tts_climax_config)
        cfg["refAudio"][gender] = meta.relative_path
        if ref_text is not None:
            cfg["refText"][gender] = ref_text.strip()
        market.tts_climax_config = cfg
    elif gender == "male":
        market.tts_ref_audio_male = meta.relative_path
        if ref_text is not None:
            market.tts_ref_text_male = ref_text.strip()
    else:
        market.tts_ref_audio_female = meta.relative_path
        if ref_text is not None:
            market.tts_ref_text_female = ref_text.strip()

    market.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return serialize_market(market)


async def get_market_voice_sample_path(
    user_id: UUID,
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    db: AsyncSession,
    *,
    is_admin: bool = False,
    variant: str | None = None,
):
    market = await _find_market(user_id, market_id, db, is_admin=is_admin)
    if variant == "climax":
        from backend.app.modules.speakers import climax_voice

        rel_path = climax_voice.normalize_climax_config(market.tts_climax_config)["refAudio"][gender]
    else:
        rel_path = (
            market.tts_ref_audio_male if gender == "male" else market.tts_ref_audio_female
        )
    resolved = tts_engines.resolve_voice_sample_file(rel_path)
    if resolved is None:
        raise HTTPException(status_code=404, detail="Chưa có file giọng mẫu cho vai này.")
    return resolved


async def delete_market_voice_sample(
    user_id: UUID,
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    db: AsyncSession,
    *,
    is_admin: bool = False,
    variant: str | None = None,
) -> MarketResponse:
    market = await _find_market(user_id, market_id, db, is_admin=is_admin)
    if variant == "climax":
        from backend.app.modules.speakers import climax_voice

        tts_engines.delete_voice_sample_file(market.id, f"{gender}_climax")
        cfg = climax_voice.normalize_climax_config(market.tts_climax_config)
        cfg["refAudio"][gender] = ""
        cfg["refText"][gender] = ""
        market.tts_climax_config = cfg
        market.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return serialize_market(market)
    tts_engines.delete_voice_sample_file(market.id, gender)
    if gender == "male":
        market.tts_ref_audio_male = ""
        market.tts_ref_text_male = ""
    else:
        market.tts_ref_audio_female = ""
        market.tts_ref_text_female = ""
    market.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return serialize_market(market)


def list_voice_catalog(
    *,
    lang: str | None = None,
    gender: str | None = None,
    market_code: str | None = None,
    target_language: str | None = None,
) -> dict[str, object]:
    from backend.app.modules.tts import voice_catalog

    resolved_lang = (lang or "").strip().lower() or voice_catalog.resolve_catalog_language(
        market_code,
        target_language,
    )
    voices = voice_catalog.list_catalog_voices(
        lang=resolved_lang if lang else None,
        gender=gender,
    )
    return {
        "resolvedLang": resolved_lang or "",
        "languages": voice_catalog.list_catalog_languages(),
        "voices": [voice_catalog.serialize_catalog_voice(v) for v in voices],
    }


def get_voice_catalog_preview_path(lang: str, voice_id: str):
    from backend.app.modules.tts import voice_catalog

    voice = voice_catalog.get_catalog_voice(lang, voice_id)
    if voice is None or not voice.wav_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy giọng mẫu trong thư viện.")
    return voice.wav_path


async def apply_market_voice_catalog_preset(
    user_id: UUID,
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    *,
    lang: str,
    voice_id: str,
    sync_cps: bool,
    db: AsyncSession,
    is_admin: bool = False,
) -> MarketResponse:
    from backend.app.modules.tts import voice_catalog

    market = await _find_market(user_id, market_id, db, is_admin=is_admin)
    voice = voice_catalog.get_catalog_voice(lang, voice_id)
    if voice is None or not voice.wav_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy giọng mẫu trong thư viện.")

    raw_bytes = voice.wav_path.read_bytes()
    try:
        meta = tts_engines.normalize_voice_sample(
            raw_bytes,
            market_id=market.id,
            gender=gender,
            original_filename=voice.wav_filename,
        )
    except tts_engines.TtsEngineError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err

    if gender == "male":
        market.tts_ref_audio_male = meta.relative_path
        market.tts_ref_text_male = voice.ref_text
    else:
        market.tts_ref_audio_female = meta.relative_path
        market.tts_ref_text_female = voice.ref_text

    if sync_cps and voice.cps is not None and 0 < voice.cps <= 50:
        market.chars_per_second = round(float(voice.cps), 1)

    market.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return serialize_market(market)
