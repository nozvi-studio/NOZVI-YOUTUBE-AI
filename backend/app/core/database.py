import asyncio
from collections.abc import AsyncGenerator, Callable
import logging
import os
import ssl
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.core.config import is_test_runtime, settings

logger = logging.getLogger(__name__)

# First migration of the current team database. The previous one stopped at "0029_...".
BASELINE_REVISION = "1001_baseline"
# The oldest database this version of the app can read.
REQUIRED_REVISION = "1002_market_access"
_REVISION_CHECK_TIMEOUT_SEC = 10.0
_REVISION_RETRY_SEC = 30.0


def normalize_sqlalchemy_asyncpg_url(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Normalize SQLAlchemy asyncpg URL and map sslmode/ssl query params to connect_args."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return "", {}

    parsed = make_url(cleaned)
    drivername = parsed.drivername
    if drivername in {"postgresql", "postgres", "postgres+asyncpg"}:
        drivername = "postgresql+asyncpg"

    query = dict(parsed.query)
    raw_ssl = query.pop("sslmode", None)
    if raw_ssl is None:
        raw_ssl = query.pop("ssl", None)
    else:
        query.pop("ssl", None)

    if isinstance(raw_ssl, (list, tuple)):
        raw_ssl = raw_ssl[-1] if raw_ssl else None

    connect_args: dict[str, Any] = {}
    if raw_ssl is not None:
        mode = str(raw_ssl).strip().lower()
        if mode in {"disable", "false", "0"}:
            connect_args["ssl"] = False
        elif mode == "verify-full":
            connect_args["ssl"] = ssl.create_default_context()
        elif mode == "verify-ca":
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            connect_args["ssl"] = ctx
        elif mode in {"require", "prefer", "allow", "true", "1"}:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            connect_args["ssl"] = ctx

    normalized_url = parsed.set(drivername=drivername, query=query).render_as_string(
        hide_password=False
    )
    return normalized_url, connect_args


# Normalize postgresql URL and SSL options for SQLAlchemy + asyncpg
db_url, db_connect_args = normalize_sqlalchemy_asyncpg_url(settings.DATABASE_URL)

_use_null_pool = is_test_runtime()
_is_worker_process = os.getenv("NOZVI_PROCESS_ROLE", "").strip().lower() == "worker"

if _use_null_pool:
    engine = create_async_engine(
        db_url,
        echo=False,
        poolclass=NullPool,
        connect_args=db_connect_args,
    )
else:
    _pool_size = (
        settings.WORKER_DB_POOL_SIZE if _is_worker_process else settings.DB_POOL_SIZE
    )
    _max_overflow = (
        settings.WORKER_DB_MAX_OVERFLOW
        if _is_worker_process
        else settings.DB_MAX_OVERFLOW
    )
    engine = create_async_engine(
        db_url,
        echo=False,
        pool_size=_pool_size,
        max_overflow=_max_overflow,
        pool_recycle=settings.DB_POOL_RECYCLE_SEC,
        pool_pre_ping=True,
        connect_args=db_connect_args,
    )

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a scoped AsyncSession."""
    async with AsyncSessionLocal() as session:
        yield session


async def check_database_connection() -> bool:
    """Execute simple SELECT 1 to verify database connectivity."""
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(text("SELECT 1"))
            return result.scalar() == 1
    except Exception:
        return False


class DatabaseNotUpgradedError(RuntimeError):
    """The right database, but older than this version of the app needs."""


async def _read_schema_revision() -> str | None:
    async with AsyncSessionLocal() as session:
        if await session.scalar(text("SELECT to_regclass('public.alembic_version')::text")) is None:
            return None
        return await session.scalar(text("SELECT version_num FROM public.alembic_version"))


async def ensure_schema_revision() -> bool:
    """Refuse to run on the team's previous database, an empty one, or one not upgraded yet.

    Later revisions are accepted, so a new migration does not stop machines that have not
    updated yet. An unreachable database is only logged and returns False: the app also
    starts offline, and `watch_schema_revision` repeats the check.
    """
    try:
        revision = await asyncio.wait_for(_read_schema_revision(), _REVISION_CHECK_TIMEOUT_SEC)
    except Exception as exc:
        logger.warning("event=schema_check_skipped error=%s", type(exc).__name__)
        return False
    if revision is None or revision < BASELINE_REVISION:
        raise RuntimeError(
            "Máy này đang kết nối cơ sở dữ liệu cũ. Hãy cập nhật file cấu hình theo hướng dẫn."
        )
    if revision < REQUIRED_REVISION:
        raise DatabaseNotUpgradedError(
            "Cơ sở dữ liệu chưa được nâng cấp cho phiên bản này. Hãy báo quản trị viên."
        )
    return True


async def watch_schema_revision(stop: Callable[[], object]) -> None:
    """Repeat the check until the database answers, and call `stop` if it is the old one."""
    try:
        while not await ensure_schema_revision():
            await asyncio.sleep(_REVISION_RETRY_SEC)
    except RuntimeError as err:
        logger.error("%s", err)
        stop()
