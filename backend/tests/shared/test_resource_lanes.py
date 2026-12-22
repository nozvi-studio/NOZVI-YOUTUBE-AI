import asyncio
import time

import pytest

from backend.app.shared import hardware_policy
from backend.app.shared.resource_lanes import (
    PRIORITY_ASR,
    PRIORITY_NORMAL,
    PRIORITY_TTS,
    LaneCancelledError,
    PriorityLane,
    ResourceLanes,
    is_hardware_video_encoder,
    is_local_omnivoice_url,
)


def test_gpu_compute_lane_prioritizes_asr_over_tts_between_batches():
    async def _run() -> list[str]:
        lane = PriorityLane("gpu_compute", capacity=1)
        events: list[str] = []
        tts_batch1_started = asyncio.Event()
        asr_queued = asyncio.Event()

        async def _tts_worker() -> None:
            async with lane.hold(priority=PRIORITY_TTS, label="tts-b1"):
                events.append("tts_b1_start")
                tts_batch1_started.set()
                await asr_queued.wait()
                await asyncio.sleep(0.01)
                events.append("tts_b1_end")
            async with lane.hold(priority=PRIORITY_TTS, label="tts-b2"):
                events.append("tts_b2_start")
                await asyncio.sleep(0.01)
                events.append("tts_b2_end")

        async def _asr_worker() -> None:
            await tts_batch1_started.wait()
            waiter = asyncio.create_task(lane.acquire_slot(priority=PRIORITY_ASR, label="asr"))
            await asyncio.sleep(0)
            assert lane.has_waiting_higher_priority(PRIORITY_TTS) is True
            asr_queued.set()
            await waiter
            try:
                events.append("asr_start")
                await asyncio.sleep(0.01)
                events.append("asr_end")
            finally:
                lane.release_slot()

        await asyncio.gather(_tts_worker(), _asr_worker())
        return events

    events = asyncio.run(_run())
    assert events == [
        "tts_b1_start",
        "tts_b1_end",
        "asr_start",
        "asr_end",
        "tts_b2_start",
        "tts_b2_end",
    ]


def test_independent_lanes_run_concurrently():
    async def _run() -> int:
        lanes = ResourceLanes(
            gpu_compute_slots=1,
            cpu_heavy_slots=1,
            nvenc_slots=2,
            network_slots=4,
        )
        running = 0
        peak = 0
        barrier = asyncio.Event()

        async def _hold_lane(lane, label: str) -> None:
            nonlocal running, peak
            async with lane.hold(label=label):
                running += 1
                peak = max(peak, running)
                if running == 4:
                    barrier.set()
                await asyncio.wait_for(barrier.wait(), timeout=1.0)
                running -= 1

        await asyncio.gather(
            _hold_lane(lanes.gpu_compute, "tts"),
            _hold_lane(lanes.cpu_heavy, "mdx"),
            _hold_lane(lanes.nvenc, "nvenc-1"),
            _hold_lane(lanes.nvenc, "nvenc-2"),
        )
        return peak

    assert asyncio.run(_run()) == 4


def test_lane_waiter_respects_cancel_event_and_does_not_leak_slot():
    async def _run() -> dict[str, int]:
        lane = PriorityLane("gpu_compute", capacity=1)
        cancel_ev = asyncio.Event()

        async with lane.hold(label="holder"):
            waiter = asyncio.create_task(
                lane.acquire_slot(priority=PRIORITY_TTS, label="cancelled", cancel_event=cancel_ev)
            )
            await asyncio.sleep(0)
            assert lane.waiting == 1
            cancel_ev.set()
            with pytest.raises(LaneCancelledError):
                await waiter

        return lane.snapshot()

    snap = asyncio.run(_run())
    assert snap == {"in_use": 0, "waiting": 0, "capacity": 1}


def test_hardware_policy_and_lane_helpers():
    max_limits = hardware_policy.resolve_hardware_limits("max", cpu_cores=16, worker_processes=1)
    assert max_limits.gpu_compute_slots == 1
    assert max_limits.cpu_heavy_slots == 1
    assert max_limits.nvenc_render_slots == 2
    assert max_limits.network_slots == 4
    assert max_limits.mdx_cpu_threads == 12
    assert max_limits.ffmpeg_threads == 5

    bal_limits = hardware_policy.resolve_hardware_limits("balanced", cpu_cores=16, worker_processes=1)
    assert bal_limits.nvenc_render_slots == 1
    assert bal_limits.mdx_cpu_threads == 8

    assert is_local_omnivoice_url("") is True
    assert is_local_omnivoice_url("http://127.0.0.1:8880") is True
    assert is_local_omnivoice_url("http://localhost:8880") is True
    assert is_local_omnivoice_url("https://gpu.runpod.net") is False

    assert is_hardware_video_encoder("h264_nvenc") is True
    assert is_hardware_video_encoder("h264_qsv") is True
    assert is_hardware_video_encoder("libx264") is False


