"""Environment value parsers for backend settings (re-exported by config)."""

from backend.app.core.config_defaults import (
    DEFAULT_JWT_LEEWAY_SECONDS,
    MIN_JWT_LEEWAY_SECONDS,
    MAX_JWT_LEEWAY_SECONDS,
    DEFAULT_WORKER_HTTPX_LOG_LEVEL,
    ALLOWED_LOG_LEVELS,
    DEFAULT_ASR_PROVIDER,
    ALLOWED_ASR_PROVIDERS,
)


def parse_cors_origins(raw_origins: str) -> list[str]:
    """Parse comma-separated CORS_ORIGINS environment variable."""
    if not raw_origins:
        return []
    return [origin.strip() for origin in raw_origins.split(",") if origin.strip()]


def parse_jwt_leeway_seconds(raw_value: str | None) -> int:
    """Parse and validate JWT clock skew leeway seconds within [0, 60]."""
    text = str(DEFAULT_JWT_LEEWAY_SECONDS) if raw_value is None else raw_value.strip()
    if not text:
        text = str(DEFAULT_JWT_LEEWAY_SECONDS)
    try:
        value = int(text)
    except ValueError as err:
        raise ValueError(
            "JWT_LEEWAY_SECONDS phải là số nguyên trong khoảng 0 đến 60 giây."
        ) from err
    if value < MIN_JWT_LEEWAY_SECONDS or value > MAX_JWT_LEEWAY_SECONDS:
        raise ValueError(
            "JWT_LEEWAY_SECONDS phải nằm trong khoảng 0 đến 60 giây."
        )
    return value


def parse_worker_httpx_log_level(raw_value: str | None) -> str:
    """Parse and validate WORKER_HTTPX_LOG_LEVEL against standard Python log levels."""
    if raw_value is None:
        return DEFAULT_WORKER_HTTPX_LOG_LEVEL
    if not isinstance(raw_value, str):
        raise ValueError(
            "WORKER_HTTPX_LOG_LEVEL phải thuộc một trong các mức DEBUG, INFO, WARNING, ERROR, CRITICAL."
        )
    cleaned = raw_value.strip().upper()
    if not cleaned:
        return DEFAULT_WORKER_HTTPX_LOG_LEVEL
    if cleaned not in ALLOWED_LOG_LEVELS:
        raise ValueError(
            "WORKER_HTTPX_LOG_LEVEL phải thuộc một trong các mức DEBUG, INFO, WARNING, ERROR, CRITICAL."
        )
    return cleaned


def parse_asr_provider(raw_value: str | None) -> str:
    """Parse and validate ASR_PROVIDER against supported Step 1 extraction backends."""
    if raw_value is None:
        return DEFAULT_ASR_PROVIDER
    if not isinstance(raw_value, str):
        raise ValueError(
            "ASR_PROVIDER phải thuộc một trong các giá trị faster_whisper, groq, hardsub_ocr hoặc hybrid_ocr."
        )
    cleaned = raw_value.strip().lower()
    if not cleaned:
        return DEFAULT_ASR_PROVIDER
    if cleaned not in ALLOWED_ASR_PROVIDERS:
        raise ValueError(
            "ASR_PROVIDER phải thuộc một trong các giá trị faster_whisper, groq, hardsub_ocr hoặc hybrid_ocr."
        )
    return cleaned


def parse_bool_env(raw_value: str | None, *, default: bool) -> bool:
    """Parse boolean environment variable values safely."""
    if raw_value is None:
        return default
    cleaned = raw_value.strip().lower()
    if not cleaned:
        return default
    if cleaned in {"1", "true", "yes", "on"}:
        return True
    if cleaned in {"0", "false", "no", "off"}:
        return False
    return default
