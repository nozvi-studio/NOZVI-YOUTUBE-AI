import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid
from uuid import uuid4

import httpx
import pytest

from backend.app.core.config import settings
from backend.app.models.market import Market
from backend.app.models.transvoice import DubTask
from backend.app.modules.translation import srt_translator, translation_providers
from backend.app.shared.market_machine_settings import save_machine_settings
from backend.app.shared.srt_utils import SrtCue
from backend.app.modules.translation.srt_translator import (
    build_task_srt_compare,
    translate_srt_cues_with_claude,
)


class _SingleMarketSession:
    def __init__(self, market: Market | None):
        self._market = market

    async def execute(self, _stmt):
        class _Res:
            def __init__(self, item):
                self._item = item

            def scalar_one_or_none(self):
                return self._item

        return _Res(self._market)


def test_claude_srt_translation_with_mock_transport():
    captured_requests: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "test-key"
        assert request.headers.get("anthropic-version") == "2023-06-01"
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        return httpx.Response(
            200,
            json={
                "id": "msg_test_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_test_1",
                        "name": "submit_srt_translations",
                        "input": {
                            "items": [
                                {"index": 1, "text": "Xin chào mọi người"},
                                {"index": 2, "text": "Ding! Kích hoạt hệ thống"},
                            ]
                        },
                    }
                ],
                "usage": {"input_tokens": 1000, "output_tokens": 200},
            },
        )

    cues = [
        SrtCue(index=1, start="00:00:00,000", end="00:00:02,000", text="大家好"),
        SrtCue(index=2, start="00:00:02,500", end="00:00:04,500", text="叮！系统激活"),
    ]
    transport = httpx.MockTransport(_handler)

    result = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="System prompt test",
            chars_per_second=15.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.10,
            output_cost_per_mtok=0.50,
            transport=transport,
        )
    )

    assert len(captured_requests) == 1
    assert captured_requests[0]["model"] == "claude-haiku-5-5"
    assert "temperature" not in captured_requests[0]
    assert captured_requests[0]["tool_choice"] == {
        "type": "tool",
        "name": "submit_srt_translations",
    }
    assert len(result.cues) == 2
    assert result.cues[0].text == "Xin chào mọi người"
    assert result.cues[1].text == "Ding! Kích hoạt hệ thống"
    assert result.input_tokens == 1000
    assert result.output_tokens == 200
    # 1000 * 0.10 / 1e6 + 200 * 0.50 / 1e6 = 0.0001 + 0.0001 = 0.0002
    assert result.cost_usd == 0.0002