def test_heartbeat_loop_does_not_fire_lost_lease_when_task_already_completed(monkeypatch):
    from uuid import uuid4
    from backend.app.worker import job_queue as worker_queue

    class _FakeResult:
        def scalar_one_or_none(self):
            return "completed"

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, _stmt):
            return _FakeResult()

    async def _fake_renew(_db, _task_id, _worker_id, _attempts):
        return False

    monkeypatch.setattr(worker_queue.local_db, "LocalAsyncSessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(worker_queue, "renew_task_lease", _fake_renew)

    async def _run() -> bool:
        lost_ev = asyncio.Event()
        await worker_queue._heartbeat_loop(
            task_id=uuid4(),
            worker_id=uuid4(),
            attempts=1,
            interval_sec=0,
            lost_lease_event=lost_ev,
        )
        return lost_ev.is_set()

    assert asyncio.run(_run()) is False


# --- GPU rest between turns (hardware modes share the GPU with other apps) ------------------


async def _two_turns(lane: PriorityLane, hold_sec: float) -> None:
    """A holds the lane for `hold_sec`; B queues right after and takes the next turn."""

    async def first() -> None:
        async with lane.hold(label="a"):
            await asyncio.sleep(hold_sec)

    async def second() -> None:
        await asyncio.sleep(0.01)
        async with lane.hold(label="b"):
            pass

    await asyncio.gather(first(), second())


def test_gpu_lane_rests_after_a_turn():
    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(1.0)
        start = time.monotonic()
        await _two_turns(lane, 0.2)
        return time.monotonic() - start

    elapsed = asyncio.run(_run())
    # 0.2 s turn + 0.2 s rest before the second holder gets in (Windows timers are coarse).
    assert 0.33 <= elapsed < 0.8


def test_gpu_lane_without_rest_hands_over_at_once():
    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(0.0)
        start = time.monotonic()
        await _two_turns(lane, 0.2)
        return time.monotonic() - start

    assert asyncio.run(_run()) < 0.3


def test_cancel_during_rest_leaves_at_once_and_frees_the_lane():
    async def _run() -> tuple[float, float]:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(10.0)  # 0.1 s turn -> 1 s rest unless cancelled
        cancel = asyncio.Event()
        left: list[float] = []

        async def first() -> None:
            async with lane.hold(label="a", cancel_event=cancel):
                await asyncio.sleep(0.1)
            left.append(time.monotonic())

        async def canceller() -> None:
            await asyncio.sleep(0.15)
            cancel.set()

        start = time.monotonic()
        await asyncio.gather(first(), canceller())
        async with lane.hold(label="b"):
            got_in = time.monotonic()
        return left[0] - start, got_in - start

    left_at, got_in_at = asyncio.run(_run())
    assert left_at < 0.3
    assert got_in_at < 0.35


def test_rest_is_capped():
    from backend.app.shared import resource_lanes

    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(100.0)
        start = time.monotonic()
        async with lane.hold(label="a"):
            await asyncio.sleep(0.05)
        return time.monotonic() - start

    original = resource_lanes.GPU_REST_MAX_SEC
    resource_lanes.GPU_REST_MAX_SEC = 0.2
    try:
        assert asyncio.run(_run()) < 0.45
    finally:
        resource_lanes.GPU_REST_MAX_SEC = original


def test_yield_to_others_rests_before_lending():
    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(1.0)
        lent_at: list[float] = []

        async def owner() -> None:
            async with lane.hold(priority=PRIORITY_NORMAL, label="ocr") as slot:
                await asyncio.sleep(0.2)
                t0 = time.monotonic()
                assert await slot.yield_to_others()
                lent_at.append(t0)

        async def borrower() -> float:
            await asyncio.sleep(0.05)
            async with lane.hold(priority=PRIORITY_TTS, label="tts"):
                return time.monotonic()

        o = asyncio.create_task(owner())
        got_in = await borrower()
        await o
        return got_in - lent_at[0]

    # The borrower gets in only after the owner's 0.2 s rest.
    assert 0.15 <= asyncio.run(_run()) < 0.6


def test_long_turn_rests_at_each_checkpoint_even_without_waiters():
    # OCR holds the GPU for minutes and calls yield_to_others every 60 s. The rest must happen
    # there too, or a 15-minute pass would rest only once at the end (about 3% instead of 50%).
    async def _run() -> tuple[float, float]:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(1.0)
        async with lane.hold(label="ocr") as slot:
            await asyncio.sleep(0.2)
            t0 = time.monotonic()
            assert not await slot.yield_to_others()
            rested = time.monotonic() - t0
            await asyncio.sleep(0.1)
            t1 = time.monotonic()
        # The end-of-turn rest counts only the work since the last rest (0.1 s, not 0.3 s).
        return rested, time.monotonic() - t1

    rested, final_rest = asyncio.run(_run())
    assert 0.15 <= rested < 0.5
    assert final_rest < 0.25


def test_checkpoint_without_rest_ratio_returns_at_once():
    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        async with lane.hold(label="ocr") as slot:
            await asyncio.sleep(0.1)
            t0 = time.monotonic()
            assert not await slot.yield_to_others()
            return time.monotonic() - t0

    assert asyncio.run(_run()) < 0.05


def test_cancelling_the_task_during_rest_frees_the_lane():
    async def _run() -> float:
        lane = PriorityLane("gpu_compute", capacity=1)
        lane.set_rest_ratio(10.0)

        async def holder() -> None:
            async with lane.hold(label="a"):
                await asyncio.sleep(0.1)

        task = asyncio.create_task(holder())
        await asyncio.sleep(0.2)  # now resting (1 s)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        t0 = time.monotonic()
        async with lane.hold(label="b"):
            return time.monotonic() - t0

    assert asyncio.run(_run()) < 0.05


def test_configure_from_limits_sets_gpu_rest_only_on_gpu_lane():
    lanes = ResourceLanes()
    lanes.configure_from_limits(hardware_policy.resolve_hardware_limits("light", cpu_cores=8, ram_gib=16.0))
    assert lanes.gpu_compute.rest_ratio == 1.0
    assert lanes.cpu_heavy.rest_ratio == 0.0
