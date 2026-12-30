"""The character table of a film: how it is stored, built once, and used by every episode."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from backend.app.core import local_db
from backend.app.modules.translation import claude_client, film_extraction, translation_providers
from backend.app.modules.translation import film_characters as fc
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue

KR = uuid4()
LAM = {"source": "林动", "target": "Lâm Động", "gender": "male", "address": "xưng huynh", "isNew": False}
TRUC = {"source": "青竹", "target": "Thanh Trúc", "gender": "female", "address": "", "isNew": False}


@pytest.fixture
def review_first(monkeypatch):
    """The first table waits for the user's approval."""
    monkeypatch.setattr(fc, "REVIEW_FIRST_TABLE", True)


def _found(*rows):
    return [{**row, "isNew": False} for row in rows]


@pytest_asyncio.fixture
async def film():
    async with local_db.LocalAsyncSessionLocal() as db:
        row = await fc.create_film(db, "Võ Động Càn Khôn")
    yield row.id
    await local_db.dispose_local_engine()


async def _save(film, rows, version, approve=True):
    return await fc.save_table(film, KR, "KR", rows, version, approve=approve)


async def _add(film, rows, task=None, digest="h"):
    return await fc.add_found(film, KR, "KR", rows, task_id=task or uuid4(), srt_hash=digest)


@pytest.mark.asyncio
async def test_only_one_of_many_claims_wins(film):
    claims = await asyncio.gather(*(fc.try_claim(film, KR, "KR") for _ in range(10)))
    assert len([c for c in claims if c]) == 1


@pytest.mark.asyncio
async def test_a_claim_ends_by_release_or_by_time(film, monkeypatch):
    first = await fc.try_claim(film, KR, "KR")
    await fc.release_claim(film, KR, uuid4())
    assert await fc.try_claim(film, KR, "KR") is None
    await fc.release_claim(film, KR, first)
    second = await fc.try_claim(film, KR, "KR")
    assert second

    now = fc.time.time()
    monkeypatch.setattr(fc.time, "time", lambda: now + fc.CLAIM_SECONDS + 1)
    assert not (await fc.load_table(film, KR)).claimed
    third = await fc.try_claim(film, KR, "KR")
    assert third
    # The one that was too slow can no longer hold it.
    assert not await fc.renew_claim(film, KR, second)
    assert await fc.renew_claim(film, KR, third)


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_the_first_result_waits_for_review(film):
    assert await fc.load_table(film, KR) is None
    table = await _add(film, _found(LAM, LAM, TRUC))
    assert (table.status, [r["source"] for r in table.rows]) == ("review", ["林动", "青竹"])
    assert not any(row["isNew"] for row in table.rows)


@pytest.mark.asyncio
async def test_a_film_without_characters_does_not_wait(film):
    assert (await _add(film, [])).status == "ready"


@pytest.mark.asyncio
async def test_later_episodes_only_add(film):
    await _add(film, _found(LAM, TRUC))
    edited = {**LAM, "target": "Lin Dong"}
    table = await _save(film, [edited], (await fc.load_table(film, KR)).version)
    assert table.status == "ready"

    task = uuid4()
    late = {**LAM, "source": "应欢欢", "target": "Ứng Hoan Hoan"}
    table = await _add(film, _found({**LAM, "target": "khác"}, TRUC, late), task=task, digest="abc")
    # The approved row is unchanged, the removed one stays away, the new one is marked.
    assert table.rows == [edited, {**late, "isNew": True}]
    assert table.scanned[str(task)] == "abc"
    assert not any(r["isNew"] for r in (await _save(film, table.rows, table.version)).rows)


