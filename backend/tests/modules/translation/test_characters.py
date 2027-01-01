"""The names of one subtitle file: reading them with AI, the CSV table, and when it is read again."""

import asyncio
import codecs
import json
import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from backend.app.core import config as config_module
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.translation import characters, characters_csv, claude_client, translation_providers
from backend.app.modules.translation.translation_state import TranslationPausedError
from backend.app.shared.srt_utils import SrtCue

LAM = {"source": "林动", "target": "Lâm Động", "gender": "male", "address": "xưng huynh"}
TRUC = {"source": "青竹", "target": "Thanh Trúc", "gender": "female", "address": ""}
ROWS = [
    {"source": "林动", "target": "Lâm Động", "gender": "male", "address": 'Gọi 青竹 là "muội",\nxưng huynh'},
    {"source": "=1+1", "target": "-Bà", "gender": "female", "address": "@x"},
    {"source": "'青竹", "target": "+a; b", "gender": "unknown", "address": ""},
]


def _again(text):
    return characters_csv.parse_table(codecs.BOM_UTF8 + text.encode())


def test_a_table_comes_back_unchanged():
    data = characters_csv.render_table(ROWS)
    assert data.startswith(codecs.BOM_UTF8)
    assert characters_csv.parse_table(data) == ROWS


def test_no_cell_is_a_formula():
    lines = characters_csv.render_table(ROWS).decode("utf-8-sig")
    assert "\r\n'=1+1,'-Bà,Nữ,'@x\r\n" in lines


@pytest.mark.parametrize("delimiter", [";", "\t"])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-8", "utf-16"])
def test_files_saved_by_excel_are_read(delimiter, encoding):
    text = f"Tên gốc{delimiter}Tên dịch{delimiter}Giới tính{delimiter}Xưng hô\r\n林动{delimiter}Lâm Động{delimiter}nam{delimiter}\r\n{delimiter * 3}\r\n"
    assert characters_csv.parse_table(text.encode(encoding)) == [
        {"source": "林动", "target": "Lâm Động", "gender": "male", "address": ""}
    ]


@pytest.mark.parametrize("data", [
    b"", b"\x00\x01", "a,b\r\n1,2".encode(), "Tên gốc,Tên dịch,Giới tính,Xưng hô\r\nLâm".encode("cp1258", "replace"),
    codecs.BOM_UTF8 + "Tên gốc,Tên dịch,Giới tính,Xưng hô\r\n??,Lin Dong,Nam,".encode(),
    codecs.BOM_UTF8 + ("Tên gốc,Tên dịch,Giới tính,Xưng hô\r\n" + "".join(f"人{i},a,,\r\n" for i in range(301))).encode(),
    b"a" * (characters_csv.MAX_FILE_BYTES + 1),
])
def test_other_files_are_refused_with_a_reason(data):
    with pytest.raises(characters_csv.CsvError) as error:
        characters_csv.parse_table(data)
    assert str(error.value)


def test_the_scanner_does_not_take_the_table_for_a_subtitle():
    root = characters_csv.Path(config_module.settings.MEDIA_DATA_DIR)
    (root / "Tap 1").mkdir(parents=True)
    (root / "Tap 1" / "Tap 1.mp4").write_bytes(b"v")
    characters_csv.write_table(root / "Tap 1" / "Tap 1.KR.csv", ROWS)
    folder = local_data_scanner.scan_local_data_folders(root, known_market_codes={"KR"})["tap 1"]
    assert (folder.source_video.name, folder.original_srt, folder.translated_srts) == ("Tap 1.mp4", None, {})


def test_the_prompt_names_only_characters_of_the_episode():
    block = characters.render_block([LAM, TRUC], "林动来了")
    assert '- "林动" => "Lâm Động" (nam; xưng hô: xưng huynh)' in block
    assert "Thanh Trúc" not in block
    assert '- "青竹" => "Thanh Trúc" (nữ)' in characters.render_block([TRUC], "青竹")
    assert '- "青竹" => "Thanh Trúc"' == characters.render_block([{**TRUC, "gender": "unknown"}], "青竹").splitlines()[-1]
    assert characters.render_block([LAM], "没有") == ""


