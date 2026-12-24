from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4
from contextlib import asynccontextmanager

from fastapi import HTTPException
import pytest

from backend.app.modules.narration.router import context
from backend.app.modules.narration import narration
from backend.app.modules.narration import narration_draft
from backend.app.modules.narration import narration_render
from backend.app.modules.speakers import speaker_review
from backend.app.modules.narration import router as endpoints
from backend.app.models.narration import Narration
from backend.app.models.transvoice import DubTask
from backend.app.models.market import Market
from backend.app.modules.tts import tts_audio
from backend.app.modules.tts import tts_gemini
from backend.app.modules.tts import tts_omnivoice
from backend.app.modules.tts import tts_voice_samples
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

SRT = """1
00:00:00,000 --> 00:00:02,000
First line

2
00:00:03,000 --> 00:00:05,000
Second line
"""


def test_voice_role_suggestions_leave_uncertain_audio_for_review():
    import numpy as np
    from backend.app.modules.speakers.voice_roles import classify
    time = np.arange(16000) / 16000
    for frequency, expected in [(120, 1), (235, 2), (175, 0)]:
        assert classify(np.sin(2 * np.pi * frequency * time), 16000) == expected
    assert classify(np.zeros(16000), 16000) == 0


@pytest.mark.asyncio
async def test_upgrade_keeps_manual_role_and_split_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), file_name="demo.mp4")
    source = speaker_review.source(task)
    source.parent.mkdir()
    source.write_text(SRT, encoding="utf8")
    monkeypatch.setattr(narration_draft, "verify_media_owner", AsyncMock())
    analyze = AsyncMock(return_value={"legacyRoles": {"166": 1}, "rows": []})
    monkeypatch.setattr(speaker_review, "analyze", analyze)
    line = dict(group=0, start=0, end=700, text="Một", speaker=166, warnings=[], confirmed=True)
    row = SimpleNamespace(draft={"voices": {"166": "female"}, "lines": [line,
        {**line, "start": 700, "end": 2000, "text": "Hai"}]}, version=12, state="ready")
    await narration.upgrade_review(None, task, row)
    await narration.upgrade_review(None, task, row)
    assert row.version == 13 and row.state == "review"
    assert [(r["start"], r["end"], r["text"], r["speaker"], r["confirmed"]) for r in row.draft["lines"]] == [
        (0, 700, "Một", 2, True), (700, 2000, "Hai", 2, True)]
    analyze.assert_awaited_once()


def test_final_cues_overlap_uncertainty_and_no_empty_gap_rows():
    rows = speaker_review.align(SRT, [(0, 1800, "A"), (800, 3500, "B"), (3500, 5000, "C")], [(3000, 3400)])
    assert [(r["start"], r["end"]) for r in rows] == [(0, 2000), (3000, 5000)]
    assert rows[0]["speaker"] == 1 and "Nhiều người nói trong đoạn này" in rows[0]["warnings"]
    assert rows[1]["speaker"] == 3 and "Lời thoại cần nghe lại" in rows[1]["warnings"]
    assert all(r["original"] for r in rows)
    assert all(r["speaker"] == 0 and r["warnings"] for r in speaker_review.align(SRT, [], []))


def test_legacy_empty_gap_lines_stripped_in_view_and_edit():
    from backend.app.modules.narration import router as endpoints

    draft = {
        "voices": {"1": "male", "2": "female"},
        "lines": [
            {"group": 0, "index": 1, "start": 0, "end": 2000, "original": "Hi", "text": "Chào", "speaker": 1, "warnings": [], "confirmed": True},
            {"group": 1, "index": 0, "start": 2000, "end": 3000, "original": "", "text": "", "speaker": 2, "warnings": ["Có tiếng nói nhưng chưa có lời thoại"], "confirmed": False},
        ],
    }
    row = SimpleNamespace(state="review", version=1, draft=draft, message=None)
    viewed = endpoints.view(row)
    assert [line["group"] for line in viewed["draft"]["lines"]] == [0]

    change = narration.Edits(
        version=1,
        voices={1: "male", 2: "female"},
        lines=[narration.Line(group=0, start=0, end=2000, text="Chào bạn", speaker=1, confirmed=True)],
        generate=False,
    )
    updated = narration.edit(draft, change)
    assert [line["group"] for line in updated["lines"]] == [0]
    assert updated["lines"][0]["text"] == "Chào bạn"


@pytest.mark.asyncio
async def test_legacy_review_matching_split_and_two_voices(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), file_name="talk.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None, translated_srt_path=None)
    market = SimpleNamespace(id=uuid4(), code="VI")
    original = speaker_review.source(task)
    original.parent.mkdir()
    original.write_text(SRT, encoding="utf-8")
    original.with_name("talk.VI.srt").write_text(SRT.replace("First line", "Một hai").replace("Second line", "Ba"),
                                                encoding="utf-8")
    mocked = AsyncMock(return_value=([(0, 1000, "A"), (1000, 2000, "B"), (3000, 5000, "C")], None))
    monkeypatch.setattr(speaker_review, "turns_for", mocked)
    monkeypatch.setattr(speaker_review.voice_roles, "infer", AsyncMock(return_value={1:1, 2:2, 3:2}))
    draft = await narration.prepare(task, market)
    assert draft["speakerCount"] == 2
    assert "[Giọng nam / Giọng nữ] First line" in speaker_review.labeled_srt(task, SRT)
    original.with_name("talk.JP.srt").write_text(SRT, encoding="utf-8")
    other = await narration.prepare(task, SimpleNamespace(id=uuid4(), code="JP"))
    assert other["voices"] == {"1": "male", "2": "female"}
    assert draft["lines"][1]["text"] == "Ba"
    assert draft["lines"][1]["speaker"] == 2
    a, c = draft["lines"]
    edits = {"version": 1, "generate": True, "lines": [
        {**a, "end": 1000, "text": "Một", "confirmed": True},
        {**a, "start": 1000, "text": "Hai", "speaker": 2, "confirmed": True},
        c], "voices": {1: "male", 2: "female"}}
    updated = narration.edit(draft, narration.Edits(**edits))
    assert [r["speaker"] for r in updated["lines"]] == [1, 2, 2]
    assert original.read_text(encoding="utf-8") == SRT
    edits["lines"][0]["confirmed"] = False
    with pytest.raises(narration.ReviewError):
        narration.edit(draft, narration.Edits(**edits))
    edits["lines"][0]["confirmed"] = True
    edits["lines"][1]["start"] += 1
    with pytest.raises(narration.ReviewError):
        narration.edit(draft, narration.Edits(**edits))
    await narration.prepare(task, market)
    mocked.assert_awaited_once()




@pytest.mark.asyncio
async def test_other_users_task_cannot_be_reviewed():
    owner, member = uuid4(), uuid4()
    # Tasks are read from the local DB, markets from the cloud DB (both non-SQLite here).
    db = AsyncMock()
    db.get.return_value = SimpleNamespace(user_id=owner)
    cloud_db = AsyncMock()
    cloud_db.get.return_value = SimpleNamespace(user_id=member)
    with pytest.raises(HTTPException) as err:
        await context(uuid4(), uuid4(), SimpleNamespace(id=member, role="member"), db, cloud_db)
    assert err.value.status_code == 404


