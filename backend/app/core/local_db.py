"""Local SQLite WAL runtime store (`<MEDIA_DATA_DIR>/.nozvi_local.db`) for video & pipeline state.

Keeps all high-churn local video lists, Step 1-4 queues, worker leases, and narration
drafts strictly on the active machine inside `MEDIA_DATA_DIR`, leaving Supabase Cloud
dedicated to Auth/Accounts, Markets/Config, API Usage, System Logs, and `job_runs`.

`LOCAL_STATE_MODE=postgres` can no longer be configured: the team database has no pipeline
tables. The branches for it remain until the tests that simulate it are moved.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from backend.app.core import config as config_module
from backend.app.core import database as cloud_database

logger = logging.getLogger(__name__)

LOCAL_DB_FILENAME = ".nozvi_local.db"

_LOCAL_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS dub_batches (
        id CHAR(32) PRIMARY KEY NOT NULL,
        user_id CHAR(32) NOT NULL,
        total_files INTEGER NOT NULL CHECK (total_files > 0),
        output_mode TEXT NOT NULL CHECK (output_mode IN ('batch_root', 'per_video')),
        default_output_folder_id TEXT,
        default_output_folder_name TEXT,
        default_output_folder_link TEXT,
        status TEXT NOT NULL DEFAULT 'queued' CHECK (
            status IN ('uploading', 'queued', 'processing', 'completed', 'partial_failed', 'failed', 'cancelled')
        ),
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_local_dub_batches_created ON dub_batches (created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS dub_tasks (
        id CHAR(32) PRIMARY KEY NOT NULL,
        batch_id CHAR(32) NOT NULL REFERENCES dub_batches(id) ON DELETE CASCADE,
        user_id CHAR(32) NOT NULL,
        file_name TEXT NOT NULL,
        file_size BIGINT NOT NULL CHECK (file_size > 0),
        duration REAL,
        asr_provider TEXT CHECK (
            asr_provider IS NULL OR asr_provider IN ('faster_whisper', 'groq', 'hardsub_ocr', 'hybrid_ocr')
        ),
        srt_source_engine TEXT,
        render_overrides JSON,
        ocr_config JSON,
        srt_quality JSON,
        film_id CHAR(32),
        source_type TEXT NOT NULL CHECK (source_type IN ('gdrive', 'upload')),
        source_drive_file_id TEXT,
        tus_upload_id TEXT UNIQUE,
        target_output_folder_id TEXT NOT NULL,
        create_video_subfolder BOOLEAN NOT NULL DEFAULT 1,
        resolved_output_folder_id TEXT,
        output_srt_drive_file_id TEXT,
        output_drive_web_link TEXT,
        pipeline_steps JSON NOT NULL DEFAULT '["srt"]',
        target_market_id CHAR(32),
        target_market_ids JSON NOT NULL DEFAULT '[]',
        market_translations JSON NOT NULL DEFAULT '{}',
        translate_status TEXT NOT NULL DEFAULT 'idle',
        translate_progress_pct INTEGER NOT NULL DEFAULT 0,
        translated_srt_path TEXT,
        translate_error_message TEXT,
        status TEXT NOT NULL DEFAULT 'queued' CHECK (
            status IN ('uploading', 'queued', 'downloading', 'extracting', 'transcribing', 'uploading_output', 'completed', 'failed', 'cancelled')
        ),
        progress_pct INTEGER NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
        locked_by CHAR(32),
        locked_at DATETIME,
        volume TEXT,
        visibility_timeout_sec INTEGER NOT NULL DEFAULT 90 CHECK (visibility_timeout_sec > 0),
        attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
        next_run_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        error_code TEXT,
        error_message TEXT,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_local_dub_tasks_batch_status ON dub_tasks (batch_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_local_dub_tasks_status_next ON dub_tasks (status, next_run_at, created_at)",
    """
    CREATE TABLE IF NOT EXISTS dub_task_chunks (
        id CHAR(32) PRIMARY KEY NOT NULL,
        task_id CHAR(32) NOT NULL REFERENCES dub_tasks(id) ON DELETE CASCADE,
        chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
        start_ms BIGINT NOT NULL CHECK (start_ms >= 0),
        end_ms BIGINT NOT NULL CHECK (end_ms >= start_ms),
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
        transcript_json JSON,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (task_id, chunk_index)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS narrations (
        task_id CHAR(32) NOT NULL REFERENCES dub_tasks(id) ON DELETE CASCADE,
        market_id CHAR(32) NOT NULL,
        state TEXT NOT NULL,
        volume TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        draft JSON NOT NULL DEFAULT '{}',
        message TEXT,
        locked_by CHAR(32),
        locked_at DATETIME,
        PRIMARY KEY (task_id, market_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_local_narrations_state ON narrations (state)",
    """
    CREATE TABLE IF NOT EXISTS render_jobs (
        task_id CHAR(32) NOT NULL REFERENCES dub_tasks(id) ON DELETE CASCADE,
        market_id CHAR(32) NOT NULL,
        state TEXT NOT NULL DEFAULT 'queued',
        progress_pct INTEGER NOT NULL DEFAULT 0,
        stage TEXT,
        output_path TEXT,
        file_size BIGINT,
        message TEXT,
        subtitle_config JSON,
        volume TEXT,
        locked_by CHAR(32),
        locked_at DATETIME,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (task_id, market_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_local_render_jobs_state ON render_jobs (state)",
    """
    CREATE TABLE IF NOT EXISTS srt_jobs (
        id CHAR(32) PRIMARY KEY NOT NULL,
        user_id CHAR(32) NOT NULL,
        file_name TEXT NOT NULL,
        folder_name TEXT NOT NULL DEFAULT '',
        cue_count INTEGER NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS srt_job_markets (
        job_id CHAR(32) NOT NULL REFERENCES srt_jobs(id) ON DELETE CASCADE,
        market_id CHAR(32) NOT NULL,
        market_code TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        progress_pct INTEGER NOT NULL DEFAULT 0,
        error_message TEXT,
        cost_usd REAL NOT NULL DEFAULT 0,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (job_id, market_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS films (
        id CHAR(32) PRIMARY KEY NOT NULL,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS film_characters (
        film_id CHAR(32) NOT NULL REFERENCES films(id) ON DELETE CASCADE,
        market_id CHAR(32) NOT NULL,
        market_code TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'none' CHECK (status IN ('none', 'review', 'ready')),
        characters JSON NOT NULL DEFAULT '[]',
        removed JSON NOT NULL DEFAULT '[]',
        version INTEGER NOT NULL DEFAULT 0,
        scanned JSON NOT NULL DEFAULT '{}',
        claim_id CHAR(32),
        claim_until REAL NOT NULL DEFAULT 0,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (film_id, market_id)
    )
    """,
)


def is_local_sqlite_mode() -> bool:
    return getattr(config_module.settings, "LOCAL_STATE_MODE", "sqlite") == "sqlite"


def is_sqlite_session(db: AsyncSession) -> bool:
    try:
        bind = db.get_bind()
        return bind is not None and bind.dialect.name == "sqlite"
    except Exception:
        return False


def local_sqlite_db_path(data_dir: Path | None = None) -> Path:
    root = data_dir if data_dir is not None else Path(config_module.settings.MEDIA_DATA_DIR)
    return root.resolve() / LOCAL_DB_FILENAME


def _configure_sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def create_sqlite_local_engine(db_path: Path) -> AsyncEngine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    engine = create_async_engine(
        url,
        echo=False,
        poolclass=NullPool,
        connect_args={"timeout": 15.0},
        execution_options={"schema_translate_map": {"public": None}},
    )
    event.listen(engine.sync_engine, "connect", _configure_sqlite_pragmas)
    return engine


# Additive columns introduced after a table's first release: (table, column, SQL type).
# `CREATE TABLE IF NOT EXISTS` never alters existing local DBs, so these are applied idempotently.
_LOCAL_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("dub_tasks", "srt_source_engine", "TEXT"),
    ("dub_tasks", "render_overrides", "JSON"),
    ("dub_tasks", "ocr_config", "JSON"),
    ("dub_tasks", "srt_quality", "JSON"),
    ("dub_tasks", "film_id", "CHAR(32)"),
    ("srt_job_markets", "cost_usd", "REAL NOT NULL DEFAULT 0"),
    ("srt_jobs", "folder_name", "TEXT NOT NULL DEFAULT ''"),
)


async def init_sqlite_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for stmt in _LOCAL_DDL_STATEMENTS:
            await conn.execute(text(stmt))
        for table, column, sql_type in _LOCAL_ADDED_COLUMNS:
            existing = {
                row[1]
                for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).fetchall()
            }
            if column not in existing:
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))


_local_engine: AsyncEngine | None = None
_local_engine_path: Path | None = None
_local_session_factory: async_sessionmaker[AsyncSession] | None = None
_schema_initialized_paths: set[Path] = set()
_init_lock: asyncio.Lock | None = None


def _get_init_lock() -> asyncio.Lock:
    global _init_lock
    if _init_lock is None:
        _init_lock = asyncio.Lock()
    return _init_lock


def get_local_engine() -> AsyncEngine:
    global _local_engine, _local_engine_path, _local_session_factory
    if not is_local_sqlite_mode():
        return cloud_database.engine
    target_path = local_sqlite_db_path()
    if _local_engine is None or _local_engine_path != target_path:
        _local_engine = create_sqlite_local_engine(target_path)
        _local_engine_path = target_path
        _local_session_factory = async_sessionmaker(
            bind=_local_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )
    return _local_engine


async def ensure_local_db_ready() -> None:
    """Idempotently ensure the local SQLite WAL file and tables exist."""
    if not is_local_sqlite_mode():
        return
    target_path = local_sqlite_db_path()
    if target_path in _schema_initialized_paths and target_path.is_file():
        return
    async with _get_init_lock():
        if target_path in _schema_initialized_paths and target_path.is_file():
            return
        engine = get_local_engine()
        await init_sqlite_schema(engine)
        _schema_initialized_paths.add(target_path)
        logger.info("Initialized local SQLite WAL state store at %s", target_path)


def get_local_session_factory() -> async_sessionmaker[AsyncSession]:
    if not is_local_sqlite_mode():
        return cloud_database.AsyncSessionLocal
    get_local_engine()
    assert _local_session_factory is not None
    return _local_session_factory


class _LocalSessionContext:
    """Async context manager that auto-initializes SQLite schema before opening a session."""

    def __init__(self) -> None:
        self._cm: Any = None

    async def __aenter__(self) -> AsyncSession:
        await ensure_local_db_ready()
        factory = get_local_session_factory()
        self._cm = factory()
        return await self._cm.__aenter__()

    async def __aexit__(self, exc_type, exc, tb) -> Any:
        assert self._cm is not None
        return await self._cm.__aexit__(exc_type, exc, tb)


def LocalAsyncSessionLocal() -> _LocalSessionContext:
    """Drop-in replacement for `AsyncSessionLocal()` scoped to local video/pipeline tables."""
    return _LocalSessionContext()


async def get_local_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a local SQLite (or legacy Postgres) session."""
    async with LocalAsyncSessionLocal() as session:
        yield session


def with_for_update_safe(stmt: Any, db: AsyncSession, *, skip_locked: bool = False) -> Any:
    """Apply `FOR UPDATE [SKIP LOCKED]` on PostgreSQL; no-op on SQLite."""
    if is_sqlite_session(db):
        return stmt
    return stmt.with_for_update(skip_locked=skip_locked)


async def begin_write(db: AsyncSession) -> None:
    """Take SQLite's only write lock now, before reading what is about to be changed.

    SQLite has no row locks: two writers that read the same JSON column and then save it would
    undo each other. Call it first in the session. No-op on PostgreSQL, see `with_for_update_safe`.
    """
    if is_sqlite_session(db):
        await db.execute(text("BEGIN IMMEDIATE"))


def build_upsert_stmt(
    db: AsyncSession,
    model: Any,
    *,
    values: dict[str, Any],
    index_elements: list[str],
    set_: dict[str, Any],
) -> Any:
    """Build a dialect-appropriate `INSERT ... ON CONFLICT DO UPDATE` statement."""
    insert_fn = sqlite_insert if is_sqlite_session(db) else pg_insert
    return insert_fn(model).values(**values).on_conflict_do_update(
        index_elements=index_elements,
        set_=set_,
    )


def build_insert_ignore_stmt(
    db: AsyncSession,
    model: Any,
    *,
    values: dict[str, Any],
) -> Any:
    """Build a dialect-appropriate `INSERT ... ON CONFLICT DO NOTHING` statement."""
    insert_fn = sqlite_insert if is_sqlite_session(db) else pg_insert
    return insert_fn(model).values(**values).on_conflict_do_nothing()


async def dispose_local_engine() -> None:
    global _local_engine, _local_engine_path, _local_session_factory
    if _local_engine is not None:
        await _local_engine.dispose()
        _local_engine = None
        _local_engine_path = None
        _local_session_factory = None
        _schema_initialized_paths.clear()
