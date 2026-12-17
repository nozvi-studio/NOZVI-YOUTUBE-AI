"""Early separation must never block, outrank or mislead a render."""

import asyncio
from pathlib import Path
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.modules.render import background_audio, vocal_separator
from backend.app.shared import resource_lanes
from backend.app.shared.resource_lanes import (
    PRIORITY_ASR,
    PRIORITY_BACKGROUND,
    PRIORITY_TTS,
    PriorityLane,
)

SRT = "1\n00:00:01,000 --> 00:00:02,000\nhello\n"


class _World:
    """Two real videos on disk, one lane, and a separator that works in small steps."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.root = tmp_path
        self.lane = PriorityLane("gpu")
        self.tasks: dict = {}
        self.runs: list[tuple[str, int]] = []
        self.step = threading.Event()
        self.started = threading.Event()
        self.steps = 20
        monkeypatch.setattr(background_audio.settings, "MEDIA_DATA_DIR", str(tmp_path))
        monkeypatch.setattr(background_audio.settings, "WORKER_PROCESSES", 1)
        monkeypatch.setattr(background_audio, "_gate", asyncio.Lock())
        monkeypatch.setattr(background_audio, "POLL_SEC", 0.02)
        monkeypatch.setattr(vocal_separator, "_task_locks", {})
        monkeypatch.setattr(vocal_separator, "_separate_video_audio_sync", self._separate)

        async def _lane():
            return self.lane

        async def _load(task_id):
            return self.tasks.get(task_id)

        async def _milestone(**_kw):
            return True

        monkeypatch.setattr(background_audio, "_pick_lane", _lane)
        monkeypatch.setattr(background_audio, "_load_task", _load)
        monkeypatch.setattr(background_audio.job_tracker, "record_job_run_milestone", _milestone)

    def add(self, name: str, **extra):
        folder = self.root / name
        folder.mkdir()
        (folder / f"{name}.mp4").write_bytes(b"v")
        (folder / f"{name}.srt").write_text(SRT, encoding="utf-8")
        task = SimpleNamespace(
            id=uuid4(), user_id=uuid4(), file_name=f"{name}.mp4", resolved_output_folder_id=name,
            target_output_folder_id=None, duration=60.0, status="completed",
            pipeline_steps=["srt", "translate", "tts"], render_overrides=None, **extra,
        )
        self.tasks[task.id] = task
        return task

    def _separate(self, video_path, output_path, *, should_cancel=None, checkpoint=None, **_kw):
        self.started.set()
        for _ in range(self.steps):
            if should_cancel and should_cancel():
                raise vocal_separator.VocalSeparationCancelled("stop")
            if checkpoint:
                checkpoint()
            self.step.wait(0.005)
        self.runs.append((video_path.stem, self.lane.in_use))
        output_path.write_bytes(b"a" * 5000)
        return output_path

    def render(self, task):
        return background_audio.ensure_for_render(
            task, self.root / task.resolved_output_folder_id / task.file_name, duration_sec=60.0
        )


@pytest.fixture
def world(tmp_path, monkeypatch):
    return _World(tmp_path, monkeypatch)


@pytest.mark.parametrize("same_video", [True, False])
def test_render_does_not_deadlock_with_a_paused_early_separation(world, same_video):
    a, b = world.add("A"), world.add("B")

    async def _run():
        release_ocr = asyncio.Event()

        async def _ocr():
            async with world.lane.hold(priority=PRIORITY_ASR):
                await release_ocr.wait()

        early = asyncio.create_task(background_audio.separate_early(a.id))
        await asyncio.to_thread(world.started.wait, 2)
        ocr = asyncio.create_task(_ocr())  # the early run lends its slot and is paused
        while world.lane.in_use and not world.lane.waiting:
            await asyncio.sleep(0.005)
        render = asyncio.create_task(world.render(a if same_video else b))
        await asyncio.sleep(0.05)
        assert not render.done()

        async def _busy_tts():  # endless higher-priority work must not starve a needed run
            while not render.done():
                async with world.lane.hold(priority=PRIORITY_TTS):
                    await asyncio.sleep(0.005)

        tts = [asyncio.create_task(_busy_tts()) for _ in range(2)]
        release_ocr.set()
        path = await asyncio.wait_for(render, 5)
        await asyncio.gather(early, ocr, *tts)
        return path

    path = asyncio.run(_run())
    assert path.is_file()
    assert [name for name, _ in world.runs] == (["A"] if same_video else ["A", "B"])
    assert all(in_use == 1 for _, in_use in world.runs)
    assert world.lane.snapshot() == {"in_use": 0, "waiting": 0, "capacity": 1}


def test_early_track_is_redone_once_when_srt_timing_changed(world):
    a = world.add("A")
    srt = world.root / "A" / "A.srt"

    async def _run():
        await background_audio.separate_early(a.id)
        srt.write_text(SRT.replace("hello", "xin chào"), encoding="utf-8")
        assert not background_audio._is_outdated(a, srt)  # text edits do not matter
        srt.write_text(SRT + "\n2\n00:00:09,000 --> 00:00:11,000\nnew\n", encoding="utf-8")
        await asyncio.gather(world.render(a), world.render(a))
        srt.write_text(SRT, encoding="utf-8")
        await world.render(a)

    asyncio.run(_run())
    assert [name for name, _ in world.runs] == ["A", "A"]


def test_early_separation_stops_when_the_video_is_deleted(world):
    a = world.add("A")
    world.steps = 10_000

    async def _run():
        early = asyncio.create_task(background_audio.separate_early(a.id))
        await asyncio.to_thread(world.started.wait, 2)
        del world.tasks[a.id]
        await asyncio.wait_for(early, 2)

    asyncio.run(_run())
    assert world.runs == [] and world.lane.in_use == 0


@pytest.mark.parametrize(
    "change", [{"pipeline_steps": ["srt", "translate"]}, {"status": "cancelled"}]
)
def test_early_separation_is_skipped_when_render_will_not_use_it(world, change):
    a = world.add("A")
    for key, value in change.items():
        setattr(a, key, value)
    asyncio.run(background_audio.separate_early(a.id))
    assert world.runs == []


def test_background_work_never_takes_an_ocr_loan_or_ages_ahead(monkeypatch):
    async def _run():
        lane, log = PriorityLane("gpu"), []
        clock = SimpleNamespace(now=0.0)
        monkeypatch.setattr(resource_lanes.time, "monotonic", lambda: clock.now)

        async def _work(name, priority):
            async with lane.hold(priority=priority):
                log.append(name)

        async with lane.hold(priority=PRIORITY_ASR) as slot:
            jobs = [asyncio.create_task(_work("early", PRIORITY_BACKGROUND))]
            await asyncio.sleep(0)
            assert await slot.yield_to_others() is False
            clock.now = 100.0
            jobs.append(asyncio.create_task(_work("tts", PRIORITY_TTS)))
            await asyncio.sleep(0)
        await asyncio.gather(*jobs)
        return log

    assert asyncio.run(_run()) == ["tts", "early"]


def test_gender_model_waits_for_the_gpu_slot(monkeypatch, tmp_path):
    from backend.app.modules.speakers import speaker_identity, speaker_review

    lanes = resource_lanes.ResourceLanes()
    monkeypatch.setattr(resource_lanes, "lanes", lanes)
    monkeypatch.setattr(speaker_identity, "gender_model_disabled", lambda: False)
    monkeypatch.setattr(speaker_identity, "GENDER_MODULES", ())
    speaker_identity.gender_python.cache_clear()
    monkeypatch.setattr(speaker_identity, "gender_cache_dir", lambda: tmp_path)
    held = []

    async def _command(*args, **_kw):
        held.append(lanes.gpu_compute.in_use)
        Path(args[4]).write_text("{}", encoding="utf-8")

    monkeypatch.setattr(speaker_review, "command", _command)
    people = [{"id": 1, "spans": [[0, 1000]]}]
    for device in ("auto", "cpu"):
        monkeypatch.setenv("GENDER_DEVICE", device)
        assert asyncio.run(speaker_identity.run_gender_model(tmp_path / "a.wav", people)) == {}
    assert held == [1, 0]