@pytest.mark.asyncio
async def test_queue_review_confirm_retry_and_download(tmp_path, monkeypatch):
    # A dedicated SQLite schema exercises persistence without external services.
    from sqlalchemy.ext.compiler import compiles
    from sqlalchemy.dialects.postgresql import JSONB
    @compiles(JSONB, "sqlite")
    def json_type(*args, **kw):
        return "JSON"

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
        Narration.__table__.create(conn)
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), user_id=uuid4(), file_name="demo.mp4", status="completed",
                           target_output_folder_id=None, resolved_output_folder_id=None, translated_srt_path=None)
    market = SimpleNamespace(id=uuid4(), code="VI", tts_voice_male="vi-VN-NamMinhNeural",
                             tts_voice_female="vi-VN-HoaiMyNeural", tts_speaking_rate=1)
    source = speaker_review.source(task)
    source.parent.mkdir()
    source.write_text(SRT, encoding="utf-8")
    source.with_name("demo.VI.srt").write_text(SRT, encoding="utf-8")
    monkeypatch.setattr(speaker_review, "turns_for", AsyncMock(return_value=([], "Cần nghe lại")))

    @asynccontextmanager
    async def session():
        with Session(engine, expire_on_commit=False) as sync:
            async def get(model, key, **kwargs):
                if model == DubTask:
                    return task
                if model == Market:
                    return market
                if model == Narration:
                    return sync.get(model, key, **kwargs)
            yield SimpleNamespace(get=get, execute=AsyncMock(wraps=sync.execute), commit=AsyncMock(wraps=sync.commit),
                                  scalars=AsyncMock(wraps=sync.scalars), scalar=AsyncMock(return_value=None))
    monkeypatch.setattr(narration, "AsyncSessionLocal", session)
    # Narration rows are local state; the worker opens local sessions for them.
    monkeypatch.setattr(narration.local_db, "LocalAsyncSessionLocal", session)
    async with session() as db:
        assert (await endpoints.prepare(0, (db,task,market)))["state"] == "preparing"
    await narration.process_next()
    async with session() as db:
        review = await endpoints.get((db,task,market))
        assert review["state"] == "review"
        assert review["draft"]["voices"] == {"1": "male", "2": "female"}
        edit = narration.Edits(version=review["version"], generate=True, voices={1:"male", 2:"female"},
            lines=[{**line, "speaker":1} for line in review["draft"]["lines"]])
        with pytest.raises(HTTPException) as err:
            await endpoints.save(edit, (db,task,market))
        assert err.value.status_code == 422
        for line in edit.lines:
            line.confirmed = True
        assert (await endpoints.save(edit,(db,task,market)))["state"] == "queued"
        with pytest.raises(HTTPException) as err:
            await endpoints.save(edit,(db,task,market))
        assert err.value.status_code == 409
    monkeypatch.setattr(narration, "render", AsyncMock(side_effect=RuntimeError()))
    await narration.process_next()
    async with session() as db:
        result = await endpoints.get((db,task,market))
        assert result["state"] == "failed"
        edit.version = result["version"]
        await endpoints.save(edit,(db,task,market))
    async def output(*args, **kwargs):
        narration.output_path(task,market).write_bytes(b"mp3")
    monkeypatch.setattr(narration, "render", output)
    await narration.process_next()
    async with session() as db:
        assert (await endpoints.get((db,task,market)))["state"] == "ready"
        assert (await endpoints.audio((db,task,market))).media_type == "audio/mpeg"
    engine.dispose()


def _write_two_tone_wav(path, duration_sec=5):
    import wave
    import numpy as np

    rate = 16000
    t = np.arange(rate * duration_sec) / rate
    signal = np.zeros_like(t)
    # 0..2s: 120 Hz (male), 3..5s: 235 Hz (female)
    signal[: 2 * rate] = 0.5 * np.sin(2 * np.pi * 120 * t[: 2 * rate])
    signal[3 * rate : 5 * rate] = 0.5 * np.sin(2 * np.pi * 235 * t[3 * rate : 5 * rate])
    pcm = (signal * 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())


@pytest.mark.asyncio
async def test_analyze_reuses_preextracted_wav_with_zero_ffmpeg_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), file_name="reuse.mp4", resolved_output_folder_id=None, target_output_folder_id=None)
    video_path = speaker_review.video(task)
    video_path.parent.mkdir(parents=True, exist_ok=True)
    video_path.write_bytes(b"fake-mp4")
    shared_wav = tmp_path / "shared.wav"
    _write_two_tone_wav(shared_wav)

    ffmpeg_calls = []
    diarizer_wavs = []

    async def fake_command(*args, **kwargs):
        _ = kwargs
        if Path(str(args[0])).stem.lower() == "ffmpeg":
            ffmpeg_calls.append(args)
            raise AssertionError("ffmpeg should not be called when audio_wav is provided")
        # Diarizer script call: return 1 speaker covering only line 1 so line 2 triggers resolve_remaining
        diarizer_wavs.append(str(args[2]))
        result_path = args[3]
        import json
        result_path.write_text(json.dumps([[0, 2000, "S1"]]), encoding="utf-8")

    monkeypatch.setattr(speaker_review, "command", fake_command)
    result = await speaker_review.analyze(task, SRT, audio_wav=shared_wav)

    assert ffmpeg_calls == []
    assert diarizer_wavs == [str(shared_wav)]
    assert [row["speaker"] for row in result["rows"]] == [1, 2]
    assert result["speakerCount"] == 2


@pytest.mark.asyncio
async def test_standalone_analyze_decodes_ffmpeg_only_once(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), file_name="standalone.mp4", resolved_output_folder_id=None, target_output_folder_id=None)
    video_path = speaker_review.video(task)
    video_path.parent.mkdir(parents=True, exist_ok=True)
    video_path.write_bytes(b"fake-mp4")

    ffmpeg_calls = []

    async def fake_command(*args, **kwargs):
        _ = kwargs
        if Path(str(args[0])).stem.lower() == "ffmpeg":
            ffmpeg_calls.append(args)
            _write_two_tone_wav(args[-1])
            return
        result_path = args[3]
        import json
        result_path.write_text(json.dumps([[0, 2000, "S1"]]), encoding="utf-8")

    monkeypatch.setattr(speaker_review, "command", fake_command)
    result = await speaker_review.analyze(task, SRT)

    assert len(ffmpeg_calls) == 1
    assert [row["speaker"] for row in result["rows"]] == [1, 2]
    assert result["speakerCount"] == 2


@pytest.mark.asyncio
async def test_list_states_returns_user_narration_map():
    task_id, market_id = uuid4(), uuid4()
    row = SimpleNamespace(task_id=task_id, market_id=market_id, state="review", version=3, message=None)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(all=lambda: [row])
    profile = SimpleNamespace(id=uuid4(), role="member")

    payload = await endpoints.list_states(profile=profile, db=db)

    assert payload == {
        "states": {
            f"{task_id}:{market_id}": {
                "state": "review",
                "version": 3,
                "message": None,
            }
        }
    }


def test_unclear_speaker_warning_only_kept_when_speaker_is_zero():
    from backend.app.modules.speakers import voice_roles

    # Cue 1 (0..2000ms) has partial overlap (300ms < 45%) from speaker A -> resolved speaker 1, no unclear warning
    rows = speaker_review.align(SRT, [(0, 300, "A")], [])
    assert rows[0]["speaker"] == 1
    assert voice_roles.UNCLEAR_SPEAKER not in rows[0]["warnings"]
    assert rows[1]["speaker"] == 0
    assert voice_roles.UNCLEAR_SPEAKER in rows[1]["warnings"]

    # convert_line strips UNCLEAR_SPEAKER when role resolves to 1 or 2, keeps it when role == 0
    resolved = voice_roles.convert_line(
        {"speaker": 1, "speakers": [1], "warnings": [voice_roles.UNCLEAR_SPEAKER, "Lời thoại cần nghe lại"]},
        {1: 2},
    )
    assert resolved["speaker"] == 2
    assert resolved["warnings"] == ["Lời thoại cần nghe lại"]

    unresolved = voice_roles.convert_line(
        {"speaker": 1, "speakers": [1], "warnings": [voice_roles.UNCLEAR_SPEAKER]},
        {},
    )
    assert unresolved["speaker"] == 0
    assert voice_roles.UNCLEAR_SPEAKER in unresolved["warnings"]


