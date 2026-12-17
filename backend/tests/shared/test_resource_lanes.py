import asyncio

import pytest

from backend.app.shared import hardware_policy
from backend.app.shared.resource_lanes import (
    PRIORITY_ASR,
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
