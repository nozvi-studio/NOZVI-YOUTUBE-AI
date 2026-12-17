import asyncio
import json
from pathlib import Path

import httpx
import pytest

from backend.app.modules.translation import translation_language
from backend.app.modules.translation.claude_client import SrtTranslationError
from backend.app.modules.translation.translation_batch_cache import _write_cached_batch
from backend.app.modules.translation.translation_engine import translate_srt_cues_with_claude
from backend.app.modules.translation.translation_prompt import render_market_translation_prompt
from backend.app.shared.srt_utils import SrtCue

VIETNAMESE = ["Để chồng ta thăng chức cho ngươi", "Cảm ơn phu nhân", "Phu nhân giả mạo"]
KOREAN = ["남편에게 승진시켜 달라고 할게", "감사합니다 사모님", "가짜 사모님"]


@pytest.mark.parametrize(
    ("texts", "code", "language", "wrong"),
    [
        (VIETNAMESE, "KR", "Korean", True),
        (KOREAN, "KR", "Korean", False),
        (KOREAN[:2] + ["Này"], "KR", "Tiếng Hàn", False),
        (VIETNAMESE, "US", "English", True),
        (["I will get you promoted", "Thank you madam", "Fake wife"], "US", "English", False),
        (["Merci beaucoup, madame", "Où est-il ?", "Très bien"], "FR", "French", False),
        (VIETNAMESE, "VN", "Tiếng Việt", False),
        (VIETNAMESE, "XX", "Klingon", True),
        ([], "KR", "Korean", False),
    ],
)
def test_batch_language_mismatch(texts, code, language, wrong):
    lang = translation_language.resolve_target_language(code, language)
    assert translation_language.batch_language_mismatch(texts, lang) is wrong


def test_prompt_names_the_target_language_even_when_the_template_omits_it():
    prompt = render_market_translation_prompt(
        "Dịch phụ đề cho thật tự nhiên.", target_language="Korean", chars_per_second=12.0
    )
    assert prompt.startswith("Dịch phụ đề cho thật tự nhiên.")
    assert "Korean" in prompt


def _cues(n: int) -> list[SrtCue]:
    return [
        SrtCue(index=i + 1, start=f"00:00:0{i},000", end=f"00:00:0{i},900", text=f"中文{i}")
        for i in range(n)
    ]


def _transport(replies: list[list[str]], seen: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append(json.dumps(body["messages"], ensure_ascii=False))
        texts = replies[min(len(seen) - 1, len(replies) - 1)]
        items = [{"index": i + 1, "text": t} for i, t in enumerate(texts)]
        return httpx.Response(
            200,
            json={
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {"type": "tool_use", "id": "t", "name": "submit_srt_translations", "input": {"items": items}}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    return httpx.MockTransport(handler)


def _translate(replies, seen, cache_dir: Path | None = None):
    return asyncio.run(
        translate_srt_cues_with_claude(
            _cues(3),
            system_prompt="System",
            chars_per_second=30.0,
            api_key="k",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=1.0,
            output_cost_per_mtok=5.0,
            transport=_transport(replies, seen),
            cache_dir=cache_dir,
            target_language="Korean",
            market_code="KR",
        )
    )


def test_user_message_names_the_target_language():
    seen: list[str] = []
    result = _translate([KOREAN], seen)
    assert [c.text for c in result.cues] == KOREAN
    assert len(seen) == 1 and "sang Korean" in seen[0]


def test_wrong_language_batch_is_retranslated_once():
    seen: list[str] = []
    result = _translate([VIETNAMESE, KOREAN], seen)
    assert [c.text for c in result.cues] == KOREAN
    assert len(seen) == 2 and "Korean" in seen[1]


def test_wrong_language_after_retry_fails_without_caching(tmp_path: Path):
    seen: list[str] = []
    with pytest.raises(SrtTranslationError, match="Korean"):
        _translate([VIETNAMESE], seen, cache_dir=tmp_path)
    assert len(seen) == 2
    assert not list(tmp_path.glob("batch_*.json"))


def test_cached_batch_in_wrong_language_is_translated_again(tmp_path: Path):
    _write_cached_batch(tmp_path, 0, {i + 1: t for i, t in enumerate(VIETNAMESE)})
    seen: list[str] = []
    result = _translate([KOREAN], seen, cache_dir=tmp_path)
    assert [c.text for c in result.cues] == KOREAN
    assert len(seen) == 1