def _make_wav_bytes(duration_sec: float, sample_rate: int = 24000) -> bytes:
    import io
    import wave
    import numpy as np

    n_samples = int(duration_sec * sample_rate)
    t = np.arange(n_samples, dtype=np.float64) / sample_rate
    pcm = (np.sin(2.0 * np.pi * 220.0 * t) * 12000.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def test_normalize_voice_sample_validates_duration_and_writes_wav(tmp_path, monkeypatch):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(tts_voice_samples.settings, "MEDIA_DATA_DIR", str(tmp_path))
    market_id = uuid4()

    # Too short (< 2s) is rejected
    with pytest.raises(tts_engines.TtsEngineError, match="quá ngắn"):
        tts_engines.normalize_voice_sample(
            _make_wav_bytes(0.8),
            market_id=market_id,
            gender="male",
            original_filename="short.wav",
        )

    # Valid 4s sample succeeds and normalizes to 24 kHz mono WAV
    meta = tts_engines.normalize_voice_sample(
        _make_wav_bytes(4.0, sample_rate=16000),
        market_id=market_id,
        gender="male",
        original_filename="voice.wav",
    )
    assert meta.relative_path == f".voices/{market_id}/male.wav"
    assert 3.9 <= meta.duration_seconds <= 4.1
    resolved = tts_engines.resolve_voice_sample_file(meta.relative_path)
    assert resolved is not None and resolved.is_file()

    tts_engines.delete_voice_sample_file(market_id, "male")
    assert tts_engines.resolve_voice_sample_file(meta.relative_path) is None


@pytest.mark.asyncio
async def test_omnivoice_auto_duration_fitting_retries_with_duration_and_succeeds(tmp_path, monkeypatch):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(tts_voice_samples.settings, "MEDIA_DATA_DIR", str(tmp_path))
    ref_file = tmp_path / "ref.wav"
    ref_file.write_bytes(_make_wav_bytes(3.0))

    seen_durations = []

    async def fake_remote(**kwargs):
        seen_durations.append(kwargs["duration"])
        # First call without duration returns 4.5s audio: a severe (>1.95x) overflow of the
        # 2.0s window, so a GPU duration retry is used instead of plain atempo.
        # Second call with duration target returns 1.8s audio (fits!)
        if kwargs["duration"] is None:
            return b"\x00\x01" * int(24000 * 4.5)
        return b"\x00\x01" * int(24000 * 1.8)

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_remote_pcm", fake_remote)

    pcm = await tts_engines.synthesize_omnivoice_cue_pcm(
        client=object(),
        api_url="http://gpu-host:8880",
        api_key="",
        text="Xin chào",
        ref_audio_path=ref_file,
        ref_text="",
        speed=1.0,
        max_duration_ms=2000,
        temp_dir=tmp_path,
        cue_index=0,
    )

    assert len(seen_durations) == 2
    assert seen_durations[0] is None
    assert seen_durations[1] is not None and seen_durations[1] < 2.0
    assert len(pcm) <= 2000 * tts_engines.BYTES_PER_MS


@pytest.mark.asyncio
async def test_omnivoice_save_validates_voice_samples_and_snapshots_draft(tmp_path, monkeypatch):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(narration.settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(tts_voice_samples.settings, "MEDIA_DATA_DIR", str(tmp_path))

    user_id = uuid4()
    task_id = uuid4()
    market_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        user_id=user_id,
        status="completed",
        file_name="clip.mp4",
        resolved_output_folder_id=None,
        target_output_folder_id=None,
        translated_srt_path=None,
        duration=5.0,
    )
    folder = tmp_path / "clip"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "clip.srt").write_text(SRT, encoding="utf-8")
    (folder / "clip.VI.srt").write_text(SRT, encoding="utf-8")
    fp = narration.fingerprint(SRT, SRT)

    market = SimpleNamespace(
        id=market_id,
        user_id=user_id,
        code="VI",
        tts_voice_male="",
        tts_voice_female="",
        tts_ref_audio_male="",
        tts_ref_text_male="",
        tts_ref_audio_female="",
        tts_ref_text_female="",
        tts_speaking_rate=1.0,
    )
    row = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="review",
        version=1,
        message=None,
        draft={
            "mode": "two-roles-v1",
            "fingerprint": fp,
            "voices": {"1": "male", "2": "female"},
            "lines": [
                {"group": 0, "start": 0, "end": 2000, "text": "Xin chào", "speaker": 1, "warnings": [], "confirmed": True},
            ],
        },
    )
    config = SimpleNamespace(id=1, tts_provider="omnivoice", omnivoice_api_url="http://gpu:8880", omnivoice_api_key="")

    db = AsyncMock()
    db.get = AsyncMock(side_effect=lambda model, key, **kw: row if model.__name__ == "Narration" else config)

    payload = narration.Edits(
        version=1,
        voices={1: "male", 2: "female"},
        lines=[narration.Line(group=0, start=0, end=2000, text="Xin chào", speaker=1, confirmed=True)],
        generate=True,
    )

    # Without uploaded voice sample -> succeeds using OmniVoice automatic Voice Design fallback
    res_auto = await endpoints.save(payload=payload, ctx=(db, task, market))
    assert res_auto["state"] == "queued"
    assert res_auto["draft"]["provider"] == "omnivoice"
    assert res_auto["draft"]["refAudio"]["male"] == ""
    assert res_auto["draft"]["refHash"] == {}

    # Reset state to review and test generate_from_saved with uploaded sample + confirmed silent cue
    row.state = "review"
    row.draft["lines"].append(
        {"group": 1, "start": 2000, "end": 3000, "text": "", "speaker": 2, "warnings": ["Có tiếng nói nhưng chưa có lời thoại"], "confirmed": True}
    )
    meta = tts_engines.normalize_voice_sample(
        _make_wav_bytes(3.5),
        market_id=market_id,
        gender="male",
        original_filename="male.wav",
    )
    market.tts_ref_audio_male = meta.relative_path
    market.tts_ref_text_male = "Đây là giọng mẫu nam"

    res = await endpoints.generate_from_saved(ctx=(db, task, market))
    assert res["state"] == "queued"
    assert res["draft"]["provider"] == "omnivoice"
    assert res["draft"]["refAudio"]["male"] == meta.relative_path
    assert res["draft"]["refHash"]["male"] == meta.sha256


def test_auto_split_long_lines_splits_at_natural_punctuation():
    long_text = "Hôm nay trời rất đẹp, chúng ta nên đi dạo ngoài công viên. Sau đó cả nhóm sẽ ghé quán cà phê quen thuộc để trò chuyện thêm."
    lines = [
        {
            "group": 0,
            "start": 0,
            "end": 10000,
            "text": long_text,
            "speaker": 1,
            "speakers": [1],
            "warnings": [],
            "confirmed": True,
        }
    ]
    split = narration.auto_split_long_lines(lines, chars_per_second=15.0)
    assert len(split) >= 2
    assert split[0]["start"] == 0
    assert split[-1]["end"] == 10000
    assert all(part["group"] == 0 and part["speaker"] == 1 for part in split)
    for left, right in zip(split, split[1:]):
        assert left["end"] == right["start"]
    assert "".join(part["text"] for part in split).replace(" ", "") == long_text.replace(" ", "")


