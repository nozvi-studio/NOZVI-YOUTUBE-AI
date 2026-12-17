"""Rules for sharing one GPU slot between videos, OCR and TTS."""

import asyncio
import base64
from contextlib import asynccontextmanager
from pathlib import Path
import threading
from types import SimpleNamespace

import httpx
import pytest

from backend.app.modules.ocr import ocr_hardsub
from backend.app.modules.tts import tts_omnivoice, tts_qc
from backend.app.shared import resource_lanes
from backend.app.shared.resource_lanes import PRIORITY_ASR, PRIORITY_TTS, PriorityLane
from backend.app.worker.stages import ocr_stage


async def _work(lane, log, name, *, priority=PRIORITY_TTS, order=None):
    async with lane.hold(priority=priority, order=order):
        log.append(name)
        await asyncio.sleep(0)


def test_earlier_video_goes_first_and_later_video_fills_gaps():
    async def _run():
        lane, log = PriorityLane("gpu"), []
        first, second = lane.ticket(), lane.ticket()
        async with lane.hold():
            jobs = [
                asyncio.create_task(_work(lane, log, name, order=order))
                for name, order in (("B1", second), ("A1", first), ("B2", second), ("A2", first))
            ]
            await asyncio.sleep(0)
        await asyncio.gather(*jobs)
        return log

    assert asyncio.run(_run()) == ["A1", "A2", "B1", "B2"]


def test_long_waiting_tts_goes_ahead_of_asr_but_keeps_video_order(monkeypatch):
    async def _run():
        clock = SimpleNamespace(now=0.0)
        monkeypatch.setattr(resource_lanes.time, "monotonic", lambda: clock.now)
        lane, log = PriorityLane("gpu"), []
        async with lane.hold():
            jobs = [asyncio.create_task(_work(lane, log, "B", order=2))]
            await asyncio.sleep(0)
            clock.now = 1.0
            jobs.append(asyncio.create_task(_work(lane, log, "A", order=1)))
            await asyncio.sleep(0)
            clock.now = 32.0
            jobs.append(asyncio.create_task(_work(lane, log, "asr", priority=PRIORITY_ASR)))
            await asyncio.sleep(0)
        await asyncio.gather(*jobs)
        return log

    assert asyncio.run(_run()) == ["A", "B", "asr"]


def test_yield_serves_tts_once_but_not_another_ocr():
    async def _run():
        lane, log = PriorityLane("gpu"), []
        async with lane.hold(priority=PRIORITY_ASR) as slot:
            assert await slot.yield_to_others() is False
            jobs = [asyncio.create_task(_work(lane, log, "ocr2", priority=PRIORITY_ASR))]
            await asyncio.sleep(0)
            assert await slot.yield_to_others() is False
            jobs += [asyncio.create_task(_work(lane, log, n, order=9)) for n in ("tts1", "tts2")]
            await asyncio.sleep(0)
            assert await slot.yield_to_others() is True
            log.append("ocr1")
        await asyncio.gather(*jobs)
        return log, lane.snapshot()

    log, snap = asyncio.run(_run())
    assert log == ["tts1", "ocr1", "ocr2", "tts2"]
    assert snap == {"in_use": 0, "waiting": 0, "capacity": 1}


def test_loan_ends_after_one_turn_even_when_more_tts_waited_long(monkeypatch):
    async def _run():
        clock = SimpleNamespace(now=0.0)
        monkeypatch.setattr(resource_lanes.time, "monotonic", lambda: clock.now)
        lane, log = PriorityLane("gpu"), []
        async with lane.hold(priority=PRIORITY_ASR) as slot:
            jobs = [asyncio.create_task(_work(lane, log, n, order=9)) for n in ("t1", "t2", "t3")]
            await asyncio.sleep(0)
            clock.now = 60.0
            assert await slot.yield_to_others() is True
            log.append("ocr")
        await asyncio.gather(*jobs)
        return log

    assert asyncio.run(_run()) == ["t1", "ocr", "t2", "t3"]


