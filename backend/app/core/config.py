import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlparse
from dotenv import load_dotenv
from sqlalchemy.engine import make_url

from backend.app.core.config_defaults import (
    DEFAULT_DEV_CORS_ORIGINS, DEFAULT_LOCAL_DATABASE_URL, DEFAULT_RENDER_VIDEO_ENCODER,
    ALLOWED_RENDER_VIDEO_ENCODERS, DEFAULT_RENDER_NVENC_PRESET,
    ALLOWED_RENDER_NVENC_PRESETS, DEFAULT_JWT_LEEWAY_SECONDS, MIN_JWT_LEEWAY_SECONDS,
    MAX_JWT_LEEWAY_SECONDS, DEFAULT_WORKER_HTTPX_LOG_LEVEL, ALLOWED_LOG_LEVELS,
    DEFAULT_ASR_PROVIDER, ALLOWED_ASR_PROVIDERS, DEFAULT_HARDSUB_OCR_FPS,
    DEFAULT_HARDSUB_OCR_ROI_BOTTOM_PCT, DEFAULT_HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT,
    DEFAULT_HARDSUB_OCR_MAX_WIDTH, DEFAULT_HARDSUB_OCR_DIFF_THRESHOLD,
    DEFAULT_HARDSUB_OCR_MIN_CONFIDENCE, DEFAULT_FASTER_WHISPER_MODEL,
    DEFAULT_FASTER_WHISPER_DEVICE, ALLOWED_FASTER_WHISPER_DEVICES,
    DEFAULT_FASTER_WHISPER_COMPUTE_TYPE, ALLOWED_FASTER_WHISPER_COMPUTE_TYPES,
    DEFAULT_FASTER_WHISPER_CPU_THREADS, DEFAULT_FASTER_WHISPER_NUM_WORKERS,
    DEFAULT_FASTER_WHISPER_BEAM_SIZE, DEFAULT_FASTER_WHISPER_VAD_FILTER,
    DEFAULT_FASTER_WHISPER_VAD_THRESHOLD, DEFAULT_FASTER_WHISPER_VAD_MIN_SPEECH_MS,
    DEFAULT_FASTER_WHISPER_VAD_MIN_SILENCE_MS, DEFAULT_FASTER_WHISPER_VAD_SPEECH_PAD_MS,
    DEFAULT_FASTER_WHISPER_WORD_TIMESTAMPS,
    DEFAULT_FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT,
    DEFAULT_FASTER_WHISPER_NO_SPEECH_THRESHOLD,
    DEFAULT_FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD,
    DEFAULT_FASTER_WHISPER_PAUSE_SPLIT_SEC,
    DEFAULT_FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS, DEFAULT_ASR_CHUNK_CONCURRENCY,
    DEFAULT_CLAUDE_TRANSLATION_MODEL, DEFAULT_CLAUDE_INPUT_COST_PER_MTOK,
    DEFAULT_CLAUDE_OUTPUT_COST_PER_MTOK, DEFAULT_CLAUDE_TRANSLATION_CONCURRENCY,
    DEFAULT_TRANSLATION_PROVIDER_CHAIN, DEFAULT_OPENAI_TRANSLATION_MODEL,
    DEFAULT_OPENAI_INPUT_COST_PER_MTOK, DEFAULT_OPENAI_OUTPUT_COST_PER_MTOK,
    DEFAULT_GEMINI_TRANSLATION_MODEL, DEFAULT_GEMINI_TRANSLATION_INPUT_COST_PER_MTOK,
    DEFAULT_GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK,
    DEFAULT_GLOSSARY_MAX_TERMS_PER_PROMPT, DEFAULT_DISK_CLEANER_ENABLED,
    DEFAULT_DISK_CLEANER_INTERVAL_MINUTES, DEFAULT_DISK_CLEANER_RETENTION_HOURS,
    DEFAULT_DISK_CLEANER_TRASH_RETENTION_HOURS,
    DEFAULT_DISK_CLEANER_MAX_INTERMEDIATE_GB, DEFAULT_OMNIVOICE_MODEL_ID,
    DEFAULT_OMNIVOICE_DEVICE, DEFAULT_OMNIVOICE_TIMEOUT_SECONDS,
    DEFAULT_OMNIVOICE_BATCH_SIZE, DEFAULT_OMNIVOICE_NUM_STEP, DEFAULT_GEMINI_TTS_MODEL,
    DEFAULT_GEMINI_TTS_CONCURRENCY, DEFAULT_GEMINI_TTS_TIMEOUT_SECONDS,
    DEFAULT_GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK,
    DEFAULT_GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK,
    DEFAULT_GEMINI_TTS_PRO_INPUT_COST_PER_MTOK,
    DEFAULT_GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK, DEFAULT_DB_POOL_SIZE,
    DEFAULT_DB_MAX_OVERFLOW, DEFAULT_WORKER_DB_POOL_SIZE,
    DEFAULT_WORKER_DB_MAX_OVERFLOW, DEFAULT_DB_POOL_RECYCLE_SEC,
    DEFAULT_LOCAL_STATE_MODE, ALLOWED_LOCAL_STATE_MODES, DEFAULT_LOCAL_SSE_PUSH_URL,
    DEFAULT_MAX_CONCURRENT_RENDER_JOBS, DEFAULT_WORKER_PROCESSES,
)
from backend.app.core.config_parsers import (
    parse_cors_origins, parse_jwt_leeway_seconds, parse_worker_httpx_log_level,
    parse_asr_provider, parse_bool_env,
)