def test_numpy_trim_pcm_silence_strips_leading_and_trailing_silence():
    import numpy as np
    from backend.app.modules.tts import tts_engines

    silence = np.zeros(24000 // 2, dtype="<i2").tobytes()  # 0.5s silence
    t = np.arange(24000 // 2, dtype=np.float64) / 24000.0
    tone = (np.sin(2.0 * np.pi * 300.0 * t) * 10000.0).astype("<i2").tobytes()  # 0.5s tone
    raw = silence + tone + silence  # 1.5s total
    trimmed = tts_engines.trim_pcm_silence(raw)
    assert len(trimmed) < len(raw)
    assert len(trimmed) >= len(tone)


@pytest.mark.asyncio
async def test_omnivoice_batch_synthesis_decodes_and_fits_clips(tmp_path):
    import base64
    from backend.app.modules.tts import tts_engines

    clip_pcm = b"\x00\x05" * (24000 // 2)  # 0.5s PCM
    b64 = base64.b64encode(clip_pcm).decode("ascii")

    class FakeClient:
        def __init__(self):
            self.calls = []

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs.get("json")))
            return SimpleNamespace(
                status_code=200,
                text="ok",
                json=lambda: {"sample_rate": 24000, "clips_b64": [b64, b64]},
            )

    client = FakeClient()
    items = [
        {"cue_index": 0, "text": "Câu một", "max_duration_ms": 1500},
        {"cue_index": 1, "text": "Câu hai", "max_duration_ms": 1500},
    ]
    results = await tts_engines.synthesize_omnivoice_batch_pcm(
        client=client,
        api_url="http://gpu-host:8880",
        api_key="",
        items=items,
        voice_id="",
        ref_audio_path=None,
        ref_text="",
        instruct="male",
        speed=1.0,
        temp_dir=tmp_path,
    )
    assert len(results) == 2
    assert len(client.calls) == 1
    assert client.calls[0][0].endswith("/v1/audio/speech/clone-batch")
    assert client.calls[0][1]["texts"] == ["Câu một", "Câu hai"]


def test_encrypt_and_decrypt_secret_roundtrip():
    from backend.app.shared import token_crypto

    key_hex = "a1" * 32
    secret = "AQ.test-secret-key-12345"
    encrypted = token_crypto.encrypt_secret(secret, "market_global_config:gemini_api_key", key_hex)
    assert encrypted.startswith("v1:")
    assert secret not in encrypted
    assert token_crypto.decrypt_secret(encrypted, "market_global_config:gemini_api_key", key_hex) == secret
    with pytest.raises(ValueError):
        token_crypto.decrypt_secret(encrypted, "wrong-purpose", key_hex)


@pytest.mark.asyncio
async def test_gemini_tts_synthesis_retries_429_and_decodes_pcm(tmp_path, monkeypatch):
    import base64
    from backend.app.modules.tts import tts_engines

    clip_pcm = b"\x00\x08" * (24000 // 2)  # 0.5s PCM
    b64 = base64.b64encode(clip_pcm).decode("ascii")
    monkeypatch.setattr(tts_gemini.asyncio, "sleep", AsyncMock())

    class FakeClient:
        def __init__(self):
            self.calls = 0

        async def post(self, url, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(
                    status_code=429,
                    text="rate limited",
                    headers={"Retry-After": "0"},
                )
            return SimpleNamespace(
                status_code=200,
                text="ok",
                headers={},
                json=lambda: {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "audio/L16;codec=pcm;rate=24000",
                                            "data": b64,
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )

    client = FakeClient()
    pcm = await tts_engines.synthesize_gemini_tts_pcm(
        client=client,
        api_key="AQ.fake-key",
        model="gemini-2.5-flash-preview-tts",
        text="Xin chào",
        voice_name="Kore",
        rate=1.0,
        max_duration_ms=1500,
        temp_dir=tmp_path,
        cue_index=0,
    )
    assert client.calls == 2
    assert pcm == clip_pcm


@pytest.mark.asyncio
async def test_render_gemini_tts_mixes_audio_and_reports_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(id=uuid4(), duration=3)
    market = SimpleNamespace(id=uuid4(), chars_per_second=15.0)
    clip_pcm = bytes([5, 0]) * 12000  # 0.5s PCM

    monkeypatch.setattr(
        tts_gemini,
        "synthesize_gemini_tts_pcm",
        AsyncMock(return_value=clip_pcm),
    )

    observed = []

    async def fake_media(*args, **kwargs):
        _ = kwargs
        raw = args[args.index("-i") + 1].read_bytes()
        observed.append(raw)
        args[-1].write_bytes(b"gemini-mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)
    progress_events = []

    async def on_progress(done, total, stage):
        progress_events.append((done, total, stage))

    draft = {
        "provider": "gemini_tts",
        "voices": {"1": "male", "2": "female"},
        "voiceIds": {"male": "Puck", "female": "Kore"},
        "model": "gemini-2.5-flash-preview-tts",
        "rate": 1.0,
        "lines": [
            {"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "Xin chào"},
            {"group": 1, "start": 1200, "end": 2200, "speaker": 2, "text": "Tạm biệt"},
        ],
    }

    await narration.render(
        task,
        market,
        draft,
        gemini_api_key="AQ.fake-key",
        gemini_tts_model="gemini-2.5-flash-preview-tts",
        on_progress=on_progress,
    )

    assert narration.output_path(task, market).read_bytes() == b"gemini-mp3"
    assert len(observed) == 1
    assert observed[0][2000:2004] == bytes([5, 0, 5, 0])  # past the fade at the start of the line
    assert progress_events[0] == (0, 2, "synthesizing")
    assert progress_events[-1] == (2, 2, "encoding")


@pytest.mark.asyncio
async def test_render_resumes_from_cue_cache_after_partial_failure(tmp_path, monkeypatch):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(narration.settings, "GEMINI_TTS_CONCURRENCY", 1)
    task = SimpleNamespace(id=uuid4(), duration=3)
    market = SimpleNamespace(id=uuid4(), chars_per_second=15.0)
    clip_pcm = bytes([5, 0]) * 12000

    calls = []
    fail_second = True

    async def fake_synth(*, text, **kwargs):
        calls.append(text)
        if text == "Câu hai" and fail_second:
            raise tts_engines.TtsEngineError("Lỗi mạng tạm thời")
        return clip_pcm

    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth)

    async def fake_media(*args, **kwargs):
        _ = kwargs
        args[-1].write_bytes(b"resumed-mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)

    draft = {
        "provider": "gemini_tts",
        "voices": {"1": "male", "2": "female"},
        "voiceIds": {"male": "Puck", "female": "Kore"},
        "model": "gemini-2.5-flash-preview-tts",
        "rate": 1.0,
        "lines": [
            {"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "Câu một"},
            {"group": 1, "start": 1200, "end": 2200, "speaker": 2, "text": "Câu hai"},
        ],
    }

    with pytest.raises(narration.ReviewError, match="Lỗi mạng tạm thời"):
        await narration.render(task, market, draft, gemini_api_key="AQ.fake-key")

    # Cue 1 should already be cached on disk
    assert calls == ["Câu một", "Câu hai"]
    assert narration.cue_cache_dir(task, market).is_dir()

    # Second run resumes: skips Cue 1 completely and synthesizes only Cue 2
    fail_second = False
    calls.clear()
    await narration.render(task, market, draft, gemini_api_key="AQ.fake-key")
    assert calls == ["Câu hai"]
    assert narration.output_path(task, market).read_bytes() == b"resumed-mp3"
    # Cache cleaned up after final MP3 is written
    assert not narration.cue_cache_dir(task, market).exists()


@pytest.mark.asyncio
async def test_render_skips_punctuation_only_cues_and_exports_readable_mp3(tmp_path, monkeypatch):
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    task = SimpleNamespace(
        id=uuid4(),
        duration=3,
        file_name="TT062415.mp4",
        resolved_output_folder_id=None,
        target_output_folder_id=None,
    )
    market = SimpleNamespace(id=uuid4(), code="KR", chars_per_second=15.0)
    clip_pcm = bytes([5, 0]) * 12000

    seen_texts = []

    async def fake_synth(*, text, **kwargs):
        seen_texts.append(text)
        return clip_pcm

    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth)

    async def fake_media(*args, **kwargs):
        _ = kwargs
        args[-1].write_bytes(b"final-kr-mp3")

    monkeypatch.setattr(speaker_review, "command", fake_media)

    draft = {
        "provider": "gemini_tts",
        "voices": {"1": "male", "2": "female"},
        "voiceIds": {"male": "Puck", "female": "Kore"},
        "model": "gemini-2.5-flash-preview-tts",
        "rate": 1.0,
        "lines": [
            {"group": 0, "start": 0, "end": 1000, "speaker": 1, "text": "-"},
            {"group": 1, "start": 1000, "end": 1200, "speaker": 1, "text": "..."},
            {"group": 2, "start": 1200, "end": 2200, "speaker": 2, "text": "여보세요"},
        ],
    }

    await narration.render(task, market, draft, gemini_api_key="AQ.fake-key")
    assert seen_texts == ["여보세요"]
    assert narration.output_path(task, market).read_bytes() == b"final-kr-mp3"
    readable = narration.export_path(task, market)
    assert readable is not None
    assert readable.name == "TT062415.KR.mp3"
    assert readable.read_bytes() == b"final-kr-mp3"


@pytest.mark.asyncio
async def test_step2_translation_resumes_from_batch_cache_without_recharging(tmp_path):
    import json
    import httpx
    from backend.app.modules.translation import srt_translator
    from backend.app.shared.srt_utils import SrtCue

    cues = [
        SrtCue(index=1, start="00:00:00,000", end="00:00:02,000", text="Hello one"),
        SrtCue(index=2, start="00:00:02,000", end="00:00:04,000", text="Hello two"),
    ]
    calls = []
    fail_second = True

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = body["messages"][0]["content"]
        calls.append(user_msg)
        if "Hello two" in user_msg and fail_second:
            return httpx.Response(400, text="simulated failure")
        idx = 1 if "Hello one" in user_msg else 2
        translated = "Xin chào một" if idx == 1 else "Xin chào hai"
        return httpx.Response(
            200,
            json={
                "usage": {"input_tokens": 100, "output_tokens": 20},
                "content": [
                    {
                        "type": "tool_use",
                        "name": "submit_srt_translations",
                        "input": {"items": [{"index": idx, "text": translated}]},
                    }
                ],
            },
        )

    cache_dir = tmp_path / "translation-cache"
    with pytest.raises(srt_translator.SrtTranslationError):
        await srt_translator.translate_srt_cues_with_claude(
            cues,
            system_prompt="Translate",
            chars_per_second=15.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.1,
            output_cost_per_mtok=0.5,
            batch_size=1,
            concurrency=1,
            transport=httpx.MockTransport(handler),
            cache_dir=cache_dir,
        )

    assert len(calls) == 2
    assert (cache_dir / "batch_00000.json").is_file()

    # Second run resumes: skips batch 0 completely and only calls Claude for batch 1
    fail_second = False
    calls.clear()
    res = await srt_translator.translate_srt_cues_with_claude(
        cues,
        system_prompt="Translate",
        chars_per_second=15.0,
        api_key="test-key",
        model_name="claude-haiku-5-5",
        input_cost_per_mtok=0.1,
        output_cost_per_mtok=0.5,
        batch_size=1,
        concurrency=1,
        transport=httpx.MockTransport(handler),
        cache_dir=cache_dir,
    )
    assert len(calls) == 1
    assert "Hello two" in calls[0]
    assert [c.text for c in res.cues] == ["Xin chào một", "Xin chào hai"]
    assert res.input_tokens == 100
    assert res.output_tokens == 20


@pytest.mark.asyncio
async def test_emit_narration_update_publishes_lightweight_sse_payload(monkeypatch):
    from backend.app.modules.pipeline import batch_state
    from backend.app.shared import sse_hub

    captured = []

    async def fake_notify(db, payload):
        captured.append(payload)

    monkeypatch.setattr(sse_hub, "emit_pg_notify", fake_notify)
    uid, tid, mid = uuid4(), uuid4(), uuid4()
    await batch_state.emit_narration_update(
        None,
        user_id=uid,
        task_id=tid,
        market_id=mid,
        state="running",
        version=4,
        message=None,
        progress={"completed": 50, "total": 100, "percent": 49, "stage": "synthesizing"},
    )
    assert len(captured) == 1
    ev = captured[0]
    assert ev["event"] == "narration_update"
    assert ev["taskId"] == str(tid)
    assert ev["marketId"] == str(mid)
    assert ev["state"] == "running"
    assert ev["version"] == 4
    assert ev["progress"] == {"completed": 50, "total": 100, "percent": 49, "stage": "synthesizing"}


def test_pipeline_step_cascade_and_auto_assign_speakers():
    from backend.app.schemas.transvoice import _normalize_pipeline_steps

    assert _normalize_pipeline_steps(["tts"]) == ["srt", "translate", "tts", "render"]
    assert _normalize_pipeline_steps(["translate"]) == ["srt", "translate"]
    assert _normalize_pipeline_steps(["srt"]) == ["srt"]

    lines = [
        {"group": 0, "start": 0, "end": 1000, "speaker": 0, "text": "A", "warnings": ["Cần nghe lại để chọn giọng đọc"], "confirmed": False},
        {"group": 1, "start": 1000, "end": 2000, "speaker": 2, "text": "B", "warnings": [], "confirmed": False},
        {"group": 2, "start": 2000, "end": 3000, "speaker": 0, "text": "C", "warnings": ["Chưa xác định rõ người nói"], "confirmed": False},
    ]
    resolved = narration.auto_assign_unresolved_speakers(lines)
    assert [r["speaker"] for r in resolved] == [2, 2, 2]
    assert all(r["confirmed"] is True for r in resolved)
    assert all(r["warnings"] == [] for r in resolved)


@pytest.mark.asyncio
async def test_step2_translation_pauses_cooperatively_and_preserves_cache(tmp_path):
    import httpx
    from backend.app.modules.translation import srt_translator
    from backend.app.shared.srt_utils import SrtCue

    cues = [
        SrtCue(index=1, start="00:00:00,000", end="00:00:02,000", text="One"),
        SrtCue(index=2, start="00:00:02,000", end="00:00:04,000", text="Two"),
    ]
    paused = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal paused
        paused = True
        return httpx.Response(
            200,
            json={
                "usage": {"input_tokens": 50, "output_tokens": 10},
                "content": [
                    {
                        "type": "tool_use",
                        "name": "submit_srt_translations",
                        "input": {"items": [{"index": 1, "text": "Một"}]},
                    }
                ],
            },
        )

    cache_dir = tmp_path / "pause-cache"
    with pytest.raises(srt_translator.TranslationPausedError):
        await srt_translator.translate_srt_cues_with_claude(
            cues,
            system_prompt="Translate",
            chars_per_second=15.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.1,
            output_cost_per_mtok=0.5,
            batch_size=1,
            concurrency=1,
            transport=httpx.MockTransport(handler),
            cache_dir=cache_dir,
            should_pause=lambda: paused,
        )
    # Batch 0 finished before pause and stays cached on disk
    assert (cache_dir / "batch_00000.json").is_file()


def test_multi_market_normalization_and_aggregate_translation_state():
    from backend.app.schemas.transvoice import _normalize_market_ids
    from backend.app.modules.translation import srt_translator

    m1, m2 = uuid4(), uuid4()
    assert _normalize_market_ids([str(m1), str(m2), str(m1)]) == [m1, m2]

    status, pct, path, err = srt_translator._derive_aggregate_translation_state(
        [str(m1), str(m2)],
        {
            str(m1): {"status": "completed", "progressPct": 100, "translatedSrtPath": "a.KR.srt"},
            str(m2): {"status": "translating", "progressPct": 40},
        },
    )
    assert status == "translating"
    assert pct == 70
    assert path == "a.KR.srt"
    assert err is None

    status2, pct2, _, _ = srt_translator._derive_aggregate_translation_state(
        [str(m1), str(m2)],
        {
            str(m1): {"status": "completed", "progressPct": 100},
            str(m2): {"status": "completed", "progressPct": 100},
        },
    )
    assert status2 == "completed"
    assert pct2 == 100


def test_claude_cost_includes_prompt_cache_write_and_read_tokens():
    from backend.app.modules.translation.translation_prompt import estimate_claude_cost_usd

    # 1M base input ($1.00) + 1M cache write ($1.25) + 1M cache read ($0.10) + 1M output ($5.00) = $7.35
    cost = estimate_claude_cost_usd(
        1_000_000,
        1_000_000,
        cache_creation_input_tokens=1_000_000,
        cache_read_input_tokens=1_000_000,
        input_cost_per_mtok=1.0,
        output_cost_per_mtok=5.0,
    )
    assert cost == 7.35




@pytest.mark.asyncio
async def test_step2_auto_condenses_over_budget_cues(tmp_path, monkeypatch):
    from backend.app.modules.translation import srt_translator
    from backend.app.modules.translation import claude_client
    from backend.app.shared.srt_utils import SrtCue

    calls = []

    async def fake_claude(_client, **kwargs):
        calls.append(kwargs["user_payload"])
        if len(calls) == 1:
            # First pass returns a cue way over max_chars (budget is ~15 chars for 1s)
            return (
                [{"index": 1, "text": "Day la mot cau dich rat dai vuot xa ngan sach ky tu cho phep"}],
                100,
                50,
                0,
                0,
            )
        # Second reflection pass condenses it
        return ([{"index": 1, "text": "Cau da rut gon"}], 60, 20, 0, 0)

    monkeypatch.setattr(claude_client, "_call_claude_messages", fake_claude)
    cues = [SrtCue(index=1, start="00:00:00,000", end="00:00:01,000", text="Source text")]
    result = await srt_translator.translate_srt_cues_with_claude(
        cues,
        api_key="test-key",
        model_name="claude-haiku-4-5",
        system_prompt="sys",
        chars_per_second=15.0,
        input_cost_per_mtok=1.0,
        output_cost_per_mtok=5.0,
        cache_dir=tmp_path / "cache",
    )
    assert len(calls) == 2
    assert result.cues[0].text == "Cau da rut gon"
    assert result.input_tokens == 160
    assert result.output_tokens == 70






@pytest.mark.asyncio
async def test_gemini_tts_retries_empty_audio_with_simpler_prompt_and_excludes_prompt_block_usage(
    tmp_path, monkeypatch
):
    import base64
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(tts_gemini.asyncio, "sleep", AsyncMock())
    pcm_bytes = b"\x00\x01" * 2400  # 100ms of 24kHz 16-bit mono PCM
    encoded_pcm = base64.b64encode(pcm_bytes).decode("ascii")

    sent_payloads = []

    class FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body
            self.headers = {}
            self.text = ""

        def json(self):
            return self._body

    responses = [
        # Variant 1: prompt-level block -> must NOT add tokens to usage_out
        FakeResp(
            200,
            {
                "promptFeedback": {"blockReason": "SAFETY"},
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 0},
            },
        ),
        # Variant 2: candidate finishReason OTHER with empty parts -> bills input tokens only
        FakeResp(
            200,
            {
                "candidates": [{"finishReason": "OTHER", "content": {"parts": []}}],
                "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 0},
            },
        ),
        # Variant 3: succeeds with audio
        FakeResp(
            200,
            {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": encoded_pcm}}
                            ]
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 100},
            },
        ),
    ]

    class FakeClient:
        async def post(self, url, *, json, headers, timeout):
            sent_payloads.append(json)
            return responses.pop(0)

    usage = {}
    out = await tts_engines.synthesize_gemini_tts_pcm(
        client=FakeClient(),  # type: ignore[arg-type]
        api_key="test-key",
        model="gemini-2.5-flash-preview-tts",
        text="Xin chao",
        voice_name="Kore",
        rate=1.0,
        max_duration_ms=2000,
        temp_dir=tmp_path,
        cue_index=0,
        usage_out=usage,
    )
    assert out == pcm_bytes
    assert len(sent_payloads) == 3
    assert all("safetySettings" in p for p in sent_payloads)
    assert sent_payloads[1]["contents"][0]["parts"][0]["text"] == "Say aloud: Xin chao"
    assert sent_payloads[2]["contents"][0]["parts"][0]["text"] == "Xin chao"
    assert usage == {"input_tokens": 35, "output_tokens": 100}


@pytest.mark.asyncio
async def test_gemini_tts_gracefully_skips_persistent_empty_audio_cue_without_aborting_job(
    tmp_path, monkeypatch
):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(narration.settings, "ANTHROPIC_API_KEY", "")
    pcm_ok = b"\x00\x02" * 2400

    async def fake_synth_gemini(**kwargs):
        if kwargs["text"] == "Blocked line":
            raise tts_engines.GeminiEmptyAudioError(
                "Gemini TTS không trả về dữ liệu âm thanh cho câu thoại này.",
                finish_reason="OTHER",
            )
        return pcm_ok

    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth_gemini)

    async def fake_encode(*args, **kwargs):
        args[-1].write_bytes(b"mp3-ok")

    monkeypatch.setattr(speaker_review, "command", fake_encode)

    task = SimpleNamespace(id=uuid4(), duration=5)
    market = SimpleNamespace(id=uuid4(), target_language="Tiếng Việt")
    draft = {
        "provider": "gemini_tts",
        "voices": {"1": "female"},
        "voiceIds": {"female": "Kore"},
        "rate": 1,
        "lines": [
            {"group": 0, "start": 0, "end": 1500, "speaker": 1, "text": "Blocked line"},
            {"group": 1, "start": 2000, "end": 3500, "speaker": 1, "text": "Valid line"},
        ],
    }
    await narration.render(
        task,
        market,
        draft,
        gemini_api_key="test-key",
        gemini_tts_model="gemini-2.5-flash-preview-tts",
    )
    assert narration.output_path(task, market).is_file()


@pytest.mark.asyncio
async def test_gemini_tts_fatal_auth_error_still_aborts_job(tmp_path, monkeypatch):
    from backend.app.modules.tts import tts_engines

    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))

    async def fake_synth_gemini(**kwargs):
        raise tts_engines.TtsEngineError(
            "API key Gemini không hợp lệ hoặc không có quyền truy cập mô hình tạo giọng đọc."
        )

    monkeypatch.setattr(tts_gemini, "synthesize_gemini_tts_pcm", fake_synth_gemini)

    task = SimpleNamespace(id=uuid4(), duration=5)
    market = SimpleNamespace(id=uuid4(), target_language="Tiếng Việt")
    draft = {
        "provider": "gemini_tts",
        "voices": {"1": "female"},
        "voiceIds": {"female": "Kore"},
        "rate": 1,
        "lines": [
            {"group": 0, "start": 0, "end": 1500, "speaker": 1, "text": "Hello"},
        ],
    }
    with pytest.raises(narration.ReviewError, match="API key Gemini không hợp lệ"):
        await narration.render(
            task,
            market,
            draft,
            gemini_api_key="bad-key",
            gemini_tts_model="gemini-2.5-flash-preview-tts",
        )