def test_build_task_srt_compare_pairs_original_and_translated(tmp_path: Path):
    video_dir = tmp_path / "tap-1"
    video_dir.mkdir(parents=True, exist_ok=True)
    (video_dir / "tap-1.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\n你好世界\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n太长了\n",
        encoding="utf-8",
    )
    (video_dir / "tap-1.KR.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\n안녕하세요\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n이 문장은 길이가 너무 깁니다\n",
        encoding="utf-8",
    )

    market = Market(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        code="KR",
        name="Hàn Quốc",
        target_language="Tiếng Hàn",
        chars_per_second=8.0,
        lang_notes="",
        tts_speaking_rate=1.0,
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    task = DubTask(
        id=uuid.uuid4(),
        batch_id=uuid.uuid4(),
        user_id=market.user_id,
        file_name="tap-1.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="tap-1",
        resolved_output_folder_id="tap-1",
        target_market_id=market.id,
        status="completed",
        progress_pct=100,
        translate_status="completed",
        translate_progress_pct=100,
        translated_srt_path="tap-1/tap-1.KR.srt",
        attempts=1,
        max_attempts=3,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    res = asyncio.run(
        build_task_srt_compare(
            task,
            _SingleMarketSession(market),  # type: ignore[arg-type]
            data_dir=tmp_path,
        )
    )
    assert res.has_original_srt is True
    assert res.has_translated_srt is True
    assert res.market_code == "KR"
    assert len(res.cues) == 2
    assert res.cues[0].original_text == "你好世界"
    assert res.cues[0].translated_text == "안녕하세요"
    assert res.cues[0].max_chars == 16
    assert res.cues[0].over_budget is False
    assert res.cues[1].max_chars == 8
    assert res.cues[1].over_budget is True


def test_translation_cache_resume_coalesces_progress_and_survives_progress_error(
    tmp_path: Path,
):
    cues = [
        SrtCue(
            index=i,
            start=f"00:00:{i:02d},000",
            end=f"00:00:{i:02d},900",
            text=f"台词 {i}",
        )
        for i in range(1, 11)
    ]
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    for batch_idx in range(10):
        cue_idx = batch_idx + 1
        (cache_dir / f"batch_{batch_idx:05d}.json").write_text(
            json.dumps({str(cue_idx): f"Translated {cue_idx}"}),
            encoding="utf-8",
        )

    progress_calls: list[int] = []

    async def _failing_progress(pct: int) -> None:
        progress_calls.append(pct)
        raise TimeoutError("QueuePool limit reached")

    def _never_called(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("Claude API must not be called when all batches are cached")

    result = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="System prompt test",
            chars_per_second=15.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.10,
            output_cost_per_mtok=0.50,
            batch_size=1,
            on_progress=_failing_progress,
            transport=httpx.MockTransport(_never_called),
            cache_dir=cache_dir,
        )
    )

    assert len(progress_calls) == 1
    assert progress_calls == [95]
    assert [c.text for c in result.cues] == [f"Translated {i}" for i in range(1, 11)]


def test_translation_live_progress_is_throttled_and_best_effort():
    cues = [
        SrtCue(
            index=i,
            start=f"00:00:{i:02d},000",
            end=f"00:00:{i:02d},900",
            text=f"句子 {i}",
        )
        for i in range(1, 26)
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_text = body["messages"][0]["content"]
        items_json = user_text.split("\n\n", 1)[1]
        items = json.loads(items_json)
        return httpx.Response(
            200,
            json={
                "id": "msg_batch",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_batch",
                        "name": "submit_srt_translations",
                        "input": {
                            "items": [
                                {"index": it["index"], "text": f"OK {it['index']}"}
                                for it in items
                            ]
                        },
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    progress_calls: list[int] = []

    async def _progress(pct: int) -> None:
        progress_calls.append(pct)
        if pct == 95:
            raise TimeoutError("Transient pool timeout at 95%")

    result = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="System prompt test",
            chars_per_second=15.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.10,
            output_cost_per_mtok=0.50,
            batch_size=1,
            concurrency=1,
            on_progress=_progress,
            transport=httpx.MockTransport(_handler),
        )
    )

    assert len(result.cues) == 25
    assert result.cues[0].text == "OK 1"
    assert result.cues[-1].text == "OK 25"
    assert 1 <= len(progress_calls) < 25
    assert progress_calls[-1] == 95


def test_translation_completes_over_budget_condense_per_batch_without_5pct_convoy(
    tmp_path: Path,
):
    cues = [
        SrtCue(
            index=i,
            start=f"00:00:{i:02d},000",
            end=f"00:00:{i:02d},500",
            text=f"台词 {i}",
        )
        for i in range(1, 5)
    ]
    call_log: list[tuple[str, int]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_text = body["messages"][0]["content"]
        is_condense = "rút gọn" in user_text
        items_json = user_text.split("\n\n", 1)[1]
        items = json.loads(items_json)
        idx = items[0]["index"]
        call_log.append(("condense" if is_condense else "pass1", idx))
        text_out = f"Short {idx}" if is_condense else ("Very long over-budget translation text " * 3)
        return httpx.Response(
            200,
            json={
                "id": f"msg_{idx}",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {
                        "type": "tool_use",
                        "id": f"toolu_{idx}",
                        "name": "submit_srt_translations",
                        "input": {"items": [{"index": idx, "text": text_out}]},
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    progress_events: list[int] = []

    async def _progress(pct: int) -> None:
        progress_events.append(pct)

    cache_dir = tmp_path / "cache"
    result = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="System prompt test",
            chars_per_second=10.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.10,
            output_cost_per_mtok=0.50,
            batch_size=1,
            concurrency=1,
            on_progress=_progress,
            transport=httpx.MockTransport(_handler),
            cache_dir=cache_dir,
        )
    )

    assert call_log == [
        ("pass1", 1),
        ("condense", 1),
        ("pass1", 2),
        ("condense", 2),
        ("pass1", 3),
        ("condense", 3),
        ("pass1", 4),
        ("condense", 4),
    ]
    assert progress_events[0] > 5
    assert progress_events[-1] == 95
    assert [c.text for c in result.cues] == ["Short 1", "Short 2", "Short 3", "Short 4"]


FIRST_PASS = "딱 어울리겠다 정말요 진짜 예쁘다"  # 17 chars: over the 6-char budget's condense threshold (14)


def test_condensed_text_in_wrong_language_keeps_first_pass_text(tmp_path: Path):
    # A condense reply that drifted into Chinese must not replace a correct Korean line.
    cues = [
        SrtCue(index=1, start="00:00:01,000", end="00:00:01,800", text="正好可以搭配上"),
        SrtCue(index=2, start="00:00:01,840", end="00:00:03,000", text="哎呀拿着吧"),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_text = body["messages"][0]["content"]
        if "rút gọn" in user_text:
            out = [{"index": 1, "text": "正好搭配"}]
        else:
            out = [{"index": 1, "text": FIRST_PASS}, {"index": 2, "text": "받아요"}]
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {"type": "tool_use", "id": "toolu_1", "name": "submit_srt_translations", "input": {"items": out}}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    result = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="System prompt test",
            chars_per_second=8.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.10,
            output_cost_per_mtok=0.50,
            batch_size=2,
            concurrency=1,
            transport=httpx.MockTransport(_handler),
            cache_dir=tmp_path / "cache",
            target_language="Tiếng Hàn",
            market_code="KR",
        )
    )

    assert [c.text for c in result.cues] == [FIRST_PASS, "받아요"]


def _kr_market() -> Market:
    return Market(
        id=uuid.uuid4(), user_id=uuid.uuid4(), code="KR", name="Hàn Quốc", target_language="Tiếng Hàn",
        chars_per_second=8.0, lang_notes="", tts_speaking_rate=1.0, is_active=True,
        updated_at=datetime.now(timezone.utc),
    )


def _finished_task(market: Market) -> DubTask:
    return DubTask(
        id=uuid.uuid4(), batch_id=uuid.uuid4(), user_id=uuid.uuid4(), file_name="tap-1.mp4", file_size=1,
        source_type="upload", target_output_folder_id="tap-1", resolved_output_folder_id="tap-1",
        target_market_id=market.id, status="completed", pipeline_steps=["srt", "translate"],
    )


def _write_srt(data_dir: Path) -> None:
    folder = data_dir / "tap-1"
    folder.mkdir(parents=True)
    srt = "1\n00:00:00,000 --> 00:00:02,000\n你好世界\n"
    (folder / "tap-1.srt").write_text(srt, encoding="utf-8")
    (folder / "tap-1.KR.srt").write_text(srt, encoding="utf-8")


class _AllMarketsSession(_SingleMarketSession):
    async def execute(self, _stmt):
        return SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: [self._market]),
            scalar_one_or_none=lambda: self._market,
        )


@pytest.mark.parametrize("session_type", [_AllMarketsSession, _SingleMarketSession])
def test_srt_compare_uses_this_machines_characters_per_second(session_type):
    market = _kr_market()
    save_machine_settings(market, chars_per_second=12.0)
    data_dir = Path(settings.MEDIA_DATA_DIR)
    _write_srt(data_dir)
    res = asyncio.run(build_task_srt_compare(_finished_task(market), session_type(market), data_dir=data_dir))
    assert res.chars_per_second == 12.0
    assert res.cues[0].max_chars == 24
    assert market.chars_per_second == 8.0


def test_translation_uses_this_machines_characters_per_second(monkeypatch):
    market = _kr_market()
    save_machine_settings(market, chars_per_second=12.0)
    task = _finished_task(market)
    _write_srt(Path(settings.MEDIA_DATA_DIR))
    seen = {}

    def _session(row):
        @asynccontextmanager
        async def _open():
            db = AsyncMock()
            db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: row)
            yield db

        return _open

    async def _engine(_cues, *, system_prompt, chars_per_second, **_kwargs):
        seen.update(prompt=system_prompt, cps=chars_per_second)
        raise srt_translator.SrtTranslationError("stop here")

    config = SimpleNamespace(translation_prompt_template="K={{K}}", translation_provider_chain=[])
    monkeypatch.setattr(srt_translator.local_db, "LocalAsyncSessionLocal", _session(task))
    monkeypatch.setattr(srt_translator, "AsyncSessionLocal", _session(market))
    monkeypatch.setattr(srt_translator, "_update_task_market_translation", AsyncMock())
    monkeypatch.setattr(srt_translator, "safe_record_event_log", AsyncMock())
    monkeypatch.setattr(srt_translator.market_service, "get_global_config", AsyncMock(return_value=config))
    monkeypatch.setattr(srt_translator.market_service, "_get_or_create_global_config", AsyncMock(return_value=config))
    monkeypatch.setattr(srt_translator, "translate_srt_cues_with_claude", _engine)
    asyncio.run(srt_translator._execute_task_translation(task.id, market_id=market.id))
    assert seen["cps"] == 12.0