# Public names, including the defaults and parsers re-exported from
# config_defaults / config_parsers so `config.DEFAULT_X` / `config.parse_x` keep working.
__all__ = [
    "ROOT_DIR", "ENV_PATH", "DEFAULT_DEV_CORS_ORIGINS", "DEFAULT_LOCAL_DATABASE_URL",
    "DEFAULT_RENDER_VIDEO_ENCODER", "ALLOWED_RENDER_VIDEO_ENCODERS",
    "DEFAULT_RENDER_NVENC_PRESET", "ALLOWED_RENDER_NVENC_PRESETS",
    "DEFAULT_JWT_LEEWAY_SECONDS", "MIN_JWT_LEEWAY_SECONDS", "MAX_JWT_LEEWAY_SECONDS",
    "DEFAULT_WORKER_HTTPX_LOG_LEVEL", "ALLOWED_LOG_LEVELS", "DEFAULT_ASR_PROVIDER",
    "ALLOWED_ASR_PROVIDERS", "DEFAULT_HARDSUB_OCR_FPS",
    "DEFAULT_HARDSUB_OCR_ROI_BOTTOM_PCT", "DEFAULT_HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT",
    "DEFAULT_HARDSUB_OCR_MAX_WIDTH", "DEFAULT_HARDSUB_OCR_DIFF_THRESHOLD",
    "DEFAULT_HARDSUB_OCR_MIN_CONFIDENCE", "DEFAULT_FASTER_WHISPER_MODEL",
    "DEFAULT_FASTER_WHISPER_DEVICE", "ALLOWED_FASTER_WHISPER_DEVICES",
    "DEFAULT_FASTER_WHISPER_COMPUTE_TYPE", "ALLOWED_FASTER_WHISPER_COMPUTE_TYPES",
    "DEFAULT_FASTER_WHISPER_CPU_THREADS", "DEFAULT_FASTER_WHISPER_NUM_WORKERS",
    "DEFAULT_FASTER_WHISPER_BEAM_SIZE", "DEFAULT_FASTER_WHISPER_VAD_FILTER",
    "DEFAULT_FASTER_WHISPER_VAD_THRESHOLD", "DEFAULT_FASTER_WHISPER_VAD_MIN_SPEECH_MS",
    "DEFAULT_FASTER_WHISPER_VAD_MIN_SILENCE_MS",
    "DEFAULT_FASTER_WHISPER_VAD_SPEECH_PAD_MS",
    "DEFAULT_FASTER_WHISPER_WORD_TIMESTAMPS",
    "DEFAULT_FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT",
    "DEFAULT_FASTER_WHISPER_NO_SPEECH_THRESHOLD",
    "DEFAULT_FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD",
    "DEFAULT_FASTER_WHISPER_PAUSE_SPLIT_SEC",
    "DEFAULT_FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS", "DEFAULT_ASR_CHUNK_CONCURRENCY",
    "DEFAULT_CLAUDE_TRANSLATION_MODEL", "DEFAULT_CLAUDE_INPUT_COST_PER_MTOK",
    "DEFAULT_CLAUDE_OUTPUT_COST_PER_MTOK", "DEFAULT_CLAUDE_TRANSLATION_CONCURRENCY",
    "DEFAULT_TRANSLATION_PROVIDER_CHAIN", "DEFAULT_OPENAI_TRANSLATION_MODEL",
    "DEFAULT_OPENAI_INPUT_COST_PER_MTOK", "DEFAULT_OPENAI_OUTPUT_COST_PER_MTOK",
    "DEFAULT_GEMINI_TRANSLATION_MODEL",
    "DEFAULT_GEMINI_TRANSLATION_INPUT_COST_PER_MTOK",
    "DEFAULT_GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK",
    "DEFAULT_GLOSSARY_MAX_TERMS_PER_PROMPT", "DEFAULT_DISK_CLEANER_ENABLED",
    "DEFAULT_DISK_CLEANER_INTERVAL_MINUTES", "DEFAULT_DISK_CLEANER_RETENTION_HOURS",
    "DEFAULT_DISK_CLEANER_TRASH_RETENTION_HOURS",
    "DEFAULT_DISK_CLEANER_MAX_INTERMEDIATE_GB", "DEFAULT_OMNIVOICE_MODEL_ID",
    "DEFAULT_OMNIVOICE_DEVICE", "DEFAULT_OMNIVOICE_TIMEOUT_SECONDS",
    "DEFAULT_OMNIVOICE_BATCH_SIZE", "DEFAULT_OMNIVOICE_NUM_STEP",
    "DEFAULT_GEMINI_TTS_MODEL", "DEFAULT_GEMINI_TTS_CONCURRENCY",
    "DEFAULT_GEMINI_TTS_TIMEOUT_SECONDS",
    "DEFAULT_GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK",
    "DEFAULT_GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK",
    "DEFAULT_GEMINI_TTS_PRO_INPUT_COST_PER_MTOK",
    "DEFAULT_GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK", "DEFAULT_DB_POOL_SIZE",
    "DEFAULT_DB_MAX_OVERFLOW", "DEFAULT_WORKER_DB_POOL_SIZE",
    "DEFAULT_WORKER_DB_MAX_OVERFLOW", "DEFAULT_DB_POOL_RECYCLE_SEC",
    "DEFAULT_LOCAL_STATE_MODE", "ALLOWED_LOCAL_STATE_MODES",
    "DEFAULT_LOCAL_SSE_PUSH_URL", "DEFAULT_MAX_CONCURRENT_RENDER_JOBS",
    "DEFAULT_WORKER_PROCESSES", "DEFAULT_MEDIA_DATA_DIR", "DEFAULT_MEDIA_WORKSPACE_DIR",
    "DEFAULT_VOICES_CATALOG_DIR", "DEFAULT_FFMPEG_DIR", "parse_cors_origins",
    "parse_jwt_leeway_seconds", "parse_worker_httpx_log_level", "parse_asr_provider",
    "parse_bool_env", "Settings", "validate_runtime_settings",
    "validate_phase3_runtime_settings", "settings", "is_test_runtime",
]

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
ENV_PATH = ROOT_DIR / ".env"

if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH)

DEFAULT_MEDIA_WORKSPACE_DIR = str(
    Path(tempfile.gettempdir()) / "nozvi-studio" / "workspace"
)
DEFAULT_MEDIA_DATA_DIR = str(ROOT_DIR / "data")
DEFAULT_VOICES_CATALOG_DIR = str(ROOT_DIR / "voices")
DEFAULT_FFMPEG_DIR = str(ROOT_DIR / "tools" / "ffmpeg")