@pytest.mark.asyncio
async def test_generate_from_saved_force_supersedes_running_job_and_switches_provider(monkeypatch):
    from fastapi import HTTPException
    from backend.app.modules.narration import router as narration_endpoint

    task_id, market_id, user_id = uuid4(), uuid4(), uuid4()
    row = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="running",
        version=3,
        message="Quota exceeded",
        locked_by=uuid4(),
        locked_at="2026-12-07T00:00:00Z",
        draft={
            "provider": "omnivoice",
            "fingerprint": "fp-1",
            "voices": {"1": "male", "2": "female"},
            "progress": {"completed": 15, "total": 40, "percent": 37, "stage": "synthesizing"},
            "lines": [
                {"group": 0, "start": 0, "end": 1500, "speaker": 1, "text": "Xin chao", "warnings": [], "confirmed": True},
            ],
        },
    )
    task = SimpleNamespace(id=task_id, user_id=user_id)
    market = SimpleNamespace(
        id=market_id,
        tts_voice_male="Puck",
        tts_voice_female="Kore",
        tts_speaking_rate=1.0,
    )
    global_cfg = SimpleNamespace(tts_provider="gemini_tts", gemini_tts_model="gemini-2.5-flash-preview-tts", gemini_api_key_encrypted="")
    monkeypatch.setattr(narration.settings, "GEMINI_API_KEY", "test-key")

    class FakeDb:
        async def get(self, model, key, **kwargs):
            if model is narration_endpoint.Narration:
                return row
            if model is narration_endpoint.MarketGlobalConfig or getattr(model, "__name__", "") == "MarketGlobalConfig":
                return global_cfg
            return None

        async def commit(self):
            return None

    fake_db = FakeDb()
    monkeypatch.setattr(narration_draft, "inputs", lambda _t, _m: ("a", "b"))
    monkeypatch.setattr(narration_draft, "fingerprint", lambda *_args: "fp-1")
    monkeypatch.setattr(narration, "_safe_emit_narration_update", AsyncMock())

    # Without force=True, a running job is rejected with 409
    with pytest.raises(HTTPException) as exc_info:
        await narration_endpoint.generate_from_saved(force=False, ctx=(fake_db, task, market))
    assert exc_info.value.status_code == 409

    # With force=True, supersedes running job and switches provider (omnivoice -> gemini_tts)
    # cleanly, dropping the previous provider's stale progress
    res = await narration_endpoint.generate_from_saved(force=True, ctx=(fake_db, task, market))
    assert res["state"] == "queued"
    assert row.version == 4
    assert row.locked_by is None
    assert row.locked_at is None
    assert row.message is None
    assert row.draft["provider"] == "gemini_tts"
    assert "progress" not in row.draft