@pytest.mark.asyncio
async def test_a_removed_character_can_be_added_back_by_hand(film):
    table = await _save(film, [LAM, TRUC], 0)
    table = await _save(film, [LAM], table.version)
    table = await _save(film, [LAM, TRUC], table.version)
    table = await _save(film, [TRUC], table.version)
    assert [r["source"] for r in (await _add(film, _found(LAM, TRUC))).rows] == ["青竹"]


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_saving_without_approval_keeps_the_episodes_waiting(film):
    table = await _add(film, _found(LAM))
    table = await _save(film, [LAM, TRUC], table.version, approve=False)
    assert (table.status, len(table.rows)) == ("review", 2)
    # A table made before any episode was read needs no approval.
    async with local_db.LocalAsyncSessionLocal() as db:
        other = await fc.create_film(db, "Phim khác")
    assert (await _save(other.id, [LAM], 0, approve=False)).status == "ready"


@pytest.mark.asyncio
async def test_an_old_version_changes_nothing(film):
    table = await _add(film, _found(LAM))
    with pytest.raises(fc.TableChanged):
        await _save(film, [TRUC], table.version - 1)
    assert (await fc.load_table(film, KR)).rows == [LAM]


@pytest.mark.asyncio
async def test_saving_and_adding_at_once_lose_nothing(film):
    table = await _save(film, [LAM], 0)
    late = [{**LAM, "source": f"人{i}"} for i in range(6)]
    results = await asyncio.gather(
        _save(film, [{**LAM, "target": "mới"}], table.version),
        *(_add(film, _found(row)) for row in late),
        return_exceptions=True,
    )
    final = {r["source"]: r["target"] for r in (await fc.load_table(film, KR)).rows}
    assert set(final) == {"林动", *(row["source"] for row in late)}
    saved = not isinstance(results[0], fc.TableChanged)
    assert final["林动"] == ("mới" if saved else "Lâm Động")


@pytest.mark.asyncio
async def test_the_table_stops_growing_at_the_limit(film):
    many = [{**LAM, "source": f"人{i}"} for i in range(fc.MAX_ROWS + 5)]
    assert len((await _add(film, _found(*many))).rows) == fc.MAX_ROWS


@pytest.mark.asyncio
async def test_one_film_per_name(film):
    async with local_db.LocalAsyncSessionLocal() as db:
        assert (await fc.create_film(db, "  võ động  CÀN khôn ")).id == film
        other = await fc.create_film(db, "Phim 1.5")
        assert (await fc.rename_film(db, other.id, "Phim 2")).name == "Phim 2"
        with pytest.raises(fc.FilmNameTaken):
            await fc.rename_film(db, other.id, "Võ Động Càn Khôn")
        assert [f.name for f in await fc.list_films(db)] == ["Phim 2", "Võ Động Càn Khôn"]


@pytest.mark.asyncio
async def test_an_existing_database_gets_the_new_column(tmp_path):
    engine = local_db.create_sqlite_local_engine(tmp_path / "old.db")
    async with engine.begin() as conn:
        for statement in local_db._LOCAL_DDL_STATEMENTS:
            if "films" not in statement:
                await conn.execute(text(statement.replace("film_id CHAR(32),", "")))
    await local_db.init_sqlite_schema(engine)
    async with engine.begin() as conn:
        columns = {row[1] for row in (await conn.execute(text("PRAGMA table_info(dub_tasks)"))).fetchall()}
    await engine.dispose()
    assert "film_id" in columns


def test_the_prompt_names_only_characters_of_the_episode():
    block = fc.render_block([LAM, TRUC], "林动来了")
    assert '- "林动" => "Lâm Động" (nam; xưng hô: xưng huynh)' in block
    assert "Thanh Trúc" not in block
    assert '- "青竹" => "Thanh Trúc" (nữ)' in fc.render_block([TRUC], "青竹")
    assert '- "青竹" => "Thanh Trúc"' == fc.render_block([{**TRUC, "gender": "unknown"}], "青竹").splitlines()[-1]
    assert fc.render_block([LAM], "没有") == ""


# --- Reading the characters with AI ---


def _cues(*texts):
    return [SrtCue(i, "00:00:01,000", "00:00:02,000", t) for i, t in enumerate(texts, 1)]