class _ScriptedModel:
    """Provider chain whose replies are computed from the lines it is asked to translate."""

    primary = object()
    model_label = "fake"

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    async def call(self, _client, *, system_prompt, user_payload):
        items = json.loads(user_payload[user_payload.rindex("\n\n") :])
        self.asked.append([item["index"] for item in items])
        return self.reply(items, len(self.asked)), 1, 1, 0, 0

    def usage_breakdown(self):
        return []


def _faithful(items):
    return [{"index": i["index"], "source": i["source"], "text": f"T-{i['text']}"} for i in items]


def _renumbered(items, rows):
    """What the model does after a merge: the right lines under the wrong numbers."""
    return [{"index": item["index"], "source": s, "text": t} for item, (s, t) in zip(items, rows)]


def _translate_ten(model, **kwargs):
    cues = [
        SrtCue(i, f"00:00:{i * 2:02d},000", f"00:00:{i * 2 + 2:02d},000", f"{chr(0x4E00 + i)}câu{i}")
        for i in range(1, 11)
    ]
    result = asyncio.run(
        srt_translator.translate_srt_cues_with_claude(
            cues, system_prompt="", chars_per_second=99, api_key="", model_name="", input_cost_per_mtok=0,
            output_cost_per_mtok=0, provider_chain=model, **kwargs,
        )
    )
    return [c.text for c in cues], [c.text for c in result.cues]