@pytest.mark.asyncio
async def test_claude_tool_use_parses_stringified_items_and_retries_missing_items(monkeypatch):
    from backend.app.modules.translation import claude_client

    monkeypatch.setattr(claude_client.asyncio, "sleep", AsyncMock())

    class FakeResp:
        def __init__(self, body: dict):
            self.status_code = 200
            self._body = body
            self.headers = {}
            self.text = ""

        def json(self):
            return self._body

    responses = [
        # Attempt 1: tool_use with missing items -> should retry
        FakeResp(
            {
                "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "name": "submit_srt_translations", "input": {}}],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        ),
        # Attempt 2: tool_use with stringified JSON array -> should parse cleanly
        FakeResp(
            {
                "stop_reason": "tool_use",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "submit_srt_translations",
                        "input": {"items": '[{"index": 1, "text": "Xin chao"}]'},
                    }
                ],
                "usage": {"input_tokens": 12, "output_tokens": 8},
            }
        ),
    ]

    class FakeClient:
        async def post(self, url, *, headers, json):
            return responses.pop(0)

    items, in_tok, out_tok, _cw, _cr = await claude_client._call_claude_messages(
        FakeClient(),  # type: ignore[arg-type]
        api_key="test-key",
        model_name="claude-haiku-4-5",
        system_prompt="sys",
        user_payload="payload",
    )
    assert items == [{"index": 1, "text": "Xin chao"}]
    assert in_tok == 12
    assert out_tok == 8