@pytest.mark.parametrize("how", ["cancel_event", "owner_left"])
def test_cancel_while_slot_is_lent_does_not_leak_or_double_release(how):
    async def _run():
        lane, cancel = PriorityLane("gpu"), asyncio.Event()
        release_tts = asyncio.Event()

        async def _tts():
            async with lane.hold(priority=PRIORITY_TTS):
                await release_tts.wait()

        async with lane.hold(priority=PRIORITY_ASR, cancel_event=cancel) as slot:
            tts = asyncio.create_task(_tts())
            await asyncio.sleep(0)
            lent = asyncio.create_task(slot.yield_to_others())
            await asyncio.sleep(0.01)
            if how == "cancel_event":
                cancel.set()
                with pytest.raises(asyncio.CancelledError):
                    await lent
        assert lane.in_use == 1  # only the TTS holder
        release_tts.set()
        await tts
        if how == "owner_left":
            with pytest.raises(asyncio.CancelledError):
                await lent
        return lane.snapshot()

    assert asyncio.run(_run()) == {"in_use": 0, "waiting": 0, "capacity": 1}


@pytest.mark.parametrize("cancelled", [False, True])
def test_ocr_thread_checkpoint_waits_for_tts_or_stops_on_cancel(monkeypatch, cancelled):
    monkeypatch.setattr(ocr_stage, "OCR_GPU_TURN_SEC", 0.0)

    async def _run():
        lane, cancel, log = PriorityLane("gpu"), asyncio.Event(), []
        tts_running, tts_finish = threading.Event(), asyncio.Event()

        async def _tts():
            async with lane.hold(priority=PRIORITY_TTS):
                tts_running.set()
                await tts_finish.wait()
                log.append("tts")

        async with lane.hold(priority=PRIORITY_ASR, cancel_event=cancel) as slot:
            tts = asyncio.create_task(_tts())
            await asyncio.sleep(0)
            checkpoint = ocr_stage._gpu_checkpoint(slot, cancel)
            ocr = asyncio.create_task(asyncio.to_thread(checkpoint))
            await asyncio.to_thread(tts_running.wait, 2)
            if cancelled:
                cancel.set()
                with pytest.raises(ocr_hardsub.HardsubOcrCancelled):
                    await ocr
                tts_finish.set()
            else:
                assert not ocr.done()
                tts_finish.set()
                await ocr
                log.append("ocr")
        await tts
        return log, lane.snapshot()["in_use"]

    log, in_use = asyncio.run(_run())
    assert in_use == 0
    assert log == (["tts"] if cancelled else ["tts", "ocr"])


def test_tts_batch_holds_gpu_only_while_synthesizing(monkeypatch, tmp_path: Path):
    held, seen = [0], {"request": [], "qc": [], "condense": []}

    @asynccontextmanager
    async def _slot():
        held[0] += 1
        try:
            yield
        finally:
            held[0] -= 1

    clip = (b"\x10\x27" + b"\xf0\xd8") * 48000  # 4s tone, far longer than the 1s window

    def _handler(_request):
        seen["request"].append(held[0])
        return httpx.Response(200, json={"clips_b64": [base64.b64encode(clip).decode()]})

    async def _remote(**_kw):
        seen["request"].append(held[0])
        return clip

    real_inspect = tts_qc.inspect_cue_pcm

    def _inspect(*args, **kwargs):
        seen["qc"].append(held[0])
        return real_inspect(*args, **kwargs)

    async def _condense(text, _max_chars):
        seen["condense"].append(held[0])
        return text[:8]

    monkeypatch.setattr(tts_omnivoice, "synthesize_omnivoice_remote_pcm", _remote)
    monkeypatch.setattr(tts_qc, "inspect_cue_pcm", _inspect)

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            return await tts_omnivoice.synthesize_omnivoice_batch_pcm(
                client=client, api_url="http://127.0.0.1:1", api_key="",
                items=[{"text": "một câu khá dài để rút gọn", "max_duration_ms": 1000, "cue_index": 0}],
                voice_id="v", ref_audio_path=None, ref_text="", instruct="", speed=1.0,
                temp_dir=tmp_path, condense_text_fn=_condense, enable_qc=True, gpu_slot=_slot,
            )

    assert asyncio.run(_run())[0]
    assert set(seen["request"]) == {1} and len(seen["request"]) >= 2
    assert seen["qc"] and set(seen["qc"]) == {0}
    assert seen["condense"] == [0]
