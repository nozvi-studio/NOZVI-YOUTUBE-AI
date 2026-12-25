import asyncio
from logging.config import fileConfig
import os
from typing import Any

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

try:
    from backend.app.core.config import settings
    from backend.app.core.database import normalize_sqlalchemy_asyncpg_url
    from backend.app.models import Base
except ImportError:
    from app.core.config import settings
    from app.core.database import normalize_sqlalchemy_asyncpg_url
    from app.models import Base

INCLUDED_SCHEMAS = {"public"}
# Video processing state: these tables exist in SQLite on each machine, not in the cloud.
LOCAL_ONLY_TABLES = {"dub_batches", "dub_tasks", "dub_task_chunks", "narrations", "render_jobs"}
target_metadata = Base.metadata


def include_object(
    obj: Any,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: Any,
) -> bool:
    """Restrict Alembic reflection and autogenerate strictly to public schema."""
    table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
    if table in LOCAL_ONLY_TABLES:
        return False
    schema = getattr(obj, "schema", None)
    if schema is None and hasattr(obj, "table"):
        schema = getattr(obj.table, "schema", None)
    return schema is None or schema in INCLUDED_SCHEMAS


def _get_async_database_config() -> tuple[str, dict[str, Any]]:
    settings.validate_runtime_settings(check_migration_port=True)
    return normalize_sqlalchemy_asyncpg_url(settings.DATABASE_URL)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    config = context.config
    url, _connect_args = _get_async_database_config()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_object=include_object,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        include_object=include_object,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' async mode with NullPool."""
    config = context.config
    section = config.get_section(config.config_ini_section, {})
    normalized_url, connect_args = _get_async_database_config()
    section["sqlalchemy.url"] = normalized_url

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


def _has_alembic_runtime() -> bool:
    if os.environ.get("ALEMBIC_SKIP_AUTO_RUN") == "1":
        return False
    try:
        _ = context.config
        return True
    except Exception:
        return False


if _has_alembic_runtime():
    if context.is_offline_mode():
        fileConfig(context.config.config_file_name) if context.config.config_file_name else None
        run_migrations_offline()
    else:
        fileConfig(context.config.config_file_name) if context.config.config_file_name else None
        run_migrations_online()