def test_voice_catalog_loads_omnivoice_assets_and_resolves_languages():
    from backend.app.modules.tts import tts_engines
    from backend.app.modules.tts import voice_catalog

    voice_catalog.clear_catalog_cache()
    langs = voice_catalog.list_catalog_languages()
    lang_codes = {item["code"] for item in langs}
    assert {"en", "ko", "fil", "vi", "id", "ja", "th"}.issubset(lang_codes)
    assert voice_catalog.resolve_catalog_language("PH", "Tiếng Tagalog") == "fil"
    assert voice_catalog.resolve_catalog_language("KR", "Tiếng Hàn") == "ko"
    assert voice_catalog.resolve_catalog_language("US", "Tiếng Anh") == "en"

    en_female = voice_catalog.get_recommended_voice("en", "female")
    assert en_female is not None
    assert en_female.voice_id == "F3_d4"
    assert en_female.cps == 14.89
    assert en_female.ref_text
    assert en_female.wav_path.is_file()
    assert tts_engines.resolve_voice_sample_file(en_female.relative_path) == en_female.wav_path


def test_polish_reference_wav_trims_leading_silence_and_boosts_quiet_audio(tmp_path):
    import array
    import math
    import wave
    from backend.app.modules.tts import tts_engines

    wav_path = tmp_path / "quiet_leading.wav"
    sr = tts_engines.SAMPLE_RATE
    # 0.50s silence + 2.0s quiet 440Hz sine (amplitude 500 -> ~ -39 dBFS)
    samples = array.array("h", [0] * int(sr * 0.5))
    for i in range(int(sr * 2.0)):
        samples.append(int(500 * math.sin(2.0 * math.pi * 440.0 * i / sr)))
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())

    tts_voice_samples._polish_reference_wav(wav_path)

    with wave.open(str(wav_path), "rb") as wf:
        polished = array.array("h")
        polished.frombytes(wf.readframes(wf.getnframes()))
    # Leading 0.50s silence trimmed down to ~0.05s -> total duration ~2.05s instead of 2.50s
    assert len(polished) / float(sr) < 2.15
    # Quiet peak boosted significantly without clipping
    peak = max(abs(s) for s in polished)
    assert peak > 3000
    assert peak <= 32767


@pytest.mark.asyncio
async def test_omnivoice_batch_retry_preserves_voice_id_and_seed(tmp_path):
    import base64
    import io
    import json
    import wave
    import httpx
    from backend.app.modules.tts import tts_engines

    captured_clone_forms: list[str] = []
    captured_batch_payload: dict = {}

    # 2.5s PCM clip exceeding a 1.0s cue window to trigger _retry
    long_pcm = b"\x01\x02" * (tts_engines.SAMPLE_RATE * 2)
    short_pcm = b"\x01\x02" * (tts_engines.SAMPLE_RATE // 2)
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(tts_engines.SAMPLE_RATE)
        wf.writeframes(short_pcm)
    short_wav = wav_buf.getvalue()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/clone-batch"):
            captured_batch_payload.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={"clips_b64": [base64.b64encode(long_pcm).decode("ascii")]},
            )
        if request.url.path.endswith("/clone"):
            captured_clone_forms.append(request.content.decode("utf-8", errors="ignore"))
            return httpx.Response(200, content=short_wav)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        clips = await tts_engines.synthesize_omnivoice_batch_pcm(
            client=client,
            api_url="http://127.0.0.1:8880",
            api_key="",
            items=[{"cue_index": 0, "text": "Long sentence", "max_duration_ms": 1000}],
            voice_id="registered_vid_123",
            ref_audio_path=None,
            ref_text="Ref transcript",
            instruct="female",
            speed=1.0,
            temp_dir=tmp_path,
            seed=63,
        )

    assert len(clips) == 1
    assert captured_batch_payload["voice_id"] == "registered_vid_123"
    assert captured_batch_payload["seed"] == 63
    assert len(captured_clone_forms) == 1
    assert "registered_vid_123" in captured_clone_forms[0]
    assert "63" in captured_clone_forms[0]


@pytest.mark.asyncio
async def test_attach_provider_config_omnivoice_auto_fallbacks_to_catalog(monkeypatch):
    from backend.app.modules.tts import voice_catalog

    voice_catalog.clear_catalog_cache()
    task = SimpleNamespace(id=uuid4(), duration=5)
    market = SimpleNamespace(
        id=uuid4(),
        code="KR",
        target_language="Tiếng Hàn",
        tts_ref_audio_male="",
        tts_ref_text_male="",
        tts_ref_audio_female="",
        tts_ref_text_female="",
        tts_speaking_rate=1.0,
    )
    monkeypatch.setattr(narration_draft, "inputs", lambda t, m: ("src", "trg"))
    monkeypatch.setattr(narration_draft, "fingerprint", lambda *args: "fp-ok")

    class FakeDb:
        async def get(self, model, _pk):
            return SimpleNamespace(tts_provider="omnivoice")

    draft = {
        "fingerprint": "fp-ok",
        "voices": {"1": "male", "2": "female"},
        "lines": [
            {"group": 0, "start": 0, "end": 1500, "speaker": 1, "text": "안녕하세요"},
            {"group": 1, "start": 1600, "end": 3000, "speaker": 2, "text": "반갑습니다"},
        ],
    }
    await narration.attach_provider_config(FakeDb(), task, market, draft)
    assert draft["provider"] == "omnivoice"
    assert draft["refAudio"]["male"].startswith("catalog/omnivoice/ko/")
    assert draft["refAudio"]["female"].startswith("catalog/omnivoice/ko/")
    assert draft["refText"]["male"]
    assert draft["refText"]["female"]
    assert isinstance(draft["refSeed"]["male"], int) and draft["refSeed"]["male"] > 0
    assert isinstance(draft["refSeed"]["female"], int) and draft["refSeed"]["female"] > 0


def test_vectorized_mix_into_track_clips_int16_accurately():
    import io
    import numpy as np

    buf = io.BytesIO()
    # The values under test sit past the edge fades.
    pad = np.zeros(1000, dtype="<i2")
    first = np.concatenate([pad, np.array([20000, -25000, 1000, 0], dtype="<i2"), pad]).tobytes()
    second = np.concatenate([pad, np.array([20000, -20000, -500, 1234], dtype="<i2"), pad]).tobytes()
    narration_render._mix_into_track(buf, 0, first)
    narration_render._mix_into_track(buf, 0, second)

    result = np.frombuffer(buf.getvalue(), dtype="<i2")
    assert result[1000:1004].tolist() == [32767, -32768, 500, 1234]


