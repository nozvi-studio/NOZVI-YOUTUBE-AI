"""Tests for scripts/copy_to_new_supabase.py. No real database is touched."""

import asyncio
from datetime import datetime, timezone
import re
from uuid import UUID, uuid4

import pytest

from backend.app.shared import token_crypto
from scripts import copy_to_new_supabase as copier

KEY = "a1" * 32
OLD_URL = "postgresql://postgres.oldref:old-password@pooler.example:5432/postgres"
NEW_URL = "postgresql://postgres.newref:new-password@pooler.example:5432/postgres"
OWNER, MATE = uuid4(), uuid4()


def _day(day):
    return datetime(2026, 12, day, tzinfo=timezone.utc)


def _market(code="KR", *, active=True, updated=1, **values):
    empty = {name: "" for name in copier.DROPPED_MARKET_COLUMNS if name != "tts_climax_config"}
    return {
        "id": uuid4(), "user_id": OWNER, "code": code, "name": code, "is_active": active,
        "updated_at": _day(updated), **empty, "tts_climax_config": None, **values,
    }


def _term(market_id, source="林动", user_id=OWNER):
    return {"id": uuid4(), "user_id": user_id, "market_id": market_id, "source_term": source, "target_term": "Lam"}


class _Database:
    """Stands in for an asyncpg connection: stores rows per table and records statements."""

    def __init__(self, tables, *, revision, generated=()):
        self.tables = {name: list(tables.get(name, ())) for name in copier.TABLES}
        self.columns = {name: set().union(*(row.keys() for row in tables.get(name, ()))) for name in copier.TABLES}
        self.revision, self.generated = revision, set(generated)
        self.statements, self.transactions, self.rolled_back = [], [], False

    def transaction(self, **options):
        self.transactions.append(options)
        database = self

        class _Transaction:
            async def __aenter__(self):
                self.saved = {name: list(rows) for name, rows in database.tables.items()}

            async def __aexit__(self, error, *_):
                if error:
                    database.tables, database.rolled_back = self.saved, True

        return _Transaction()

    async def fetchval(self, sql, *_args):
        self.statements.append(sql)
        if "to_regclass" in sql:
            return self.revision and "alembic_version"
        if "alembic_version" in sql:
            return self.revision
        return len(self.tables[re.search(r"FROM (\S+)", sql).group(1)])

    async def fetch(self, sql, *args):
        self.statements.append(sql)
        if "pg_attribute" in sql:
            return [{"name": n, "writable": n not in self.generated} for n in sorted(self.columns[args[0]])]
        names = [name.strip('" ') for name in re.search(r"SELECT (.*?) FROM", sql).group(1).split(",")]
        table = re.search(r"FROM (\S+)", sql).group(1)
        return [{name: row.get(name) for name in names} for row in self.tables[table]]

    async def executemany(self, sql, rows):
        self.statements.append(sql)
        table, names = re.match(r"INSERT INTO (\S+) \((.*?)\)", sql).groups()
        names = [name.strip('" ') for name in names.split(",")]
        self.tables[table] += [dict(zip(names, row)) for row in rows]
        if table == "auth.users":  # the trigger of the new project
            self.tables["public.profiles"] += [{"id": row[names.index("id")], "role": "member"} for row in rows]

    async def execute(self, sql, *_args):
        self.statements.append(sql)
        if sql.startswith("DELETE FROM"):
            self.tables[sql.split()[2]] = []
        if sql.startswith("TRUNCATE"):
            for name in re.findall(r"public\.\w+", sql):
                self.tables[name] = []


def _old_rows():
    used, copy = _market(updated=5), _market(updated=9, active=False, user_id=MATE)
    token = token_crypto.encrypt_refresh_token("refresh-secret", str(OWNER), KEY)
    return {
        "auth.users": [
            {"id": OWNER, "email": "owner@example.test", "encrypted_password": "hash-1", "confirmed_at": _day(1)},
            {"id": MATE, "email": "mate@example.test", "encrypted_password": "hash-2", "confirmed_at": _day(1)},
        ],
        "auth.identities": [{"id": uuid4(), "user_id": OWNER, "identity_data": "{}"}],
        "public.profiles": [
            {"id": OWNER, "email": "owner@example.test", "role": "admin"},
            {"id": MATE, "email": "mate@example.test", "role": "member"},
        ],
        "public.user_drive_credentials": [{"user_id": OWNER, "encrypted_refresh_token": token}],
        "public.markets": [used, copy],
        "public.translation_glossary_terms": [_term(copy["id"])],
        "public.market_global_config": [{"id": 1, "tts_provider": "omnivoice", "omnivoice_api_key": "old-key"}],
        "public.api_usage_logs": [{"id": uuid4(), "user_id": MATE, "market_id": copy["id"], "cost_usd": 0.5}],
        "public.job_runs": [{"id": uuid4(), "video_name": "clip"}],
        "public.worker_machines": [
            {"machine_id": uuid4(), "user_id": OWNER, "name": "PC"},
            {"machine_id": None, "user_id": MATE, "name": None},
        ],
    }