class _Reader:
    """A provider chain that answers each part from a list and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def call(self, _client, *, system_prompt, user_payload, tool):
        assert tool is film_extraction.CHARACTER_TOOL
        self.asked.append((system_prompt, user_payload))
        answer = self.answers.pop(0) if self.answers else []
        if isinstance(answer, Exception):
            raise answer
        return answer, 1, 1, 0, 0


def _raw(source, target="x", gender="male", address=""):
    return {"source": source, "target": target, "gender": gender, "address": address}


def _extract(cues, chain, **kwargs):
    options = {"known": [], "glossary": [], "speaker_roles": {}, "should_stop": _never, **kwargs}
    return asyncio.run(
        film_extraction.extract_characters(cues, target_language="Tiếng Hàn", chain=chain, **options)
    )


async def _never():
    return False


def test_a_long_episode_is_read_in_parts_that_know_the_earlier_ones():
    chain = _Reader([_raw("林动", "Lâm Động")], [_raw("青竹")], [])
    found = _extract(_cues(*(["林动来了", "青竹来了"] * 450)), chain)
    assert [r["source"] for r in found] == ["林动", "青竹"]
    assert len(chain.asked) == 3
    assert "Lâm Động" not in chain.asked[0][1]
    assert "Lâm Động" in chain.asked[1][1]
    assert "Tiếng Hàn" in chain.asked[0][0]


def test_answers_that_cannot_be_used_are_dropped():
    chain = _Reader([
        _raw("林动", " Lâm \n Động ", gender="?", address=" gọi\nhuynh "), _raw("林动", "khác"), _raw("不在", "x"),
        _raw("青竹", ""), _raw("", "x"), _raw("来", "x" * 121), {"source": "青竹"}, {"source": 5, "target": 6},
    ])
    assert _extract(_cues("林动来了", "青竹"), chain) == [
        {"source": "林动", "target": "Lâm Động", "gender": "unknown", "address": "gọi huynh", "isNew": False}
    ]


def test_the_glossary_decides_a_translation():
    chain = _Reader([_raw("林动", "Rin Dong")])
    glossary = [SimpleNamespace(source_term="林动", target_term="Lâm Động")]
    assert _extract(_cues("林动来了"), chain, glossary=glossary)[0]["target"] == "Lâm Động"
    assert "Lâm Động" in chain.asked[0][1]


def test_known_speakers_are_shown_to_the_model():
    chain = _Reader([])
    _extract(_cues("你好", "再见"), chain, speaker_roles={2: "Nữ"})
    assert "[Nữ] 再见" in chain.asked[0][1]


def test_reading_can_be_stopped_between_parts():
    async def stop():
        return len(chain.asked) == 1

    chain = _Reader([_raw("林动")], [])
    with pytest.raises(TranslationPausedError):
        _extract(_cues(*(["林动"] * 900)), chain, should_stop=stop)
    assert len(chain.asked) == 1


@pytest.mark.parametrize("name", ["anthropic", "openai", "gemini"])
def test_every_provider_sends_and_reads_the_character_tool(name):
    rows = [_raw("林动")]
    bodies = []

    def answer(request):
        body = json.loads(request.content)
        bodies.append(json.dumps(body))
        used = "submit_characters" if "submit_characters" in bodies[-1] else "submit_srt_translations"
        args = {"items": rows}
        return httpx.Response(200, json={
            "anthropic": {"content": [{"type": "tool_use", "name": used, "input": args}]},
            "openai": {"choices": [{"message": {"tool_calls": [
                {"function": {"name": used, "arguments": json.dumps(args)}}]}}]},
            "gemini": {"candidates": [{"content": {"parts": [{"functionCall": {"name": used, "args": args}}]}}]},
        }[name])

    async def run(**kwargs):
        config = translation_providers.TranslationProviderConfig(name, "k", "m", 1, 1)
        chain = claude_client.build_translation_chain([config])
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return (await chain.call(client, system_prompt="s", user_payload="u", **kwargs))[0]

    assert asyncio.run(run(tool=film_extraction.CHARACTER_TOOL)) == rows
    assert "submit_srt_translations" not in bodies[0]
    assert asyncio.run(run()) == rows
    assert "submit_srt_translations" in bodies[1] and "submit_characters" not in bodies[1]