@pytest.mark.asyncio
async def test_fit_pcm_to_window_combines_base_tempo_into_single_atempo_pass(monkeypatch):
    from backend.app.modules.tts import tts_engines

    # 2000ms of non-silent PCM, target window 1000ms, base_tempo 1.2 -> single combined atempo pass
    pcm = (b"\x00\x20" * (tts_engines.SAMPLE_RATE * 2))
    tempo_calls = []

    def fake_atempo(raw, tempo):
        tempo_calls.append(round(float(tempo), 3))
        out_len = max(tts_engines.BYTES_PER_MS, int(len(raw) / tempo))
        out_len -= out_len % 2
        return raw[:out_len]

    monkeypatch.setattr(tts_audio, "apply_pcm_atempo", fake_atempo)
    out = await tts_engines.fit_pcm_to_window(
        pcm,
        1000,
        base_tempo=1.2,
        allow_short_compress=True,
    )
    assert len(tempo_calls) == 1
    assert tempo_calls[0] > 2.0
    assert len(out) <= 1000 * tts_engines.BYTES_PER_MS


def test_omnivoice_fit_ignores_empty_duration_retry_and_skips_ultra_short(monkeypatch):
    import asyncio
    from backend.app.modules.tts import tts_engines

    # 2.2s active PCM (> 1.95x of 1000ms) vs 1.4s active PCM (<= 1.95x of 1000ms)
    severe_pcm = b"\x00\x20" * int(tts_engines.SAMPLE_RATE * 2.2)
    moderate_pcm = b"\x00\x20" * int(tts_engines.SAMPLE_RATE * 1.4)

    def fake_atempo(raw, tempo):
        out_len = max(tts_engines.BYTES_PER_MS * 60, int(len(raw) / tempo))
        out_len -= out_len % 2
        return raw[:out_len]

    monkeypatch.setattr(tts_audio, "apply_pcm_atempo", fake_atempo)

    # Case 1: severe overflow (>1.95x) on 1000ms calls retry_with_duration; empty retry must NOT wipe initial_pcm
    retry_calls = []

    async def empty_retry(target_sec: float) -> bytes:
        retry_calls.append(target_sec)
        return b""

    out_1s = asyncio.run(
        tts_omnivoice._fit_single_pcm_to_window(
            initial_pcm=severe_pcm,
            max_duration_ms=1000,
            retry_with_duration=empty_retry,
        )
    )
    assert len(retry_calls) == 1
    assert len(out_1s) >= tts_engines.BYTES_PER_MS * 60
    assert len(out_1s) <= 1000 * tts_engines.BYTES_PER_MS

    # Case 2: moderate overflow (1.4x <= 1.95x) skips GPU HTTP retry and fits directly via atempo
    mod_retry_calls = []

    async def fail_if_called(target_sec: float) -> bytes:
        mod_retry_calls.append(target_sec)
        return b""

    out_mod = asyncio.run(
        tts_omnivoice._fit_single_pcm_to_window(
            initial_pcm=moderate_pcm,
            max_duration_ms=1000,
            retry_with_duration=fail_if_called,
        )
    )
    assert mod_retry_calls == []
    assert len(out_mod) >= tts_engines.BYTES_PER_MS * 60
    assert len(out_mod) <= 1000 * tts_engines.BYTES_PER_MS

    # Case 3: 640ms window (target_sec ~0.614s < 0.85s) skips retry completely even on severe overflow
    out_short = asyncio.run(
        tts_omnivoice._fit_single_pcm_to_window(
            initial_pcm=severe_pcm,
            max_duration_ms=640,
            retry_with_duration=fail_if_called,
        )
    )
    assert mod_retry_calls == []
    assert len(out_short) >= tts_engines.BYTES_PER_MS * 60
    assert len(out_short) <= 640 * tts_engines.BYTES_PER_MS


def _kr_market(**chosen_here):
    """The shared Korean market, with voices chosen on this machine."""
    from backend.app.models.market import Market
    from backend.app.shared.market_machine_settings import save_machine_settings

    fields = {"chars_per_second": 8.0, "tts_speaking_rate": 1.0}
    market = Market(id=uuid4(), user_id=uuid4(), code="KR", name="KR", target_language="Tiếng Hàn", **fields)
    save_machine_settings(market, **chosen_here)
    return market


def _male_draft():
    line = {"group": 0, "start": 0, "end": 1500, "speaker": 1, "text": "안녕하세요"}
    return {"fingerprint": "fp-ok", "voices": {"1": "male"}, "lines": [line]}


async def _attach_through_the_api(monkeypatch, market):
    """What the generate button does: load the market in the route, then fix the voice in the draft."""
    from backend.app.modules.tts import voice_catalog

    voice_catalog.clear_catalog_cache()
    monkeypatch.setattr(narration_draft, "inputs", lambda t, m: ("src", "trg"))
    monkeypatch.setattr(narration_draft, "fingerprint", lambda *args: "fp-ok")
    profile = SimpleNamespace(id=uuid4(), role="member")
    db, cloud_db = AsyncMock(), AsyncMock()
    db.get.return_value = SimpleNamespace(id=uuid4(), user_id=profile.id, duration=5)
    cloud_db.get.return_value = market
    _, task, loaded = await context(uuid4(), market.id, profile, db, cloud_db)
    db.get.return_value = SimpleNamespace(tts_provider="omnivoice")
    draft = _male_draft()
    await narration.attach_provider_config(db, task, loaded, draft)
    return draft


@pytest.mark.asyncio
async def test_narration_uses_this_machines_voice_and_rate(monkeypatch):
    from backend.app.shared.market_machine_settings import save_machine_settings

    market = _kr_market()
    save_machine_settings(
        market, tts_speaking_rate=1.3, tts_ref_audio_male="catalog/omnivoice/ko/vxM1_d4.wav", tts_ref_text_male="mẫu"
    )
    draft = await _attach_through_the_api(monkeypatch, market)
    assert draft["rate"] == 1.3
    assert (draft["refAudio"]["male"], draft["refText"]["male"]) == ("catalog/omnivoice/ko/vxM1_d4.wav", "mẫu")
    assert market.tts_speaking_rate == 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["catalog/omnivoice/ko/removed.wav", ".voices/other-machine/male.wav"])
async def test_missing_chosen_voice_stops_with_a_clear_message(monkeypatch, missing):
    with pytest.raises(narration.ReviewError) as err:
        await _attach_through_the_api(monkeypatch, _kr_market(tts_ref_audio_male=missing))
    assert str(err.value) == (
        "Máy này thiếu file giọng nam của thị trường KR. Hãy chọn lại giọng trong mục Thị trường."
    )


@pytest.mark.asyncio
async def test_recommended_voice_brings_its_own_transcript(monkeypatch):
    draft = await _attach_through_the_api(monkeypatch, _kr_market(tts_ref_text_male="câu mẫu của giọng khác"))
    assert draft["refAudio"]["male"].startswith("catalog/omnivoice/ko/")
    assert draft["refText"]["male"] not in ("", "câu mẫu của giọng khác")


@pytest.mark.asyncio
async def test_narration_worker_uses_this_machines_characters_per_second(monkeypatch):
    from backend.app.core import local_db
    from backend.app.shared.market_machine_settings import save_machine_settings
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    market = _kr_market()
    save_machine_settings(market, chars_per_second=12.0)
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, execution_options={"schema_translate_map": {"public": None}}
    )
    async with engine.begin() as conn:
        for ddl in local_db._LOCAL_DDL_STATEMENTS:
            await conn.exec_driver_sql(ddl)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        db.add(
            Narration(
                task_id=uuid4(), market_id=market.id, state="preparing", version=1, draft={},
                volume=speaker_review.volume_id(create=True),
            )
        )
        await db.commit()

    @asynccontextmanager
    async def cloud():
        async def get(model, _key, **_kwargs):
            return market if model is Market else None

        yield SimpleNamespace(get=get)

    seen = {}

    async def _prepare(_task, loaded):
        seen["cps"] = loaded.chars_per_second
        raise narration.ReviewError("stop here")

    monkeypatch.setattr(narration, "AsyncSessionLocal", cloud)
    monkeypatch.setattr(narration.local_db, "LocalAsyncSessionLocal", factory)
    monkeypatch.setattr(narration, "prepare", _prepare)
    monkeypatch.setattr(narration, "_safe_emit_narration_update", AsyncMock())
    await narration.process_next()
    await engine.dispose()
    assert seen["cps"] == 12.0