def _new_database(old_rows, **options):
    """An empty project after the baseline migration."""
    new = _Database({}, revision="1001_baseline", generated=("confirmed_at",), **options)
    for name, rows in old_rows.items():
        new.columns[name] = set().union(*(row.keys() for row in rows))
    new.columns["public.markets"] -= set(copier.DROPPED_MARKET_COLUMNS)
    new.columns["public.markets"].add("previous_ids")
    new.columns["public.market_global_config"].discard("omnivoice_api_key")
    return new


@pytest.fixture
def databases():
    rows = _old_rows()
    return _Database(rows, revision="0028_remove_edge_tts_default"), _new_database(rows)


@pytest.fixture
def run(databases, monkeypatch):
    """Run one command of the script against the two fake databases."""
    old, new = databases
    monkeypatch.setenv("OLD_DATABASE_URL", OLD_URL)
    monkeypatch.setenv("NEW_DATABASE_URL", NEW_URL)
    monkeypatch.setattr(copier.settings, "TOKEN_ENCRYPTION_KEY", KEY)

    async def connect(url):
        return {OLD_URL: old, NEW_URL: new}[url]

    async def close(_connection):
        return None

    monkeypatch.setattr(copier, "connect", connect)
    monkeypatch.setattr(copier, "close", close)
    return lambda *args: copier.main(list(args))


def test_keeps_the_market_in_use_and_remembers_the_others():
    oldest, used, paused = _market(updated=1), _market(updated=5), _market(updated=9, active=False)
    vi = _market("vi ", active=False)
    kept, moved = copier.plan_markets([oldest, used, paused, vi])
    assert {m["code"]: m["id"] for m in kept} == {"KR": used["id"], "VI": vi["id"]}
    assert kept[0]["previous_ids"] == sorted([str(oldest["id"]), str(paused["id"])])
    assert kept[1]["previous_ids"] == []
    assert moved == {oldest["id"]: used["id"], paused["id"]: used["id"], used["id"]: used["id"], vi["id"]: vi["id"]}


def test_only_writable_columns_both_sides_have_are_copied():
    assert copier.shared_columns({"id": True, "gone": True, "confirmed_at": False},
                                 {"id": True, "confirmed_at": False, "added": True}) == ["id"]


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"DATABASE_URL": OLD_URL, "NEW_DATABASE_URL": NEW_URL}, (OLD_URL, NEW_URL)),
        ({"OLD_DATABASE_URL": OLD_URL, "DATABASE_URL": NEW_URL}, (OLD_URL, NEW_URL)),
    ],
)
def test_addresses_before_and_after_this_machine_switches(env, expected):
    assert copier.addresses(env) == expected


@pytest.mark.parametrize(
    "new_url",
    [OLD_URL, "postgresql://postgres:x@db.oldref.supabase.co:5432/postgres", ""],
)
def test_blocks_when_both_addresses_are_the_same(new_url):
    with pytest.raises(copier.Refused):
        copier.addresses({"DATABASE_URL": OLD_URL, "NEW_DATABASE_URL": new_url})


def test_copies_everything_the_team_still_uses(run, databases):
    old, new = databases
    before = {name: list(rows) for name, rows in old.tables.items()}
    assert run("copy") == 0
    used, paused = before["public.markets"]

    assert new.tables["auth.users"][0]["encrypted_password"] == "hash-1"
    assert "confirmed_at" not in new.tables["auth.users"][0]
    assert new.tables["public.profiles"] == before["public.profiles"]
    assert new.tables["public.user_drive_credentials"] == before["public.user_drive_credentials"]
    (market,) = new.tables["public.markets"]
    assert (market["id"], market["previous_ids"]) == (used["id"], f'["{paused["id"]}"]')
    # Costs and terms follow the kept market.
    assert new.tables["public.api_usage_logs"][0]["market_id"] == used["id"]
    assert new.tables["public.translation_glossary_terms"][0]["market_id"] == used["id"]
    assert "omnivoice_api_key" not in new.tables["public.market_global_config"][0]
    assert [row["name"] for row in new.tables["public.worker_machines"]] == ["PC"]
    assert new.tables["public.transvoice_event_logs"] == []
    assert run("verify") == 0