class Settings:
    PROJECT_NAME: str = "NOZVI Studio Backend"
    API_V1_STR: str = "/api/v1"

    def __init__(self) -> None:
        self._load_app_and_auth()
        self._load_database()
        self._load_http_and_media_paths()
        self._load_drive_and_worker()
        self._load_asr()
        self._load_translation()
        self._load_disk_cleaner()
        self._load_omnivoice_tts()
        self._load_gemini_tts()
        self._load_vina_tts()
        self._load_render_sidecars()

    def _load_app_and_auth(self) -> None:
        self.APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower() or "development"
        self.YOUTUBE_API_KEY: str = os.getenv("YOUTUBE_API_KEY", "").strip()
        self.GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
        self.SUPABASE_URL: str = (
            os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL", "")
        ).strip().rstrip("/")
        self.SUPABASE_JWT_SECRET: str = os.getenv("SUPABASE_JWT_SECRET", "").strip()
        self.JWT_LEEWAY_SECONDS: int = parse_jwt_leeway_seconds(
            os.getenv("JWT_LEEWAY_SECONDS")
        )

    def _load_database(self) -> None:
        raw_database_url = os.getenv("DATABASE_URL")
        self._database_url_explicit: bool = raw_database_url is not None
        self.DATABASE_URL: str = (
            raw_database_url.strip()
            if raw_database_url is not None
            else DEFAULT_LOCAL_DATABASE_URL
        )
        self.DB_POOL_SIZE: int = int(
            os.getenv("DB_POOL_SIZE", str(DEFAULT_DB_POOL_SIZE))
        )
        self.DB_MAX_OVERFLOW: int = int(
            os.getenv("DB_MAX_OVERFLOW", str(DEFAULT_DB_MAX_OVERFLOW))
        )
        self.WORKER_DB_POOL_SIZE: int = int(
            os.getenv("WORKER_DB_POOL_SIZE", str(DEFAULT_WORKER_DB_POOL_SIZE))
        )
        self.WORKER_DB_MAX_OVERFLOW: int = int(
            os.getenv("WORKER_DB_MAX_OVERFLOW", str(DEFAULT_WORKER_DB_MAX_OVERFLOW))
        )
        self.DB_POOL_RECYCLE_SEC: int = int(
            os.getenv("DB_POOL_RECYCLE_SEC", str(DEFAULT_DB_POOL_RECYCLE_SEC))
        )
        raw_local_mode = (
            os.getenv("LOCAL_STATE_MODE", DEFAULT_LOCAL_STATE_MODE).strip().lower()
            or DEFAULT_LOCAL_STATE_MODE
        )
        self.LOCAL_STATE_MODE: str = (
            raw_local_mode
            if raw_local_mode in ALLOWED_LOCAL_STATE_MODES
            else DEFAULT_LOCAL_STATE_MODE
        )
        self.LOCAL_SSE_PUSH_URL: str = (
            os.getenv("LOCAL_SSE_PUSH_URL", DEFAULT_LOCAL_SSE_PUSH_URL).strip()
            or DEFAULT_LOCAL_SSE_PUSH_URL
        )
        env_enc_key = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
        self.LOCAL_SSE_PUSH_TOKEN: str = (
            os.getenv("LOCAL_SSE_PUSH_TOKEN", "").strip()
            or (env_enc_key[:32] if env_enc_key else "nozvi-local-sse")
        )

    def _load_http_and_media_paths(self) -> None:
        self.CORS_ORIGINS_RAW: str = os.getenv("CORS_ORIGINS", "").strip()
        if self.CORS_ORIGINS_RAW:
            self.CORS_ORIGINS: list[str] = parse_cors_origins(self.CORS_ORIGINS_RAW)
        elif self.APP_ENV == "production":
            self.CORS_ORIGINS = []
        else:
            self.CORS_ORIGINS = list(DEFAULT_DEV_CORS_ORIGINS)
        self.MEDIA_WORKSPACE_DIR: str = (
            os.getenv("MEDIA_WORKSPACE_DIR", "").strip() or DEFAULT_MEDIA_WORKSPACE_DIR
        )
        raw_data_dir = os.getenv("MEDIA_DATA_DIR", "").strip()
        if raw_data_dir:
            data_path = Path(raw_data_dir)
            if not data_path.is_absolute():
                data_path = ROOT_DIR / data_path
            self.MEDIA_DATA_DIR: str = str(data_path.resolve())
        else:
            self.MEDIA_DATA_DIR = DEFAULT_MEDIA_DATA_DIR
        raw_voices_dir = os.getenv("VOICES_CATALOG_DIR", "").strip()
        if raw_voices_dir:
            voices_path = Path(raw_voices_dir)
            if not voices_path.is_absolute():
                voices_path = ROOT_DIR / voices_path
            self.VOICES_CATALOG_DIR: str = str(voices_path.resolve())
        else:
            self.VOICES_CATALOG_DIR = DEFAULT_VOICES_CATALOG_DIR
        self.FFMPEG_DIR: str = DEFAULT_FFMPEG_DIR
        self.FFMPEG_PATH: str = os.getenv("FFMPEG_PATH", "").strip()
        self.FFPROBE_PATH: str = os.getenv("FFPROBE_PATH", "").strip()
        raw_render_encoder = (
            os.getenv("RENDER_VIDEO_ENCODER", DEFAULT_RENDER_VIDEO_ENCODER)
            .strip()
            .lower()
        )
        self.RENDER_VIDEO_ENCODER: str = (
            raw_render_encoder
            if raw_render_encoder in ALLOWED_RENDER_VIDEO_ENCODERS
            else DEFAULT_RENDER_VIDEO_ENCODER
        )
        raw_nvenc_preset = (
            os.getenv("RENDER_NVENC_PRESET", DEFAULT_RENDER_NVENC_PRESET)
            .strip()
            .lower()
        )
        self.RENDER_NVENC_PRESET: str = (
            raw_nvenc_preset
            if raw_nvenc_preset in ALLOWED_RENDER_NVENC_PRESETS
            else DEFAULT_RENDER_NVENC_PRESET
        )
        self.FORWARDED_ALLOW_IPS: str = (
            os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1,::1").strip()
            or "127.0.0.1,::1"
        )

    def _load_drive_and_worker(self) -> None:
        # Phase 3: Google Drive OAuth (Option B) & Worker/TUS Tuning
        self.GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.GOOGLE_OAUTH_REDIRECT_URI: str = os.getenv(
            "GOOGLE_OAUTH_REDIRECT_URI",
            "http://localhost:8000/api/v1/drive/oauth/callback",
        ).strip()
        self.TOKEN_ENCRYPTION_KEY: str = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
        self.MAX_CONCURRENT_DRIVE_DOWNLOADS: int = int(
            os.getenv("MAX_CONCURRENT_DRIVE_DOWNLOADS", "1")
        )
        self.DRIVE_DOWNLOAD_PARALLEL_STREAMS: int = int(
            os.getenv("DRIVE_DOWNLOAD_PARALLEL_STREAMS", "4")
        )
        self.MAX_CONCURRENT_MEDIA_JOBS: int = int(
            os.getenv("MAX_CONCURRENT_MEDIA_JOBS", "2")
        )
        self.MAX_CONCURRENT_RENDER_JOBS: int = int(
            os.getenv(
                "MAX_CONCURRENT_RENDER_JOBS",
                str(DEFAULT_MAX_CONCURRENT_RENDER_JOBS),
            )
        )
        self.WORKER_PROCESSES: int = int(
            os.getenv("WORKER_PROCESSES", str(DEFAULT_WORKER_PROCESSES))
        )
        self.MAX_CONCURRENT_WHISPER_CALLS: int = int(
            os.getenv("MAX_CONCURRENT_WHISPER_CALLS", "3")
        )
        self.MAX_UPLOAD_FILE_SIZE_GB: int = int(
            os.getenv("MAX_UPLOAD_FILE_SIZE_GB", "15")
        )
        self.MIN_FREE_DISK_GB: int = int(os.getenv("MIN_FREE_DISK_GB", "0"))
        self.TUS_UPLOAD_TTL_HOURS: int = int(os.getenv("TUS_UPLOAD_TTL_HOURS", "6"))
        self.WORKER_HEARTBEAT_SEC: int = int(os.getenv("WORKER_HEARTBEAT_SEC", "30"))
        self.WORKER_LEASE_TIMEOUT_SEC: int = int(
            os.getenv("WORKER_LEASE_TIMEOUT_SEC", "90")
        )
        self.FFPROBE_TIMEOUT_SEC: int = int(os.getenv("FFPROBE_TIMEOUT_SEC", "60"))
        self.FFMPEG_EXTRACT_TIMEOUT_SEC: int = int(
            os.getenv("FFMPEG_EXTRACT_TIMEOUT_SEC", "1800")
        )
        self.WORKER_HTTPX_LOG_LEVEL: str = parse_worker_httpx_log_level(
            os.getenv("WORKER_HTTPX_LOG_LEVEL")
        )

    def _load_asr(self) -> None:
        # ASR / Hardsub OCR Provider Selection (TransVoice Step 1)
        self.ASR_PROVIDER: str = parse_asr_provider(os.getenv("ASR_PROVIDER"))
        self.HARDSUB_OCR_FPS: float = float(
            os.getenv("HARDSUB_OCR_FPS", str(DEFAULT_HARDSUB_OCR_FPS))
        )
        self.HARDSUB_OCR_ROI_BOTTOM_PCT: float = float(
            os.getenv(
                "HARDSUB_OCR_ROI_BOTTOM_PCT",
                str(DEFAULT_HARDSUB_OCR_ROI_BOTTOM_PCT),
            )
        )
        self.HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT: float = float(
            os.getenv(
                "HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT",
                str(DEFAULT_HARDSUB_OCR_ROI_MARGIN_BOTTOM_PCT),
            )
        )
        self.HARDSUB_OCR_MAX_WIDTH: int = int(
            os.getenv("HARDSUB_OCR_MAX_WIDTH", str(DEFAULT_HARDSUB_OCR_MAX_WIDTH))
        )
        self.HARDSUB_OCR_DIFF_THRESHOLD: float = float(
            os.getenv(
                "HARDSUB_OCR_DIFF_THRESHOLD",
                str(DEFAULT_HARDSUB_OCR_DIFF_THRESHOLD),
            )
        )
        self.HARDSUB_OCR_MIN_CONFIDENCE: float = float(
            os.getenv(
                "HARDSUB_OCR_MIN_CONFIDENCE",
                str(DEFAULT_HARDSUB_OCR_MIN_CONFIDENCE),
            )
        )
        self.FASTER_WHISPER_MODEL: str = (
            os.getenv("FASTER_WHISPER_MODEL", DEFAULT_FASTER_WHISPER_MODEL).strip()
            or DEFAULT_FASTER_WHISPER_MODEL
        )
        self.FASTER_WHISPER_DEVICE: str = (
            os.getenv("FASTER_WHISPER_DEVICE", DEFAULT_FASTER_WHISPER_DEVICE)
            .strip()
            .lower()
            or DEFAULT_FASTER_WHISPER_DEVICE
        )
        self.FASTER_WHISPER_COMPUTE_TYPE: str = (
            os.getenv(
                "FASTER_WHISPER_COMPUTE_TYPE",
                DEFAULT_FASTER_WHISPER_COMPUTE_TYPE,
            )
            .strip()
            .lower()
            or DEFAULT_FASTER_WHISPER_COMPUTE_TYPE
        )
        self.FASTER_WHISPER_CPU_THREADS: int = int(
            os.getenv(
                "FASTER_WHISPER_CPU_THREADS",
                str(DEFAULT_FASTER_WHISPER_CPU_THREADS),
            )
        )
        self.FASTER_WHISPER_NUM_WORKERS: int = int(
            os.getenv(
                "FASTER_WHISPER_NUM_WORKERS",
                str(DEFAULT_FASTER_WHISPER_NUM_WORKERS),
            )
        )
        self.FASTER_WHISPER_BEAM_SIZE: int = int(
            os.getenv(
                "FASTER_WHISPER_BEAM_SIZE",
                str(DEFAULT_FASTER_WHISPER_BEAM_SIZE),
            )
        )
        self.FASTER_WHISPER_VAD_FILTER: bool = parse_bool_env(
            os.getenv("FASTER_WHISPER_VAD_FILTER"),
            default=DEFAULT_FASTER_WHISPER_VAD_FILTER,
        )
        self.FASTER_WHISPER_VAD_THRESHOLD: float = float(
            os.getenv(
                "FASTER_WHISPER_VAD_THRESHOLD",
                str(DEFAULT_FASTER_WHISPER_VAD_THRESHOLD),
            )
        )
        self.FASTER_WHISPER_VAD_MIN_SPEECH_MS: int = int(
            os.getenv(
                "FASTER_WHISPER_VAD_MIN_SPEECH_MS",
                str(DEFAULT_FASTER_WHISPER_VAD_MIN_SPEECH_MS),
            )
        )
        self.FASTER_WHISPER_VAD_MIN_SILENCE_MS: int = int(
            os.getenv(
                "FASTER_WHISPER_VAD_MIN_SILENCE_MS",
                str(DEFAULT_FASTER_WHISPER_VAD_MIN_SILENCE_MS),
            )
        )
        self.FASTER_WHISPER_VAD_SPEECH_PAD_MS: int = int(
            os.getenv(
                "FASTER_WHISPER_VAD_SPEECH_PAD_MS",
                str(DEFAULT_FASTER_WHISPER_VAD_SPEECH_PAD_MS),
            )
        )
        self.FASTER_WHISPER_WORD_TIMESTAMPS: bool = parse_bool_env(
            os.getenv("FASTER_WHISPER_WORD_TIMESTAMPS"),
            default=DEFAULT_FASTER_WHISPER_WORD_TIMESTAMPS,
        )
        self.FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT: bool = parse_bool_env(
            os.getenv("FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT"),
            default=DEFAULT_FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT,
        )
        self.FASTER_WHISPER_NO_SPEECH_THRESHOLD: float = float(
            os.getenv(
                "FASTER_WHISPER_NO_SPEECH_THRESHOLD",
                str(DEFAULT_FASTER_WHISPER_NO_SPEECH_THRESHOLD),
            )
        )
        self.FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD: float = float(
            os.getenv(
                "FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD",
                str(DEFAULT_FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD),
            )
        )
        self.FASTER_WHISPER_PAUSE_SPLIT_SEC: float = float(
            os.getenv(
                "FASTER_WHISPER_PAUSE_SPLIT_SEC",
                str(DEFAULT_FASTER_WHISPER_PAUSE_SPLIT_SEC),
            )
        )
        self.FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS: int = int(
            os.getenv(
                "FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS",
                str(DEFAULT_FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS),
            )
        )
        self.FASTER_WHISPER_INITIAL_PROMPT: str = os.getenv(
            "FASTER_WHISPER_INITIAL_PROMPT", ""
        ).strip()
        self.FASTER_WHISPER_DOWNLOAD_ROOT: str = os.getenv(
            "FASTER_WHISPER_DOWNLOAD_ROOT", ""
        ).strip()
        self.ASR_CHUNK_CONCURRENCY: int = int(
            os.getenv(
                "ASR_CHUNK_CONCURRENCY",
                str(DEFAULT_ASR_CHUNK_CONCURRENCY),
            )
        )

    def _load_translation(self) -> None:
        # Claude Translation model & pricing config
        self.ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
        self.CLAUDE_TRANSLATION_MODEL: str = (
            os.getenv("CLAUDE_TRANSLATION_MODEL")
            or os.getenv("TRANSLATION_MODEL")
            or DEFAULT_CLAUDE_TRANSLATION_MODEL
        ).strip() or DEFAULT_CLAUDE_TRANSLATION_MODEL
        self.CLAUDE_INPUT_COST_PER_MTOK: float = float(
            os.getenv(
                "CLAUDE_INPUT_COST_PER_MTOK",
                str(DEFAULT_CLAUDE_INPUT_COST_PER_MTOK),
            )
        )
        self.CLAUDE_OUTPUT_COST_PER_MTOK: float = float(
            os.getenv(
                "CLAUDE_OUTPUT_COST_PER_MTOK",
                str(DEFAULT_CLAUDE_OUTPUT_COST_PER_MTOK),
            )
        )
        self.CLAUDE_TRANSLATION_CONCURRENCY: int = max(
            1,
            min(
                8,
                int(
                    os.getenv(
                        "CLAUDE_TRANSLATION_CONCURRENCY",
                        str(DEFAULT_CLAUDE_TRANSLATION_CONCURRENCY),
                    )
                ),
            ),
        )

        # Step 2 multi-provider translation fallback (ordered, comma separated:
        # anthropic,openai,gemini). The admin config in market_global_config overrides it.
        self.TRANSLATION_PROVIDER_CHAIN: str = (
            os.getenv("TRANSLATION_PROVIDER_CHAIN", DEFAULT_TRANSLATION_PROVIDER_CHAIN).strip()
            or DEFAULT_TRANSLATION_PROVIDER_CHAIN
        )
        self.OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()
        self.OPENAI_TRANSLATION_MODEL: str = (
            os.getenv("OPENAI_TRANSLATION_MODEL", DEFAULT_OPENAI_TRANSLATION_MODEL).strip()
            or DEFAULT_OPENAI_TRANSLATION_MODEL
        )
        self.OPENAI_INPUT_COST_PER_MTOK: float = max(
            0.0, float(os.getenv("OPENAI_INPUT_COST_PER_MTOK", str(DEFAULT_OPENAI_INPUT_COST_PER_MTOK)))
        )
        self.OPENAI_OUTPUT_COST_PER_MTOK: float = max(
            0.0, float(os.getenv("OPENAI_OUTPUT_COST_PER_MTOK", str(DEFAULT_OPENAI_OUTPUT_COST_PER_MTOK)))
        )
        self.GEMINI_TRANSLATION_MODEL: str = (
            os.getenv("GEMINI_TRANSLATION_MODEL", DEFAULT_GEMINI_TRANSLATION_MODEL).strip()
            or DEFAULT_GEMINI_TRANSLATION_MODEL
        )
        self.GEMINI_TRANSLATION_INPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TRANSLATION_INPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TRANSLATION_INPUT_COST_PER_MTOK),
                )
            ),
        )
        self.GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TRANSLATION_OUTPUT_COST_PER_MTOK),
                )
            ),
        )
        self.GLOSSARY_MAX_TERMS_PER_PROMPT: int = max(
            0,
            int(os.getenv("GLOSSARY_MAX_TERMS_PER_PROMPT", str(DEFAULT_GLOSSARY_MAX_TERMS_PER_PROMPT))),
        )

    def _load_disk_cleaner(self) -> None:
        # Disk cleaner / trash for intermediate media artifacts under MEDIA_DATA_DIR
        self.DISK_CLEANER_ENABLED: bool = os.getenv(
            "DISK_CLEANER_ENABLED", "true" if DEFAULT_DISK_CLEANER_ENABLED else "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        self.DISK_CLEANER_INTERVAL_MINUTES: int = max(
            5,
            int(os.getenv("DISK_CLEANER_INTERVAL_MINUTES", str(DEFAULT_DISK_CLEANER_INTERVAL_MINUTES))),
        )
        self.DISK_CLEANER_RETENTION_HOURS: float = max(
            1.0,
            float(os.getenv("DISK_CLEANER_RETENTION_HOURS", str(DEFAULT_DISK_CLEANER_RETENTION_HOURS))),
        )
        self.DISK_CLEANER_TRASH_RETENTION_HOURS: float = max(
            1.0,
            float(
                os.getenv(
                    "DISK_CLEANER_TRASH_RETENTION_HOURS",
                    str(DEFAULT_DISK_CLEANER_TRASH_RETENTION_HOURS),
                )
            ),
        )
        self.DISK_CLEANER_MAX_INTERMEDIATE_GB: float = max(
            0.0,
            float(
                os.getenv(
                    "DISK_CLEANER_MAX_INTERMEDIATE_GB",
                    str(DEFAULT_DISK_CLEANER_MAX_INTERMEDIATE_GB),
                )
            ),
        )

    def _load_omnivoice_tts(self) -> None:
        # OmniVoice TTS (remote GPU server preferred; optional local worker fallback)
        self.OMNIVOICE_API_URL: str = (
            os.getenv("OMNIVOICE_API_URL", "").strip().rstrip("/")
        )
        self.OMNIVOICE_API_KEY: str = os.getenv("OMNIVOICE_API_KEY", "").strip()
        self.OMNIVOICE_MODEL_ID: str = (
            os.getenv("OMNIVOICE_MODEL_ID", DEFAULT_OMNIVOICE_MODEL_ID).strip()
            or DEFAULT_OMNIVOICE_MODEL_ID
        )
        self.OMNIVOICE_DEVICE: str = (
            os.getenv("OMNIVOICE_DEVICE", DEFAULT_OMNIVOICE_DEVICE).strip().lower()
            or DEFAULT_OMNIVOICE_DEVICE
        )
        self.OMNIVOICE_TIMEOUT_SECONDS: int = max(
            10,
            int(
                os.getenv(
                    "OMNIVOICE_TIMEOUT_SECONDS",
                    str(DEFAULT_OMNIVOICE_TIMEOUT_SECONDS),
                )
            ),
        )
        self.OMNIVOICE_BATCH_SIZE: int = max(
            1,
            min(
                32,
                int(
                    os.getenv(
                        "OMNIVOICE_BATCH_SIZE",
                        str(DEFAULT_OMNIVOICE_BATCH_SIZE),
                    )
                ),
            ),
        )
        self.OMNIVOICE_NUM_STEP: int = max(
            4,
            min(
                64,
                int(
                    os.getenv(
                        "OMNIVOICE_NUM_STEP",
                        str(DEFAULT_OMNIVOICE_NUM_STEP),
                    )
                ),
            ),
        )

    def _load_vina_tts(self) -> None:
        # vina-tts server that start-nozvi.bat opens on this machine
        self.VINA_TTS_API_URL: str = (
            os.getenv("VINA_TTS_API_URL", "").strip().rstrip("/") or "http://127.0.0.1:8088"
        )

    def _load_gemini_tts(self) -> None:
        # Gemini TTS API
        self.GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.GEMINI_TTS_MODEL: str = (
            os.getenv("GEMINI_TTS_MODEL", DEFAULT_GEMINI_TTS_MODEL).strip()
            or DEFAULT_GEMINI_TTS_MODEL
        )
        self.GEMINI_TTS_CONCURRENCY: int = max(
            1,
            min(
                10,
                int(
                    os.getenv(
                        "GEMINI_TTS_CONCURRENCY",
                        str(DEFAULT_GEMINI_TTS_CONCURRENCY),
                    )
                ),
            ),
        )
        self.GEMINI_TTS_TIMEOUT_SECONDS: int = max(
            10,
            int(
                os.getenv(
                    "GEMINI_TTS_TIMEOUT_SECONDS",
                    str(DEFAULT_GEMINI_TTS_TIMEOUT_SECONDS),
                )
            ),
        )
        self.GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TTS_FLASH_INPUT_COST_PER_MTOK),
                )
            ),
        )
        self.GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TTS_FLASH_OUTPUT_COST_PER_MTOK),
                )
            ),
        )
        self.GEMINI_TTS_PRO_INPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TTS_PRO_INPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TTS_PRO_INPUT_COST_PER_MTOK),
                )
            ),
        )
        self.GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK: float = max(
            0.0,
            float(
                os.getenv(
                    "GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK",
                    str(DEFAULT_GEMINI_TTS_PRO_OUTPUT_COST_PER_MTOK),
                )
            ),
        )

    def _load_render_sidecars(self) -> None:
        # Phase 3: Bundled Render Fonts & 3-Stem GPU Audio Separation Sidecar
        self.RENDER_FONTS_DIR: str = os.getenv("RENDER_FONTS_DIR", "").strip()
        self.AUDIO_SEP3_API_URL: str = os.getenv("AUDIO_SEP3_API_URL", "").strip().rstrip("/")
        self.AUDIO_SEP3_API_KEY: str = os.getenv("AUDIO_SEP3_API_KEY", "").strip()
        # Seconds a local sidecar job may go without progress before it is cancelled
        # (remote sidecars: total request timeout).
        self.AUDIO_SEP3_TIMEOUT_SECONDS: int = max(
            60,
            int(os.getenv("AUDIO_SEP3_TIMEOUT_SECONDS", "900")),
        )

        # Hardsub AI inpainting GPU sidecar (scripts/inpaint_server.py, default 127.0.0.1:8883)
        self.INPAINT_API_URL: str = os.getenv("INPAINT_API_URL", "").strip().rstrip("/")
        self.INPAINT_API_KEY: str = os.getenv("INPAINT_API_KEY", "").strip()
        self.INPAINT_TIMEOUT_SECONDS: int = max(
            60,
            int(os.getenv("INPAINT_TIMEOUT_SECONDS", "3600")),
        )

    def validate_runtime_settings(self, *, check_migration_port: bool = False) -> None:
        """Fail-fast validation for runtime/migration environment settings."""
        if not self.DATABASE_URL or (
            self.APP_ENV == "production" and not self._database_url_explicit
        ):
            raise ValueError("Thiếu cấu hình DATABASE_URL cho kết nối cơ sở dữ liệu.")

        try:
            parsed_url = make_url(self.DATABASE_URL)
        except Exception as err:
            raise ValueError("Định dạng DATABASE_URL không hợp lệ.") from err

        if check_migration_port and parsed_url.port == 6543:
            raise ValueError(
                "Alembic migration không hỗ trợ Transaction Pooler cổng 6543. "
                "Vui lòng sử dụng Session Pooler cổng 5432."
            )

        if self.APP_ENV == "production" and not self.SUPABASE_URL.startswith("https://"):
            raise ValueError(
                "SUPABASE_URL bắt buộc cấu hình giao thức HTTPS trong môi trường production."
            )

        if (
            not isinstance(self.JWT_LEEWAY_SECONDS, int)
            or isinstance(self.JWT_LEEWAY_SECONDS, bool)
            or self.JWT_LEEWAY_SECONDS < MIN_JWT_LEEWAY_SECONDS
            or self.JWT_LEEWAY_SECONDS > MAX_JWT_LEEWAY_SECONDS
        ):
            raise ValueError(
                "JWT_LEEWAY_SECONDS phải nằm trong khoảng 0 đến 60 giây."
            )
        if not (1 <= self.DB_POOL_SIZE <= 20):
            raise ValueError("DB_POOL_SIZE phải nằm trong khoảng 1 đến 20.")
        if not (0 <= self.DB_MAX_OVERFLOW <= 20):
            raise ValueError("DB_MAX_OVERFLOW phải nằm trong khoảng 0 đến 20.")
        if not (1 <= self.WORKER_DB_POOL_SIZE <= 20):
            raise ValueError("WORKER_DB_POOL_SIZE phải nằm trong khoảng 1 đến 20.")
        if not (0 <= self.WORKER_DB_MAX_OVERFLOW <= 20):
            raise ValueError("WORKER_DB_MAX_OVERFLOW phải nằm trong khoảng 0 đến 20.")
        if self.DB_POOL_RECYCLE_SEC < 30:
            raise ValueError("DB_POOL_RECYCLE_SEC tối thiểu là 30 giây.")

    def validate_phase3_runtime_settings(self) -> None:
        """Fail-fast validation for Phase 3 encryption key, OAuth, and worker settings."""
        self.validate_runtime_settings(check_migration_port=True)

        key_hex = self.TOKEN_ENCRYPTION_KEY.strip()
        if self.APP_ENV == "production" and not key_hex:
            raise ValueError(
                "Thiếu khóa mã hóa thông tin xác thực trong môi trường vận hành."
            )
        if key_hex:
            try:
                raw_key = bytes.fromhex(key_hex)
            except ValueError as err:
                raise ValueError(
                    "Khóa mã hóa phải là chuỗi thập lục phân hợp lệ dài 64 ký tự."
                ) from err
            if len(key_hex) != 64 or len(raw_key) != 32:
                raise ValueError(
                    "Khóa mã hóa phải dài chính xác 64 ký tự thập lục phân (32 byte)."
                )

        self.ASR_PROVIDER = parse_asr_provider(self.ASR_PROVIDER)

        if self.APP_ENV == "production":
            if not self.GOOGLE_CLIENT_ID or not self.GOOGLE_CLIENT_SECRET:
                raise ValueError(
                    "Thiếu cấu hình ứng dụng Google Drive cho môi trường vận hành."
                )
            uri = self.GOOGLE_OAUTH_REDIRECT_URI
            redirect_host = (urlparse(uri).hostname or "").strip().lower()
            if not uri.startswith("https://") or redirect_host in {
                "localhost",
                "127.0.0.1",
                "::1",
            }:
                raise ValueError(
                    "Địa chỉ chuyển hướng Google Drive phải sử dụng giao thức HTTPS và tên miền công khai trong môi trường vận hành."
                )
            if not self.CORS_ORIGINS:
                raise ValueError(
                    "Thiếu cấu hình tên miền truy cập hợp lệ trong môi trường vận hành."
                )
            for origin in self.CORS_ORIGINS:
                origin_host = (urlparse(origin).hostname or "").strip().lower()
                if (
                    origin == "*"
                    or "*" in origin
                    or not origin.startswith("https://")
                    or origin_host in {"localhost", "127.0.0.1", "::1"}
                ):
                    raise ValueError(
                        "Danh sách tên miền truy cập trong môi trường vận hành phải sử dụng HTTPS và không dùng localhost hoặc ký tự đại diện."
                    )
            if self.ASR_PROVIDER == "groq" and not self.GROQ_API_KEY:
                raise ValueError(
                    "Thiếu khóa dịch vụ nhận diện giọng nói trong môi trường vận hành."
                )

        if self.ASR_PROVIDER == "faster_whisper":
            if not self.FASTER_WHISPER_MODEL.strip():
                raise ValueError(
                    "Tên mô hình nhận diện giọng nói cục bộ không được để trống."
                )
            if self.FASTER_WHISPER_DEVICE not in ALLOWED_FASTER_WHISPER_DEVICES:
                raise ValueError(
                    "FASTER_WHISPER_DEVICE phải thuộc một trong các giá trị cpu, cuda hoặc auto."
                )
            if (
                self.FASTER_WHISPER_COMPUTE_TYPE
                not in ALLOWED_FASTER_WHISPER_COMPUTE_TYPES
            ):
                raise ValueError(
                    "FASTER_WHISPER_COMPUTE_TYPE không hợp lệ cho bộ xử lý nhận diện giọng nói."
                )
            if self.FASTER_WHISPER_CPU_THREADS < 0:
                raise ValueError("FASTER_WHISPER_CPU_THREADS tối thiểu là 0.")
            if self.FASTER_WHISPER_NUM_WORKERS < 1:
                raise ValueError("FASTER_WHISPER_NUM_WORKERS tối thiểu là 1.")
            if not (1 <= self.FASTER_WHISPER_BEAM_SIZE <= 10):
                raise ValueError("FASTER_WHISPER_BEAM_SIZE phải nằm trong khoảng 1 đến 10.")
            if not (0.05 <= self.FASTER_WHISPER_VAD_THRESHOLD <= 0.95):
                raise ValueError(
                    "FASTER_WHISPER_VAD_THRESHOLD phải nằm trong khoảng 0.05 đến 0.95."
                )
            if not (0 <= self.FASTER_WHISPER_VAD_MIN_SPEECH_MS <= 5000):
                raise ValueError(
                    "FASTER_WHISPER_VAD_MIN_SPEECH_MS phải nằm trong khoảng 0 đến 5000 ms."
                )
            if not (50 <= self.FASTER_WHISPER_VAD_MIN_SILENCE_MS <= 10000):
                raise ValueError(
                    "FASTER_WHISPER_VAD_MIN_SILENCE_MS phải nằm trong khoảng 50 đến 10000 ms."
                )
            if not (0 <= self.FASTER_WHISPER_VAD_SPEECH_PAD_MS <= 2000):
                raise ValueError(
                    "FASTER_WHISPER_VAD_SPEECH_PAD_MS phải nằm trong khoảng 0 đến 2000 ms."
                )
            if not (0.0 <= self.FASTER_WHISPER_NO_SPEECH_THRESHOLD <= 1.0):
                raise ValueError(
                    "FASTER_WHISPER_NO_SPEECH_THRESHOLD phải nằm trong khoảng 0.0 đến 1.0."
                )
            if self.FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD < 0.0:
                raise ValueError(
                    "FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD tối thiểu là 0.0 giây."
                )
            if self.FASTER_WHISPER_PAUSE_SPLIT_SEC < 0.0:
                raise ValueError(
                    "FASTER_WHISPER_PAUSE_SPLIT_SEC tối thiểu là 0.0 giây."
                )
            if not (0 <= self.FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS <= 100):
                raise ValueError(
                    "FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS phải nằm trong khoảng 0 đến 100 ký tự."
                )
        if not (1 <= self.ASR_CHUNK_CONCURRENCY <= 8):
            raise ValueError(
                "ASR_CHUNK_CONCURRENCY phải nằm trong khoảng 1 đến 8 luồng."
            )

        if self.MAX_CONCURRENT_DRIVE_DOWNLOADS < 1:
            raise ValueError("Số lượt tải Google Drive đồng thời tối thiểu là 1.")
        if not (1 <= self.DRIVE_DOWNLOAD_PARALLEL_STREAMS <= 8):
            raise ValueError(
                "DRIVE_DOWNLOAD_PARALLEL_STREAMS phải nằm trong khoảng 1 đến 8 luồng."
            )
        if self.MAX_CONCURRENT_MEDIA_JOBS < 1:
            raise ValueError("Số tác vụ xử lý video đồng thời tối thiểu là 1.")
        if not (1 <= self.MAX_CONCURRENT_RENDER_JOBS <= 8):
            raise ValueError(
                "MAX_CONCURRENT_RENDER_JOBS phải nằm trong khoảng 1 đến 8."
            )
        if not (1 <= self.WORKER_PROCESSES <= 8):
            raise ValueError("WORKER_PROCESSES phải nằm trong khoảng 1 đến 8.")
        if self.MAX_CONCURRENT_WHISPER_CALLS < 1:
            raise ValueError("Số lượt nhận diện giọng nói đồng thời tối thiểu là 1.")
        if self.MAX_UPLOAD_FILE_SIZE_GB < 1:
            raise ValueError("Giới hạn dung lượng file tối thiểu là 1 GB.")
        if self.MIN_FREE_DISK_GB < 0:
            raise ValueError("Dung lượng đĩa dự phòng không được nhỏ hơn 0 GB.")
        if self.TUS_UPLOAD_TTL_HOURS < 1:
            raise ValueError("Thời gian giữ phiên tải lên tối thiểu là 1 giờ.")
        if self.WORKER_HEARTBEAT_SEC < 1:
            raise ValueError("Chu kỳ nhịp tim xử lý nền tối thiểu là 1 giây.")
        if self.WORKER_LEASE_TIMEOUT_SEC < self.WORKER_HEARTBEAT_SEC * 2:
            raise ValueError(
                "Thời gian giữ phiên xử lý phải lớn hơn hoặc bằng 2 lần chu kỳ nhịp tim."
            )
        if self.FFPROBE_TIMEOUT_SEC < 5:
            raise ValueError("Thời gian chờ kiểm tra media tối thiểu là 5 giây.")
        if self.FFMPEG_EXTRACT_TIMEOUT_SEC < 5:
            raise ValueError("Thời gian chờ tách âm thanh tối thiểu là 5 giây.")
        self.WORKER_HTTPX_LOG_LEVEL = parse_worker_httpx_log_level(
            self.WORKER_HTTPX_LOG_LEVEL
        )


def validate_runtime_settings(
    target_settings: Settings | None = None,
    *,
    check_migration_port: bool = False,
) -> None:
    """Validate runtime settings contract using fail-fast rules."""
    active = target_settings or settings
    active.validate_runtime_settings(check_migration_port=check_migration_port)


def validate_phase3_runtime_settings(
    target_settings: Settings | None = None,
) -> None:
    """Validate Phase 3 runtime settings contract using fail-fast rules."""
    active = target_settings or settings
    active.validate_phase3_runtime_settings()


settings = Settings()


def is_test_runtime(target_settings: Settings | None = None) -> bool:
    """Return True when executing under pytest or explicit APP_ENV=test."""
    active = target_settings or settings
    return (
        bool(os.getenv("PYTEST_CURRENT_TEST"))
        or "pytest" in sys.modules
        or active.APP_ENV == "test"
    )
