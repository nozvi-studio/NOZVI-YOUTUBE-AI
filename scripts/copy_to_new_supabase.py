"""Move the team's data from the previous Supabase project to a new one.

    python -m scripts.copy_to_new_supabase migrate   create the tables of the new project
    python -m scripts.copy_to_new_supabase check     read both sides, report what would be copied
    python -m scripts.copy_to_new_supabase copy      copy everything in one transaction
    python -m scripts.copy_to_new_supabase verify    compare both sides again
    python -m scripts.copy_to_new_supabase reset --project-ref REF   empty the new project

Addresses come from OLD_DATABASE_URL and NEW_DATABASE_URL; DATABASE_URL stands in for the
one that is missing. The previous project is only ever read. Nothing personal is printed:
no address, e-mail, token or password, and errors show only their type.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterable, Mapping
from functools import partial
import json
import os
from pathlib import Path
import sys
from typing import Any
from uuid import UUID

import asyncpg
from sqlalchemy.engine import make_url

from backend.app.core.config import settings
from backend.app.core.database import BASELINE_REVISION, normalize_sqlalchemy_asyncpg_url
from backend.app.shared import token_crypto

# Parents first. The key identifies a row when both sides are compared.
TABLES: dict[str, str] = {
    "auth.users": "id",
    "auth.identities": "id",
    "public.profiles": "id",
    "public.user_drive_credentials": "user_id",
    "public.markets": "id",
    "public.translation_glossary_terms": "id",
    "public.market_global_config": "id",
    "public.api_usage_logs": "id",
    "public.job_runs": "id",
    "public.worker_machines": "machine_id",
    "public.transvoice_event_logs": "id",
}
# The activity feed starts empty.
NOT_COPIED = {"public.transvoice_event_logs"}
DROPPED_MARKET_COLUMNS = (
    "tts_voice_male",
    "tts_voice_female",
    "tts_ref_audio_male",
    "tts_ref_text_male",
    "tts_ref_audio_female",
    "tts_ref_text_female",
    "tts_climax_config",
)
Rows = list[dict[str, Any]]


class Refused(Exception):
    """A reason to stop that is safe to show."""


# ---------------------------------------------------------------- addresses


def project_ref(url: str) -> str:
    """`postgres.<ref>@pooler` or `db.<ref>.supabase.co` -> `<ref>`."""
    parsed = make_url(url)
    user, host = parsed.username or "", parsed.host or ""
    if "." in user:
        return user.split(".", 1)[1]
    if host.startswith("db.") and host.count(".") >= 3:
        return host.split(".")[1]
    raise Refused("Địa chỉ kết nối không phải của một project Supabase.")


def addresses(env: Mapping[str, str]) -> tuple[str, str]:
    """The old and the new address. This works before and after this machine switches."""
    current = env.get("DATABASE_URL", "").strip()
    old = env.get("OLD_DATABASE_URL", "").strip() or current
    new = env.get("NEW_DATABASE_URL", "").strip() or current
    if not old or not new:
        raise Refused("Thiếu địa chỉ của project cũ hoặc project mới trong file cấu hình.")
    if project_ref(old) == project_ref(new):
        raise Refused("Địa chỉ cũ và mới là cùng một project.")
    return old, new


async def connect(url: str) -> asyncpg.Connection:
    normalized, options = normalize_sqlalchemy_asyncpg_url(url)
    parsed = make_url(normalized)
    return await asyncpg.connect(
        host=parsed.host,
        port=parsed.port or 5432,
        user=parsed.username,
        password=parsed.password,
        database=parsed.database,
        timeout=20,
        statement_cache_size=0,
        **options,
    )


async def close(connection: asyncpg.Connection) -> None:
    await connection.close()


# ---------------------------------------------------------------- what to copy


def shared_columns(old: Mapping[str, bool], new: Mapping[str, bool]) -> list[str]:
    """Columns both sides have and the new side accepts (column -> can be written)."""
    return [name for name in old if new.get(name)]


def _code(market: Mapping[str, Any]) -> str:
    return (market["code"] or "").strip().upper()


def plan_markets(rows: Iterable[Mapping[str, Any]]) -> tuple[Rows, dict[UUID, UUID]]:
    """Keep the market the team uses for each code: active first, then edited last.

    Returns the kept rows, which remember the ids of the others, and old id -> kept id.
    """
    by_code: dict[str, Rows] = {}
    for row in rows:
        by_code.setdefault(_code(row), []).append(dict(row))
    kept: Rows = []
    moved: dict[UUID, UUID] = {}
    for code, copies in by_code.items():
        keeper = max(copies, key=lambda m: (m["is_active"], m["updated_at"], str(m["id"])))
        others = sorted(str(m["id"]) for m in copies if m["id"] != keeper["id"])
        kept.append({**keeper, "code": code, "previous_ids": others})
        moved.update({m["id"]: keeper["id"] for m in copies})
    return kept, moved


def find_blockers(source: Mapping[str, Rows], *, drop_market_columns: bool = False) -> list[str]:
    """Problems in the old data that the new tables cannot hold."""
    kept, moved = plan_markets(source["public.markets"])
    problems = []
    for market in kept:
        if not market["code"]:
            problems.append("Có thị trường không có mã.")
        used = [name for name in DROPPED_MARKET_COLUMNS if market.get(name) not in (None, "", "{}", "null")]
        if used and drop_market_columns:
            print(f"Bỏ lại theo yêu cầu, thị trường {market['code']}: {', '.join(used)}.")
        elif used:
            problems.append(
                f"Thị trường {market['code']} còn dữ liệu ở cột sẽ bỏ: {', '.join(used)}. "
                "Nếu không cần nữa, chạy lại với --drop-market-columns."
            )
    codes = {market["id"]: market["code"] for market in kept}
    seen = set()
    duplicates = set()
    for term in source["public.translation_glossary_terms"]:
        key = (term["user_id"], moved.get(term["market_id"]), term["source_term"].lower())
        if key in seen:
            duplicates.add(f"{codes.get(key[1], 'mọi thị trường')}: {key[2]}")
        seen.add(key)
    if duplicates:
        problems.append(
            "Các thuật ngữ bị trùng sau khi gộp thị trường, hãy xóa bớt bằng app bản cũ:\n  "
            + "\n  ".join(sorted(duplicates))
        )
    return problems


def transform(source: Mapping[str, Rows]) -> dict[str, Rows]:
    """The rows of the new project."""
    result = {name: [dict(row) for row in rows] for name, rows in source.items()}
    result["public.markets"], moved = plan_markets(source["public.markets"])
    for market in result["public.markets"]:
        market["previous_ids"] = json.dumps(market["previous_ids"])
    for name in ("public.translation_glossary_terms", "public.api_usage_logs"):
        for row in result[name]:
            row["market_id"] = moved.get(row["market_id"])
    result["public.worker_machines"] = [r for r in result["public.worker_machines"] if r["machine_id"]]
    return result


# ---------------------------------------------------------------- database access


async def _revision(db: Any) -> str | None:
    if await db.fetchval("SELECT to_regclass('public.alembic_version')::text") is None:
        return None
    return await db.fetchval("SELECT version_num FROM public.alembic_version")


async def _require_revisions(old: Any, new: Any) -> None:
    old_revision, new_revision = await _revision(old), await _revision(new)
    if old_revision is None or old_revision >= BASELINE_REVISION:
        raise Refused("Địa chỉ cũ không phải cơ sở dữ liệu cũ của nhóm.")
    if new_revision is None or new_revision < BASELINE_REVISION:
        raise Refused("Project mới chưa có bảng. Hãy chạy lệnh migrate trước.")


async def _columns(db: Any, table: str) -> dict[str, bool]:
    rows = await db.fetch(
        "SELECT attname AS name, attgenerated = '' AND attidentity <> 'a' AS writable "
        "FROM pg_attribute WHERE attrelid = $1::text::regclass AND attnum > 0 AND NOT attisdropped "
        "ORDER BY attnum",
        table,
    )
    return {row["name"]: row["writable"] for row in rows}


def _names(columns: Iterable[str]) -> str:
    return ", ".join(f'"{name}"' for name in columns)


async def _read(db: Any, table: str, columns: Iterable[str]) -> Rows:
    return [dict(row) for row in await db.fetch(f"SELECT {_names(columns)} FROM {table}")]


async def _count(db: Any, table: str) -> int:
    return await db.fetchval(f"SELECT count(*) FROM {table}")


async def _load(old: Any, new: Any) -> tuple[dict[str, list[str]], dict[str, Rows]]:
    """Columns to write per table, and one consistent snapshot of the old rows."""
    columns: dict[str, list[str]] = {}
    source: dict[str, Rows] = {}
    async with old.transaction(isolation="repeatable_read", readonly=True):
        for table in TABLES:
            if table in NOT_COPIED:
                continue
            old_columns = await _columns(old, table)
            columns[table] = shared_columns(old_columns, await _columns(new, table))
            if table.startswith("auth."):
                missing = [n for n, writable in old_columns.items() if writable and n not in columns[table]]
                if missing:
                    print(f"Lưu ý: project mới không có cột {', '.join(missing)} của {table}, sẽ bỏ qua.")
            extra = [n for n in DROPPED_MARKET_COLUMNS if n in old_columns] if table == "public.markets" else []
            source[table] = await _read(old, table, [*columns[table], *extra])
    columns["public.markets"].append("previous_ids")
    return columns, source


async def _differences(new: Any, columns: Mapping[str, list[str]], expected: Mapping[str, Rows]) -> list[str]:
    different = []
    for table, names in columns.items():
        key = TABLES[table]
        wanted = {row[key]: {name: row[name] for name in names} for row in expected[table]}
        found = {row[key]: row for row in await _read(new, table, names)}
        wrong = sum(wanted.get(k) != found.get(k) for k in wanted.keys() | found.keys())
        print(f"  {table}: {len(found)}/{len(wanted)} dòng" + (f", {wrong} dòng khác nhau" if wrong else ""))
        if wrong:
            different.append(table)
    return different


def _report_drive_tokens(rows: Rows) -> None:
    readable = 0
    for row in rows:
        try:
            token_crypto.decrypt_refresh_token(
                row["encrypted_refresh_token"], str(row["user_id"]), settings.TOKEN_ENCRYPTION_KEY
            )
            readable += 1
        except Exception:
            continue
    print(f"Kết nối Drive đọc được bằng khóa của máy này: {readable}/{len(rows)}.")


# ---------------------------------------------------------------- commands


async def _check(old: Any, new: Any, drop_market_columns: bool) -> tuple[dict[str, list[str]], dict[str, Rows]]:
    await _require_revisions(old, new)
    filled = [table for table in TABLES if await _count(new, table)]
    if filled:
        raise Refused(f"Project mới đã có dữ liệu ở: {', '.join(filled)}.")
    columns, source = await _load(old, new)
    problems = find_blockers(source, drop_market_columns=drop_market_columns)
    if problems:
        raise Refused("\n".join(problems))
    rows = transform(source)
    print("Sẽ chép:")
    for table in columns:
        print(f"  {table}: {len(rows[table])} dòng (project cũ có {len(source[table])})")
    return columns, rows


async def check(old: Any, new: Any, *, drop_market_columns: bool = False) -> None:
    await _check(old, new, drop_market_columns)
    print("Có thể chép.")


async def copy(old: Any, new: Any, *, drop_market_columns: bool = False) -> None:
    columns, rows = await _check(old, new, drop_market_columns)
    async with new.transaction():
        for table, names in columns.items():
            if table == "public.profiles":
                # The trigger on auth.users has just created default profiles.
                await new.execute("DELETE FROM public.profiles")
            if rows[table]:
                places = ", ".join(f"${i}" for i in range(1, len(names) + 1))
                await new.executemany(
                    f"INSERT INTO {table} ({_names(names)}) VALUES ({places})",
                    [tuple(row[name] for name in names) for row in rows[table]],
                )
        print("Đối chiếu:")
        if await _differences(new, columns, rows):
            raise Refused("Dữ liệu chép sang không khớp. Đã hủy, project mới vẫn trống.")
    _report_drive_tokens(rows["public.user_drive_credentials"])
    print("Đã chép xong.")


async def verify(old: Any, new: Any) -> None:
    await _require_revisions(old, new)
    columns, source = await _load(old, new)
    rows = transform(source)
    print("Đối chiếu:")
    different = await _differences(new, columns, rows)
    _report_drive_tokens(await _read(new, "public.user_drive_credentials", ("user_id", "encrypted_refresh_token")))
    if different:
        raise Refused("Hai bên khác nhau. Điều này là bình thường nếu có người dùng app sau khi chép.")
    print("Hai bên khớp nhau.")


async def reset(old: Any, new: Any) -> None:
    await _require_revisions(old, new)
    tables = ", ".join(table for table in TABLES if table.startswith("public."))
    async with new.transaction():
        await new.execute(f"TRUNCATE {tables}")
        await new.execute("DELETE FROM auth.users")
    print("Đã làm trống project mới.")


async def _with_both(command: Any, old_url: str, new_url: str) -> None:
    old = await connect(old_url)
    try:
        new = await connect(new_url)
        try:
            await command(old, new)
        finally:
            await close(new)
    finally:
        await close(old)


async def _require_empty_project(new_url: str) -> None:
    new = await connect(new_url)
    try:
        if await _revision(new) is None and await new.fetchval(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
        ):
            raise Refused("Project mới đã có bảng khác. Hãy dùng một project trống.")
    finally:
        await close(new)


def migrate(new_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    asyncio.run(_require_empty_project(new_url))
    # alembic/env.py reads the address from the same settings object.
    settings.DATABASE_URL = new_url
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "backend" / "alembic.ini")), "head")
    print("Project mới đã có đủ bảng.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chép dữ liệu của nhóm sang project Supabase mới.")
    parser.add_argument("command", choices=("migrate", "check", "copy", "verify", "reset"))
    parser.add_argument("--project-ref", default="", help="Mã project mới, bắt buộc với reset")
    parser.add_argument(
        "--drop-market-columns", action="store_true", help="Chấp nhận bỏ giọng cũ lưu trong bảng thị trường"
    )
    args = parser.parse_args(argv)
    try:
        old_url, new_url = addresses(os.environ)
        if args.command == "migrate":
            migrate(new_url)
            return 0
        if args.command == "reset" and args.project_ref != project_ref(new_url):
            raise Refused("Mã project không khớp với project mới. Không xóa gì.")
        options = {"drop_market_columns": args.drop_market_columns}
        commands = {
            "check": partial(check, **options), "copy": partial(copy, **options), "verify": verify, "reset": reset,
        }
        asyncio.run(_with_both(commands[args.command], old_url, new_url))
        return 0
    except Refused as reason:
        print(f"Dừng lại: {reason}")
    except Exception as error:
        # The message may quote a row or the address, so only names and the SQL code are shown.
        cause = getattr(error, "orig", None) or error
        names = (getattr(cause, name, None) for name in ("sqlstate", "table_name", "constraint_name"))
        place = " ".join(filter(None, names))
        print(f"Dừng lại vì lỗi {type(error).__name__} {place}".rstrip())
    return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
