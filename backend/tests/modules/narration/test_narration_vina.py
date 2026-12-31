"""Narration made with vina-tts: the right voice, inside each line's time, without the GPU lane."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from backend.app.modules.narration import narration_render, narration_vina
from backend.app.modules.narration.narration_errors import ReviewError
from backend.app.modules.speakers import speaker_review
from backend.app.modules.tts import tts_vina
from backend.app.modules.tts.tts_common import TtsEngineError
from backend.app.shared import machine_settings, resource_lanes


def _tone(seconds, level=3000):
    t = np.arange(int(24000 * seconds)) / 24000
    return (np.sin(2 * np.pi * 220 * t) * level).astype("<i2").tobytes()


def _line(start, end, speaker=1, text="안녕하세요", **extra):
    return {"group": start, "start": start, "end": end, "speaker": speaker, "text": text, **extra}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """Renders with a fake engine; `track` is the mixed audio before it becomes an MP3."""
    monkeypatch.setattr(speaker_review.settings, "MEDIA_DATA_DIR", str(tmp_path))
    out = SimpleNamespace(calls=[], track=None, progress=[], seconds=0.5, error=None, clip=None)

    async def speak(*, text, language, voice, speed=1.0, **_kw):
        out.calls.append((text, language, voice, speed))
        if out.error:
            raise TtsEngineError(out.error)
        return out.clip if out.clip is not None else _tone(out.seconds / speed)

    async def encode(*args, **_kw):
        out.track = np.frombuffer(args[args.index("-i") + 1].read_bytes(), dtype="<i2")
        args[-1].write_bytes(b"mp3")

    async def progress(done, total, stage):
        out.progress.append((done, total, stage))

    async def no_shortening(*_a, **_kw):
        return None

    async def server_is_up(*_a, **_kw):
        return None

    monkeypatch.setattr(tts_vina, "wait_until_up", server_is_up)
    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", speak)
    monkeypatch.setattr(speaker_review, "command", encode)
    monkeypatch.setattr(narration_vina, "condense_single_cue_text", no_shortening)
    task = SimpleNamespace(id=uuid4(), duration=6, file_name="TT1.mp4", resolved_output_folder_id=None,
                           target_output_folder_id=None)
    market = SimpleNamespace(id=uuid4(), code="KR", chars_per_second=8.0, target_language="Tiếng Hàn")

    async def render(lines, **draft):
        full = {"provider": "vina_tts", "voices": {"1": "male", "2": "female"}, "language": "ko", "rate": 1.0,
                "voiceIds": {"male": "M2", "female": "F4"}, "lines": lines, **draft}
        await narration_render.render(task, market, full, on_progress=progress)

    out.render, out.task, out.market = render, task, market
    return out


def _peak(track, start_ms, end_ms):
    return int(np.abs(track[start_ms * 24:end_ms * 24].astype(np.int32)).max())


@pytest.mark.asyncio
async def test_each_role_uses_its_voice_and_the_market_language(studio):
    await studio.render([_line(0, 1000), _line(2000, 3000, speaker=2, text="네")], rate=1.2)
    assert sorted(studio.calls) == [("네", "ko", "F4", 1.2), ("안녕하세요", "ko", "M2", 1.2)]
    assert studio.progress[-1] == (2, 2, "encoding")
    assert _peak(studio.track, 100, 300) > 500 and _peak(studio.track, 2100, 2300) > 500
    assert _peak(studio.track, 1200, 1900) == 0


@pytest.mark.asyncio
async def test_long_line_does_not_run_into_the_next_one(studio):
    studio.seconds = 4.0
    await studio.render([_line(0, 1000), _line(1700, 5000, speaker=2, text="네")])
    assert _peak(studio.track, 1665, 1698) == 0
    assert max(speed for text, _l, _v, speed in studio.calls if text != "네") > 1.0


@pytest.mark.asyncio
async def test_failed_job_continues_from_the_lines_already_made(studio, monkeypatch):
    lines = [_line(0, 1000), _line(2000, 3000, speaker=2, text="네")]
    real = tts_vina.synthesize_vina_pcm

    async def fails_on_second(**kw):
        if kw["text"] == "네":
            raise TtsEngineError("dừng")
        return await real(**kw)

    monkeypatch.setattr(narration_vina, "_lines_at_once", lambda: 1)
    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", fails_on_second)
    with pytest.raises(ReviewError, match="dừng"):
        await studio.render(lines)
    studio.calls.clear()
    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", real)
    await studio.render(lines)
    assert [c[0] for c in studio.calls] == ["네"]


@pytest.mark.asyncio
async def test_another_voice_is_made_again(studio, monkeypatch):
    monkeypatch.setattr(narration_render, "clear_cue_cache_keep_qc_report", lambda _root: None)
    await studio.render([_line(0, 1000)])
    await studio.render([_line(0, 1000)])
    assert len(studio.calls) == 1
    await studio.render([_line(0, 1000)], voiceIds={"male": "M5", "female": "F4"})
    assert [c[2] for c in studio.calls] == ["M2", "M5"]


@pytest.mark.asyncio
async def test_climax_line_is_only_louder(studio):
    lines = [_line(0, 1000), _line(2000, 3000, climax=True, climaxManual=True)]
    await studio.render(lines, climax={"enabled": True, "threshold": 0.8, "gainDb": 4.0, "geminiStyle": ""})
    assert {c[2] for c in studio.calls} == {"M2"}
    assert _peak(studio.track, 2100, 2300) > _peak(studio.track, 100, 300) * 1.2


@pytest.mark.asyncio
async def test_line_without_sound_is_flagged_not_fatal(studio, monkeypatch):
    reports = []
    monkeypatch.setattr(narration_render, "_write_qc_report", lambda *a, **kw: reports.append((a[2], kw)))
    studio.clip = b""
    await studio.render([_line(0, 1000)])
    assert (len(reports[0][0]), reports[0][0][0]["start"], reports[0][1]) == (1, 0, {"checked": 1})


@pytest.mark.asyncio
async def test_refused_line_is_flagged_and_the_rest_is_read(studio, monkeypatch):
    reports = []
    monkeypatch.setattr(narration_render, "_write_qc_report", lambda *a, **kw: reports.append(a[2]))
    real = tts_vina.synthesize_vina_pcm

    async def refuses_one(**kw):
        if kw["text"] == "네":
            raise tts_vina.LineRefusedError("x")
        return await real(**kw)

    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", refuses_one)
    await studio.render([_line(0, 1000), _line(2000, 3000, speaker=2, text="네")])
    assert [r["start"] for r in reports[0]] == [2000]
    assert _peak(studio.track, 100, 300) > 500


@pytest.mark.asyncio
async def test_jobs_share_the_limit_of_the_machine(tmp_path, studio, monkeypatch):
    running, most = 0, 0

    async def speak(**_kw):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return _tone(0.3)

    monkeypatch.setattr(tts_vina, "synthesize_vina_pcm", speak)
    monkeypatch.setattr(narration_vina, "_lines_at_once", lambda: 2)

    async def job(n):
        entries = [{"role": "male", "text": f"{n}-{i}", "max_duration_ms": 1000} for i in range(4)]

        async def on_clip(*_a):
            return None

        await narration_vina.synthesize_entries(
            entries, draft={"language": "ko"}, market=studio.market, cache_root=tmp_path / str(n), on_clip=on_clip
        )

    await asyncio.gather(*(job(n) for n in range(3)))
    assert most == 2


@pytest.mark.asyncio
async def test_job_keeps_its_provider_and_leaves_the_gpu_free(studio, monkeypatch):
    machine_settings.save_tts_provider("omnivoice")

    def taken(*_a, **_kw):
        raise AssertionError("the GPU lane was used")

    monkeypatch.setattr(resource_lanes.lanes.gpu_compute, "hold", taken)
    await studio.render([_line(0, 1000)])
    assert len(studio.calls) == 1
