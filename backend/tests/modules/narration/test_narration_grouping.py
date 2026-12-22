"""Subtitle fragments spoken in one breath are synthesized as one sentence (OmniVoice).

Subtitles split one spoken sentence over several short lines. Reading each line on its own
squeezed it into its own ~0.8 s slot (3-4x speed-up) and broke the intonation at every line.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.narration import narration
from backend.app.modules.narration import narration_render
from backend.app.modules.narration.narration_grouping import group_cue_entries, join_spoken_texts
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_omnivoice

CLIP = bytes([5, 0]) * 12000


def _e(i, start, end, role="male", text="x", character=None):
    line = {"index": i, "group": i, "start": start, "end": end}
    if character is not None:
        line["character"] = character
    return {"cue_index": i, "line": line, "role": role, "text": text}


def test_merges_same_role_with_short_gap():
    out = group_cue_entries([_e(0, 0, 800, text="우리 쪽"), _e(1, 900, 1700, text="밀수를")], spillover_ms=1200)
    assert len(out) == 1
    assert out[0]["text"] == "우리 쪽 밀수를"
    assert (out[0]["line"]["start"], out[0]["line"]["end"], out[0]["line"]["index"]) == (0, 1700, 0)
    assert out[0]["cue_index"] == 0
    assert [line["index"] for line in out[0]["lines"]] == [0, 1]
    assert out[0]["max_duration_ms"] == 1700 + 1200


def test_does_not_change_the_original_lines():
    entries = [_e(0, 0, 800), _e(1, 900, 1700)]
    group_cue_entries(entries, spillover_ms=1200)
    assert entries[0]["line"]["end"] == 800


def test_splits_on_role_change_gap_and_span():
    entries = [
        _e(0, 0, 800),
        _e(1, 900, 1700, role="female"),
        _e(2, 1800, 2400, role="female"),
        _e(3, 3100, 3500, role="female"),  # gap 700 > 600
        _e(4, 3600, 9000, role="female"),
        _e(5, 9100, 12000, role="female"),  # span from 3100 would be 8900 > 8000
    ]
    groups = group_cue_entries(entries, spillover_ms=1200)
    assert [[line["index"] for line in g["lines"]] for g in groups] == [[0], [1, 2], [3, 4], [5]]


def test_climax_line_between_normal_lines_is_its_own_group():
    entries = [_e(0, 0, 800), _e(1, 900, 1500, role="male_climax"), _e(2, 1600, 2200)]
    assert len(group_cue_entries(entries, spillover_ms=1200)) == 3


def test_two_characters_with_the_same_voice_are_not_merged():
    # Two women talking back and forth share the "female" voice but must keep their turns.
    entries = [
        _e(0, 0, 1200, role="female", character=148),
        _e(1, 1200, 2000, role="female", character=0),
        _e(2, 2400, 3600, role="female", character=149),
        _e(3, 3600, 5200, role="female", character=149),
    ]
    groups = group_cue_entries(entries, spillover_ms=1200)
    assert [[line["index"] for line in g["lines"]] for g in groups] == [[0], [1], [2, 3]]


def test_sentence_text_is_capped_like_auto_split():
    # auto_split_long_lines caps one TTS text at 100 chars; merging must not undo that.
    entries = [_e(0, 0, 2000, text="a" * 60), _e(1, 2000, 4000, text="b" * 50), _e(2, 4000, 6000, text="c" * 30)]
    groups = group_cue_entries(entries, spillover_ms=1200)
    assert [[line["index"] for line in g["lines"]] for g in groups] == [[0], [1, 2]]
    assert all(len(g["text"]) <= 100 for g in groups)


def test_very_short_line_keeps_200ms_minimum_slot():
    out = group_cue_entries([_e(0, 0, 120), _e(1, 160, 900, role="female")], spillover_ms=1200)
    assert out[0]["max_duration_ms"] == 200


def test_window_stops_before_next_group():
    out = group_cue_entries([_e(0, 0, 800), _e(1, 1000, 1500, role="female")], spillover_ms=1200)
    assert out[0]["max_duration_ms"] == 1000 - 40
    assert out[1]["max_duration_ms"] == 500 + 1200


@pytest.mark.parametrize(
    ("parts", "joined"),
    [
        (["우리 쪽", "밀수를"], "우리 쪽 밀수를"),
        (["今日は", "いい天気"], "今日はいい天気"),
        (["สวัสดี", "ครับ"], "สวัสดีครับ"),
        (["Hello", "there"], "Hello there"),
        (["Xin chào", "anh"], "Xin chào anh"),
        (["", "anh"], "anh"),
    ],
)
def test_join_spoken_texts(parts, joined):
    assert join_spoken_texts(parts) == joined


# --- render ---------------------------------------------------------------------------------


def _setup(tmp_path, monkeypatch, batch_size):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(narration_render.settings, "OMNIVOICE_BATCH_SIZE", batch_size)

    async def fake_media(*args, **kwargs):
        args[-1].write_bytes(b"mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)
    task = SimpleNamespace(id=uuid4(), duration=5, file_name="TT1.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None)
    market = SimpleNamespace(id=uuid4(), code="KR", chars_per_second=8.0)
    draft = {
        "provider": "omnivoice",
        "voices": {"1": "male", "2": "female"},
        "rate": 1.0,
        "lines": [
            {"group": 0, "start": 0, "end": 800, "speaker": 1, "text": "우리 쪽"},
            {"group": 1, "start": 900, "end": 1700, "speaker": 1, "text": "밀수를"},
            {"group": 2, "start": 3000, "end": 3800, "speaker": 2, "text": "네"},
        ],
    }
    return task, market, draft


@pytest.mark.asyncio
async def test_render_synthesizes_fragments_as_one_sentence(tmp_path, monkeypatch):
    task, market, draft = _setup(tmp_path, monkeypatch, batch_size=4)
    sent, progress = [], []

    async def fake_batch(*, items, **kwargs):
        sent.extend(item["text"] for item in items)
        return [CLIP for _ in items]

    async def on_progress(done, total, stage):
        progress.append((done, total, stage))

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)
    await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880", on_progress=on_progress)

    assert sorted(sent) == ["네", "우리 쪽 밀수를"]
    synth = [p for p in progress if p[2] == "synthesizing"]
    assert synth[-1][:2] == (3, 3)


@pytest.mark.asyncio
async def test_qc_flag_on_merged_sentence_marks_every_line(tmp_path, monkeypatch):
    task, market, draft = _setup(tmp_path, monkeypatch, batch_size=4)

    async def fake_batch(*, items, qc_sink=None, **kwargs):
        for item in items:
            if item["text"] == "우리 쪽 밀수를":
                qc_sink[int(item["cue_index"])] = {"status": "flagged", "reason": "shrill"}
        return [CLIP for _ in items]

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)
    await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")

    report = narration.load_qc_report(task, market)
    assert sorted((c["start"], c["end"]) for c in report["cues"]) == [(0, 800), (900, 1700)]
    # Counts are per review line, like the flags: 3 lines checked, 2 flagged.
    assert (report["checked"], report["flagged"]) == (3, 2)


@pytest.mark.asyncio
async def test_single_cue_path_also_merges(tmp_path, monkeypatch):
    task, market, draft = _setup(tmp_path, monkeypatch, batch_size=1)
    seen = []

    async def fake_cue(*, text, **kwargs):
        seen.append(text)
        return CLIP

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_cue_pcm", fake_cue)
    await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")

    assert sorted(seen) == ["네", "우리 쪽 밀수를"]


@pytest.mark.asyncio
async def test_empty_merged_sentence_flags_every_line(tmp_path, monkeypatch):
    task, market, draft = _setup(tmp_path, monkeypatch, batch_size=4)

    async def fake_batch(*, items, **kwargs):
        return [b"" if item["text"] == "우리 쪽 밀수를" else CLIP for item in items]

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)
    await narration.render(task, market, draft, omnivoice_api_url="http://gpu.example:8880")

    report = narration.load_qc_report(task, market)
    assert sorted(c["start"] for c in report["cues"] if c["reason"] == "empty") == [0, 900]


@pytest.mark.asyncio
async def test_light_mode_caps_the_omnivoice_batch(tmp_path, monkeypatch):
    from backend.app.shared import hardware_policy

    task, market, draft = _setup(tmp_path, monkeypatch, batch_size=32)
    # 8 lines, each a different character, so nothing merges.
    draft["lines"] = [
        {"group": i, "start": i * 2000, "end": i * 2000 + 800, "speaker": 1, "character": i, "text": f"줄 {i}"}
        for i in range(8)
    ]
    sizes = []

    async def fake_batch(*, items, **kwargs):
        sizes.append(len(items))
        return [CLIP for _ in items]

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_batch_pcm", fake_batch)
    hardware_policy.set_active_hardware_mode("light", apply_priority=False)
    try:
        await narration.render(task, market, draft, omnivoice_api_url="http://127.0.0.1:8880")
    finally:
        hardware_policy.set_active_hardware_mode("balanced", apply_priority=False)

    assert sum(sizes) == 8
    assert max(sizes) <= 6