def _merge_4_and_5(items):
    rows = [(i["source"], f"T-{i['text']}") for i in items]
    return _renumbered(items, [*rows[:3], (rows[3][0], f"{rows[3][1]}+{rows[4][1]}"), *rows[5:]])


def test_merged_lines_do_not_shift_the_rest():
    model = _ScriptedModel(lambda items, n: _merge_4_and_5(items) if n == 1 else _faithful(items))
    source, out = _translate_ten(model)
    assert out == [f"T-{t}" for t in source]
    assert len(model.asked) == 2


def test_merge_and_split_with_a_full_count_is_caught():
    def reply(items, n):
        if n > 1:
            return _faithful(items)
        rows = [(i["source"], f"T-{i['text']}") for i in items]
        return _renumbered(items, [rows[0], rows[1], *rows[3:7], (rows[6][0], "nửa sau"), *rows[7:]])

    source, out = _translate_ten(_ScriptedModel(reply))
    assert out == [f"T-{t}" for t in source]


def test_stubborn_model_falls_back_to_one_line_at_a_time():
    def reply(items, _n):
        if len(items) == 1:
            return _faithful(items)
        rows = [(i["source"], f"T-{i['text']}") for i in items]
        return _renumbered(items, rows[1:])

    model = _ScriptedModel(reply)
    source, out = _translate_ten(model)
    assert out == [f"T-{t}" for t in source]
    assert len(model.asked) <= 12 and max(map(len, model.asked[1:])) <= 10