def test_the_old_side_is_only_read(run, databases):
    old, _new = databases
    for command in ("check", "copy", "verify"):
        run(command)
    run("reset", "--project-ref", "newref")
    assert old.transactions and all(options["readonly"] for options in old.transactions)
    assert all(sql.lstrip().startswith("SELECT") for sql in old.statements)


def test_check_writes_nothing(run, databases):
    assert run("check") == 0
    assert all(sql.lstrip().startswith("SELECT") for sql in databases[1].statements)


def test_blocks_when_the_new_side_is_not_empty(run, databases):
    databases[1].tables["public.job_runs"] = [{"id": uuid4()}]
    assert run("copy") == 1
    assert databases[1].tables["auth.users"] == []


@pytest.mark.parametrize("revision", [None, "0028_remove_edge_tts_default"])
def test_blocks_when_the_new_side_is_not_ready(run, databases, revision):
    databases[1].revision = revision
    assert run("copy") == 1
    assert run("reset", "--project-ref", "newref") == 1
    assert not [sql for sql in databases[1].statements if not sql.lstrip().startswith("SELECT")]


@pytest.mark.parametrize("values", [{"tts_ref_audio_male": "a.wav"}, {"tts_climax_config": '{"gainDb": 4}'}])
def test_blocks_when_a_dropped_column_has_data(run, databases, values):
    databases[0].tables["public.markets"][0].update(values)
    assert run("copy") == 1
    assert databases[1].tables["auth.users"] == []


def test_dropped_columns_are_left_behind_only_on_request(run, databases):
    databases[0].tables["public.markets"][0]["tts_voice_male"] = "ko-KR-InJoonNeural"
    assert run("copy") == 1
    assert run("copy", "--drop-market-columns") == 0
    assert "tts_voice_male" not in databases[1].tables["public.markets"][0]


def test_sql_errors_show_their_code(run, databases, monkeypatch, capsys):
    class Failure(Exception):
        sqlstate = "42501"

    async def fails(*_args):
        raise Failure("permission denied for owner@example.test")

    monkeypatch.setattr(databases[1], "executemany", fails)
    assert run("copy") == 1
    output = capsys.readouterr().out
    assert "42501" in output and "example.test" not in output


def test_duplicate_terms_after_merging_are_reported(run, databases, capsys):
    old, new = databases
    used, paused = old.tables["public.markets"]
    old.tables["public.translation_glossary_terms"] = [_term(used["id"], "Lin"), _term(paused["id"], "lin")]
    assert run("copy") == 1
    output = capsys.readouterr().out
    assert "thuật ngữ" in output and "KR: lin" in output
    assert new.tables["auth.users"] == []


def test_a_failed_copy_leaves_the_new_side_empty_and_prints_no_details(run, databases, monkeypatch, capsys):
    new = databases[1]
    insert = new.executemany

    async def failing(sql, rows):
        if "job_runs" in sql:
            raise RuntimeError("Key (email)=(owner@example.test) already exists")
        await insert(sql, rows)

    monkeypatch.setattr(new, "executemany", failing)
    assert run("copy") == 1
    assert new.rolled_back and new.tables["auth.users"] == []
    output = capsys.readouterr()
    assert "example.test" not in output.out + output.err


def test_verify_notices_a_changed_row(run, databases):
    run("copy")
    databases[1].tables["public.profiles"][0]["role"] = "member"
    assert run("verify") == 1


def test_nothing_personal_is_printed(run, capsys):
    for args in (("check",), ("copy",), ("verify",), ("reset", "--project-ref", "newref")):
        run(*args)
    output = capsys.readouterr()
    for secret in ("example.test", "password", "refresh-secret", "hash-1", "old-key", "pooler.example"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("ref", ["oldref", "other", ""])
def test_reset_needs_the_matching_project(run, databases, ref):
    run("copy")
    assert run("reset", "--project-ref", ref) == 1
    assert databases[1].tables["auth.users"]


def test_reset_empties_the_new_project(run, databases):
    run("copy")
    assert run("reset", "--project-ref", "newref") == 0
    assert not any(databases[1].tables[name] for name in copier.TABLES if name != "auth.identities")
    assert not any("oldref" in sql for sql in databases[1].statements)