# --- Reading the characters with AI ---


def _cues(*texts):
    return [SrtCue(i, "00:00:01,000", "00:00:02,000", t) for i, t in enumerate(texts, 1)]


class _Reader:
    """A provider chain that answers each part from a list and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def call(self, _client, *, system_prompt, user_payload, tool):
        assert tool is characters.CHARACTER_TOOL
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
        characters.extract_characters(cues, target_language="Tiếng Hàn", chain=chain, **options)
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
        {"source": "林动", "target": "Lâm Động", "gender": "unknown", "address": "gọi huynh"}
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

    assert asyncio.run(run(tool=characters.CHARACTER_TOOL)) == rows
    assert "submit_srt_translations" not in bodies[0]
    assert asyncio.run(run()) == rows
    assert "submit_srt_translations" in bodies[1] and "submit_characters" not in bodies[1]


# --- When the table is read, used and written ---


@pytest.fixture
def episode(tmp_path, monkeypatch):
    async def no_glossary(*_args):
        return []

    monkeypatch.setattr(characters, "glossary_terms", no_glossary)
    subtitle, table = tmp_path / "Tap 1.srt", tmp_path / "Tap 1.KR.csv"
    subtitle.write_text("x", encoding="utf-8")

    def prepare(chain, *texts, stop=False):
        return asyncio.run(characters.prepare_characters(
            table, subtitle, market=SimpleNamespace(id=uuid4(), target_language="Tiếng Hàn"), cues=_cues(*texts),
            chain=chain, speaker_roles={}, should_stop=lambda: stop,
        ))

    return SimpleNamespace(prepare=prepare, subtitle=subtitle, table=table)


def test_a_table_is_read_once_and_corrections_in_it_are_used(episode):
    chain = _Reader([_raw("林动", "Lâm Động")])
    assert '"林动" => "Lâm Động"' in episode.prepare(chain, "林动来了").block
    rows = characters_csv.parse_table(episode.table.read_bytes())
    characters_csv.write_table(episode.table, [{**rows[0], "target": "Lin Dong"}])
    assert '"林动" => "Lin Dong"' in episode.prepare(chain, "林动来了").block
    assert len(chain.asked) == 1


def test_new_subtitles_only_add_names(episode):
    characters_csv.write_table(episode.table, [{**LAM, "target": "Lin Dong"}])
    later = episode.table.stat().st_mtime + 5
    os.utime(episode.subtitle, (later, later))
    chain = _Reader([_raw("林动", "khác"), _raw("青竹", "Thanh Trúc")])
    block = episode.prepare(chain, "林动来了", "青竹").block
    assert '"林动" => "Lin Dong"' in block and '"青竹" => "Thanh Trúc"' in block
    assert [r["target"] for r in characters_csv.parse_table(episode.table.read_bytes())] == ["Lin Dong", "Thanh Trúc"]


def test_a_failed_reading_or_an_open_file_does_not_stop_the_translation(episode, monkeypatch):
    failed = episode.prepare(_Reader(RuntimeError("down")), "林动来了")
    assert (failed.block, failed.problem) == ("", "down")

    def opened(*_args):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(characters_csv.os, "replace", opened)
    unsaved = episode.prepare(_Reader([_raw("林动", "Lâm Động")]), "林动来了")
    assert "Lâm Động" in unsaved.block and unsaved.problem
    assert [p.name for p in episode.table.parent.iterdir()] == ["Tap 1.srt"]


def test_a_damaged_table_is_reported_and_kept(episode):
    episode.table.write_bytes(b"a,b\n1,2\n")
    with pytest.raises(RuntimeError, match="Tap 1.KR.csv"):
        episode.prepare(_Reader(), "林动来了")
    assert episode.table.read_bytes() == b"a,b\n1,2\n"


def test_a_stop_ends_the_reading(episode):
    with pytest.raises(TranslationPausedError):
        episode.prepare(_Reader([_raw("林动")]), "林动来了", stop=True)
    assert not episode.table.exists()