def test_odd_single_line_replies_do_not_break_the_job():
    def reply(items, _n):
        if len(items) > 1:
            return []
        return ["junk", {"index": 9, "text": "nửa đầu"}, {"index": 10, "text": "nửa sau"}]

    _source, out = _translate_ten(_ScriptedModel(reply))
    assert out == ["nửa đầu nửa sau"] * 10


def test_correct_reply_makes_one_call():
    model = _ScriptedModel(lambda items, _n: _faithful(items))
    source, out = _translate_ten(model)
    assert out == [f"T-{t}" for t in source] and len(model.asked) == 1


def test_shifted_condense_reply_keeps_the_first_pass():
    def reply(items, n):
        if n == 1:
            return [{**row, "text": row["text"] * 60} for row in _faithful(items)]
        return _renumbered(items, [(i["source"], "ngắn") for i in items[1:]])

    source, out = _translate_ten(_ScriptedModel(reply))
    assert out == [f"T-{t}" * 60 for t in source]


def test_chinese_copied_instead_of_translated_is_asked_again():
    def reply(items, n):
        rows = [{**row, "text": "xin chào"} for row in _faithful(items)]
        if n == 1:
            rows[2]["text"] = items[2]["text"]
            rows[5]["text"] = "xin 你好"
        return rows

    model = _ScriptedModel(reply)
    _source, out = _translate_ten(model, target_language="Tiếng Việt", market_code="VI")
    assert out == ["xin chào"] * 10 and model.asked[1:] == [[3, 6]]


def test_chinese_characters_are_fine_in_a_japanese_translation():
    model = _ScriptedModel(lambda items, _n: [{**row, "text": "日本語です"} for row in _faithful(items)])
    _source, out = _translate_ten(model, target_language="Tiếng Nhật", market_code="JP")
    assert out == ["日本語です"] * 10 and len(model.asked) == 1


def test_failed_retry_reports_an_error():
    def reply(items, n):
        if n == 1:
            return _merge_4_and_5(items)
        raise translation_providers.TranslationProviderError("mất mạng")

    with pytest.raises(srt_translator.SrtTranslationError, match="mất mạng"):
        _translate_ten(_ScriptedModel(reply))


def test_pause_stops_before_the_retry():
    model = _ScriptedModel(lambda items, _n: _merge_4_and_5(items))
    with pytest.raises(srt_translator.TranslationPausedError):
        _translate_ten(model, should_pause=lambda: bool(model.asked))
    assert len(model.asked) == 1


def test_partial_work_from_the_old_format_is_not_reused(monkeypatch, tmp_path):
    """Batches saved before lines were checked may be shifted."""
    text, seen = "1\n00:00:01,000 --> 00:00:02,000\n你好\n", {}
    market = SimpleNamespace(
        id=uuid4(), code="KR", target_language="Tiếng Hàn", chars_per_second=8.0, lang_notes=""
    )

    async def engine(_cues, *, system_prompt, cache_dir, **_kwargs):
        seen.update(prompt=system_prompt, cache=cache_dir.name)

    async def no_glossary(*_args, **_kwargs):
        return "", 0

    monkeypatch.setattr(srt_translator, "AsyncSessionLocal", AsyncMock)
    monkeypatch.setattr(srt_translator.glossary_service, "build_glossary_prompt_block", no_glossary)
    monkeypatch.setattr(srt_translator, "translate_srt_cues_with_claude", engine)

    async def ignore(_pct):
        return None

    asyncio.run(
        srt_translator.translate_text_for_market(
            text, [], job_id=uuid4(), market=market, prompt_template="", provider_configs=[], data_dir=tmp_path,
            on_progress=ignore, should_pause=lambda: False,
        )
    )
    signature = srt_translator.translation_chain_signature([])
    old = hashlib.sha256(
        f"{text}\0{seen['prompt']}\0{signature}\0{srt_translator.TRANSLATION_BATCH_SIZE}"
        f"\0slot:{srt_translator.SLOT_MAX_SPILLOVER_SEC}\0nospeaker".encode()
    ).hexdigest()[:24]
    assert seen["cache"] != old
