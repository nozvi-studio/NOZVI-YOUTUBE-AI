from collections import defaultdict
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import wave
from uuid import UUID, uuid4

import httpx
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
    TtsProviderChoiceResponse,
    TtsProviderOption,
    UpdateMarketGlobalConfigRequest,
    UpdateMarketRequest,
)
from backend.app.modules.translation.translation_prompt import (
    DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
)
from backend.app.shared import machine_settings
from backend.app.shared.market_machine_settings import save_machine_settings, with_machine_settings
from backend.app.modules.translation import translation_providers
from backend.app.modules.pipeline.transvoice_logs import safe_record_event_log
from backend.app.modules.tts import provider_choice, tts_engines, tts_vina

logger = logging.getLogger(__name__)


# API keys come from this machine's environment only. The key columns that still exist on
# MarketGlobalConfig are ignored.
def resolve_openai_api_key() -> str:
    return settings.OPENAI_API_KEY


def resolve_gemini_api_key() -> str:
    return settings.GEMINI_API_KEY


def resolve_omnivoice_api_key() -> str:
    return settings.OMNIVOICE_API_KEY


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
        openai_api_key=resolve_openai_api_key(),
        gemini_api_key=resolve_gemini_api_key(),
    )


def _describe_translation_providers(config: MarketGlobalConfig) -> list[dict[str, object]]:
    configs = translation_providers.resolve_provider_configs(
        translation_providers.SUPPORTED_TRANSLATION_PROVIDERS,
        openai_api_key=resolve_openai_api_key(),
        gemini_api_key=resolve_gemini_api_key(),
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


def serialize_market(market: Market) -> MarketResponse:
    """The shared market with this machine's reading settings applied."""
    return MarketResponse.model_validate(with_machine_settings(market))


def _save_on_this_machine(market: Market, **changes: object) -> None:
    """Store what the user chose, even when it equals the shared starting value."""
    changed = {k: v for k, v in changes.items() if v is not None}
    if not changed:
        return
    try:
        save_machine_settings(market, **changed)
    except OSError as err:
        raise HTTPException(
            status_code=503,
            detail="Chưa lưu được cài đặt trên máy này. Hãy thử lại.",
        ) from err


def _save_form_changes(market: Market, **values: object) -> None:
    """The form sends every field; untouched ones keep following the shared market."""
    current = with_machine_settings(market)
    _save_on_this_machine(market, **{k: v for k, v in values.items() if v != getattr(current, k)})


def _delete_unused_voice_file(market_id: UUID, slot: str) -> None:
    """Remove an uploaded sample unless a market's settings on this machine still use it.

    Files are stored per market, settings per code: a renamed code may still read it.
    """
    root = Path(settings.MEDIA_DATA_DIR).resolve()
    path = tts_engines.voice_sample_path(market_id, slot).relative_to(root).as_posix()
    if not machine_settings.market_settings_mention(path):
        tts_engines.delete_voice_sample_file(market_id, slot)


def _serialize_global_config(config: MarketGlobalConfig) -> MarketGlobalConfigResponse:
    effective_url = (getattr(config, "omnivoice_api_url", "") or "").strip() or settings.OMNIVOICE_API_URL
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
    return MarketGlobalConfigResponse(
        tts_provider=provider_key,
        omnivoice_api_url=effective_url,
        has_omnivoice_api_key=bool(resolve_omnivoice_api_key()),
        has_gemini_api_key=bool(resolve_gemini_api_key()),
        gemini_tts_model=effective_gemini_model,
        tts_concurrency=effective_tts_concurrency,
        translation_prompt_template=config.translation_prompt_template,
        default_translation_prompt_template=DEFAULT_TRANSLATION_PROMPT_TEMPLATE,
        translation_provider=str(primary_info["label"]),
        translation_model=str(primary_info["model"]),
        translation_provider_chain=chain,
        translation_providers=provider_infos,
        has_openai_api_key=bool(resolve_openai_api_key()),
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


async def get_tts_provider_choice(db: AsyncSession, *, is_admin: bool) -> TtsProviderChoiceResponse:
    config = await _get_or_create_global_config(db)
    active = provider_choice.active_provider(config)
    offered = provider_choice.selectable_providers(config, is_admin=is_admin)
    if active not in offered:
        # An admin chose it on this machine: show it, although this account cannot choose it.
        offered.append(active)
    vina_ready = await tts_vina.is_ready(settings.VINA_TTS_API_URL)
    markets = await list_markets(db)
    return TtsProviderChoiceResponse(
        provider=active,
        is_saved=provider_choice.saved_provider() is not None,
        options=[TtsProviderOption(id=p, ready=p != tts_vina.PROVIDER or vina_ready) for p in offered],
        vina_languages={
            m.id: language for m in markets if (language := provider_choice.vina_language(m)) is not None
        },
    )


async def save_tts_provider_choice(
    db: AsyncSession, provider: str, *, is_admin: bool
) -> TtsProviderChoiceResponse:
    config = await _get_or_create_global_config(db)
    if provider not in provider_choice.selectable_providers(config, is_admin=is_admin):
        raise HTTPException(status_code=403, detail="Bạn chưa được dùng nhà cung cấp giọng đọc này.")
    try:
        # A member may use Gemini only while the team does, so the machine follows the team there.
        follows_team = provider == provider_choice.GEMINI and not is_admin
        machine_settings.save_tts_provider(None if follows_team else provider)
    except OSError as err:
        raise HTTPException(
            status_code=503,
            detail="Chưa lưu được cài đặt trên máy này. Hãy thử lại.",
        ) from err
    return await get_tts_provider_choice(db, is_admin=is_admin)


async def get_vina_voice_preview(voice_id: str, language: str) -> Path:
    """A short sentence in this voice, made on first use and kept on this machine."""
    if voice_id not in {v.voice_id for v in tts_vina.VOICES} or language not in tts_vina.LANGUAGES:
        raise HTTPException(status_code=404, detail="Không tìm thấy giọng này.")
    # The scan for videos in the data folder skips names that start with a dot.
    path = Path(settings.MEDIA_DATA_DIR).resolve() / ".vina_preview" / f"{language}-{voice_id}.wav"
    if path.is_file():
        return path
    try:
        async with httpx.AsyncClient() as client:
            pcm = await tts_vina.synthesize_vina_pcm(
                client=client,
                api_url=settings.VINA_TTS_API_URL,
                text=tts_vina.PREVIEW_TEXTS[language],
                language=language,
                voice=voice_id,
            )
    except tts_engines.TtsEngineError as err:
        raise HTTPException(status_code=503, detail=str(err)) from err
    if not pcm:
        raise HTTPException(status_code=503, detail="vina-tts chưa đọc được câu nghe thử. Hãy thử lại.")
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_name(f"{path.stem}-{uuid4().hex[:8]}.part")
    with wave.open(str(unfinished), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(tts_engines.SAMPLE_RATE)
        out.writeframes(pcm)
    try:
        unfinished.replace(path)
    except PermissionError:
        # Another request finished the same preview and is sending it right now.
        unfinished.unlink(missing_ok=True)
    return path


async def check_omnivoice_connection(
    db: AsyncSession,
    *,
    override_url: str | None = None,
) -> dict[str, object]:
    config = await _get_or_create_global_config(db)
    api_url = (
        override_url.strip().rstrip("/")
        if override_url is not None
        else ((config.omnivoice_api_url or "").strip() or settings.OMNIVOICE_API_URL)
    )
    return await tts_engines.check_omnivoice_health(api_url, resolve_omnivoice_api_key())


async def check_tts_connection(
    db: AsyncSession,
    *,
    provider: str | None = None,
    override_url: str | None = None,
    override_gemini_model: str | None = None,
) -> dict[str, object]:
    config = await _get_or_create_global_config(db)
    raw_target = (provider or config.tts_provider or "omnivoice").strip().lower()
    target = "omnivoice" if raw_target in ("", "edge_tts") else raw_target
    if target == "gemini_tts":
        model = (
            override_gemini_model.strip()
            if override_gemini_model is not None and override_gemini_model.strip()
            else ((getattr(config, "gemini_tts_model", "") or "").strip() or settings.GEMINI_TTS_MODEL)
        )
        return await tts_engines.check_gemini_tts_health(resolve_gemini_api_key(), model)
    if target == "omnivoice":
        return await check_omnivoice_connection(db, override_url=override_url)
    return {
        "ok": False,
        "mode": "unsupported",
        "device": None,
        "model": None,
        "message": "Hiện hệ thống hỗ trợ kiểm tra kết nối cho Gemini TTS và OmniVoice.",
    }


# Standalone SRT files. Every service type except "tts" also counts as translation.
SRT_SERVICE_TYPE = "srt_translation"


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
    db: AsyncSession,
    *,
    search: str | None = None,
    is_active: bool | None = None,
) -> list[MarketResponse]:
    """Every market of the team; `Market.user_id` only records who created it."""
    stmt = select(Market).order_by(desc(Market.created_at))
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


async def _find_market(market_id: UUID, db: AsyncSession) -> Market:
    stmt = select(Market).where(Market.id == market_id)
    market = (await db.execute(stmt)).scalar_one_or_none()
    if market is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy thị trường này.")
    return market


async def _ensure_code_free(
    db: AsyncSession,
    code: str,
    *,
    exclude_id: UUID | None = None,
) -> None:
    """The team has one market per code, paused ones included."""
    rows = (await db.execute(select(Market).where(Market.code == code))).scalars().all()
    taken = next((m for m in rows if m.id != exclude_id), None)
    if taken is None:
        return
    if taken.is_active:
        raise HTTPException(
            status_code=409,
            detail=f"Mã thị trường '{code}' đang được dùng.",
        )
    raise HTTPException(
        status_code=409,
        detail=f"Thị trường '{code}' đang tạm tắt. Hãy bấm Kích hoạt để dùng lại.",
    )


_SHARED_FIELD_LABELS = {"code": "mã", "name": "tên", "target_language": "ngôn ngữ đích"}


async def _log_market(
    db: AsyncSession, actor_id: UUID | None, event_type: str, message: str, code: str
) -> None:
    """Tell the log page who changed a shared market. The change is saved already and stays."""
    try:
        entry = await safe_record_event_log(
            db,
            level="info",
            event_type=event_type,
            message=message,
            actor_id=actor_id,
            metadata={"marketCode": code},
        )
        if entry is None:
            logger.warning("event=market_change_not_logged type=%s market=%s", event_type, code)
        else:
            await db.commit()
    except Exception as err:
        logger.warning(
            "event=market_change_not_logged type=%s market=%s error=%s", event_type, code, type(err).__name__
        )


async def _log_shared_changes(
    db: AsyncSession, actor_id: UUID | None, code: str, name: str, before: dict, after: dict
) -> None:
    title = f"[{code}] {name}"
    if "is_active" in after:
        event_type, verb = (
            ("market_enabled", "Kích hoạt") if after["is_active"] else ("market_disabled", "Tạm tắt")
        )
        await _log_market(db, actor_id, event_type, f"{verb} thị trường {title}.", code)
    edits = [
        f"{label} ({before[field]} thành {after[field]})"
        for field, label in _SHARED_FIELD_LABELS.items()
        if field in after
    ]
    if "lang_notes" in after:
        edits.append("ghi chú dịch")
    if edits:
        await _log_market(
            db, actor_id, "market_updated", f"Sửa thị trường {title}: {', '.join(edits)}.", code
        )


async def create_market(
    user_id: UUID,
    payload: CreateMarketRequest,
    db: AsyncSession,
) -> MarketResponse:
    await _ensure_code_free(db, payload.code)

    now = datetime.now(timezone.utc)
    market = Market(
        id=uuid4(),
        user_id=user_id,
        code=payload.code,
        name=payload.name.strip(),
        target_language=payload.target_language.strip(),
        chars_per_second=float(payload.chars_per_second),
        lang_notes=payload.lang_notes.strip(),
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
    created = f"Thêm thị trường [{market.code}] {market.name}."
    await _log_market(db, user_id, "market_created", created, market.code)
    # Leftovers of a deleted market must not hide the values just entered.
    machine_settings.clear_market_settings(market.code)
    _save_on_this_machine(
        market,
        tts_voice_male=payload.tts_voice_male.strip() or None,
        tts_voice_female=payload.tts_voice_female.strip() or None,
    )
    return serialize_market(market)


async def update_market(
    market_id: UUID,
    payload: UpdateMarketRequest,
    db: AsyncSession,
    *,
    actor_id: UUID | None = None,
) -> MarketResponse:
    market = await _find_market(market_id, db)

    for gender, voice in (("male", payload.vina_voice_male), ("female", payload.vina_voice_female)):
        if voice and not tts_vina.is_voice(voice, gender):
            raise HTTPException(status_code=422, detail="Giọng vina-tts này không có trong danh sách.")

    old_code = market.code
    new_code = payload.code if payload.code is not None else old_code
    if new_code != old_code:
        await _ensure_code_free(db, new_code, exclude_id=market.id)

    shared = {
        "code": new_code,
        "name": payload.name.strip() if payload.name is not None else None,
        "target_language": payload.target_language.strip() if payload.target_language is not None else None,
        "lang_notes": payload.lang_notes.strip() if payload.lang_notes is not None else None,
        "is_active": bool(payload.is_active) if payload.is_active is not None else None,
    }
    # The form sends every field; only a real change may touch `updated_at`.
    shared_changed = {k: v for k, v in shared.items() if v is not None and v != getattr(market, k)}
    if shared_changed:
        before = {name: getattr(market, name) for name in shared_changed}
        for name, value in shared_changed.items():
            setattr(market, name, value)
        market.updated_at = datetime.now(timezone.utc)
        try:
            await db.commit()
        except IntegrityError as err:
            await db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Mã thị trường bị trùng lặp.",
            ) from err
        await _log_shared_changes(db, actor_id, market.code, market.name, before, shared_changed)
    if new_code != old_code:
        machine_settings.copy_market_settings(old_code, new_code)

    climax_config = None
    if payload.tts_climax_config is not None:
        from backend.app.modules.speakers import climax_voice

        current = climax_voice.normalize_climax_config(with_machine_settings(market).tts_climax_config)
        incoming = dict(payload.tts_climax_config)
        # Reference samples are managed by the voice-sample endpoints, never by this PATCH.
        incoming.pop("refAudio", None)
        climax_config = climax_voice.normalize_climax_config({**current, **incoming})
        climax_config["refAudio"] = current["refAudio"]
        if not isinstance(incoming.get("refText"), dict):
            climax_config["refText"] = current["refText"]

    texts = {
        name: value.strip() if value is not None else None
        for name, value in (
            ("tts_voice_male", payload.tts_voice_male),
            ("tts_voice_female", payload.tts_voice_female),
            ("vina_voice_male", payload.vina_voice_male),
            ("vina_voice_female", payload.vina_voice_female),
            ("tts_ref_text_male", payload.tts_ref_text_male),
            ("tts_ref_text_female", payload.tts_ref_text_female),
        )
    }
    _save_form_changes(
        market,
        chars_per_second=payload.chars_per_second,
        tts_speaking_rate=payload.tts_speaking_rate,
        tts_climax_config=climax_config,
        **texts,
    )
    return serialize_market(market)


async def delete_market(
    market_id: UUID,
    db: AsyncSession,
    *,
    actor_id: UUID | None = None,
) -> DeleteMarketResponse:
    market = await _find_market(market_id, db)
    code, name = market.code, market.name
    await db.delete(market)
    await db.commit()
    await _log_market(db, actor_id, "market_deleted", f"Xóa thị trường [{code}] {name}.", code)
    try:
        machine_settings.clear_market_settings(code)
        for gender in ("male", "female"):
            _delete_unused_voice_file(market_id, gender)
    except Exception as err:
        # The market is already gone; a leftover file is harmless.
        logger.warning("event=market_voice_cleanup_failed market=%s error=%s", market_id, type(err).__name__)
    return DeleteMarketResponse(deleted=True, market_id=market_id)


async def upload_market_voice_sample(
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    raw_bytes: bytes,
    filename: str,
    ref_text: str | None,
    db: AsyncSession,
    *,
    variant: str | None = None,
) -> MarketResponse:
    market = await _find_market(market_id, db)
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

        cfg = climax_voice.normalize_climax_config(with_machine_settings(market).tts_climax_config)
        cfg["refAudio"][gender] = meta.relative_path
        if ref_text is not None:
            cfg["refText"][gender] = ref_text.strip()
        _save_on_this_machine(market, tts_climax_config=cfg)
    else:
        _save_on_this_machine(
            market,
            **{
                f"tts_ref_audio_{gender}": meta.relative_path,
                f"tts_ref_text_{gender}": ref_text.strip() if ref_text is not None else None,
            },
        )
    return serialize_market(market)


async def get_market_voice_sample_path(
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    db: AsyncSession,
    *,
    variant: str | None = None,
):
    market = with_machine_settings(await _find_market(market_id, db))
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
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    db: AsyncSession,
    *,
    variant: str | None = None,
) -> MarketResponse:
    market = await _find_market(market_id, db)
    if variant == "climax":
        from backend.app.modules.speakers import climax_voice

        cfg = climax_voice.normalize_climax_config(with_machine_settings(market).tts_climax_config)
        cfg["refAudio"][gender] = ""
        cfg["refText"][gender] = ""
        _save_on_this_machine(market, tts_climax_config=cfg)
        _delete_unused_voice_file(market.id, f"{gender}_climax")
        return serialize_market(market)
    _save_on_this_machine(market, **{f"tts_ref_audio_{gender}": "", f"tts_ref_text_{gender}": ""})
    _delete_unused_voice_file(market.id, gender)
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
    market_id: UUID,
    gender: tts_engines.VoiceGender,
    *,
    lang: str,
    voice_id: str,
    sync_cps: bool,
    db: AsyncSession,
) -> MarketResponse:
    from backend.app.modules.tts import voice_catalog

    market = await _find_market(market_id, db)
    voice = voice_catalog.get_catalog_voice(lang, voice_id)
    if voice is None or not voice.wav_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy giọng mẫu trong thư viện.")

    # Keep the library path: the library ships with the code, so every machine can resolve
    # it. A copy under the local data folder would exist on this machine only.
    sync_rate = sync_cps and voice.cps is not None and 0 < voice.cps <= 50
    _save_on_this_machine(
        market,
        chars_per_second=round(float(voice.cps), 1) if sync_rate else None,
        **{f"tts_ref_audio_{gender}": voice.relative_path, f"tts_ref_text_{gender}": voice.ref_text},
    )
    return serialize_market(market)
