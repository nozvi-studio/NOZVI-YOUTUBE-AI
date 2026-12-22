"""Resource-lane concurrency scheduler for CPU, GPU CUDA, NVENC, and Network work.

Separates pipeline phases onto independent hardware lanes so multi-video batches
run as a balanced assembly line without CUDA/CPU contention:
- gpu_compute (priority queue: ASR > local OmniVoice TTS): 1 slot
- cpu_heavy (Diarization, UVR-MDX CPU, CPU ASR/libx264 fallback): 1 slot
- nvenc (hardware H.264 encode/decode silicon): 1-2 slots
- network (Drive downloads, Claude translation, cloud/remote TTS): 2-4 slots
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
import concurrent.futures
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
import time
from typing import Any, AsyncIterator
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

PRIORITY_ASR = 0
PRIORITY_TTS = 1
PRIORITY_NORMAL = 10
# Optional work ahead of time: runs only when nobody else waits, never ages, gets no loans.
PRIORITY_BACKGROUND = 20

# A waiter that has queued this long goes ahead of higher priorities.
AGING_SEC = 30.0

# Longest idle gap a lane keeps after one turn when it rests (hardware modes, GPU lane).
GPU_REST_MAX_SEC = 30.0

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "0.0.0.0", "::1"})


class LaneCancelledError(asyncio.CancelledError):
    """Raised when a coroutine's cooperative cancel_event fires while waiting for a lane."""


@dataclass
class _Waiter:
    priority: int
    order: int
    seq: int
    since: float
    future: asyncio.Future[None]


def wait_from_thread(
    coro: Coroutine[Any, Any, Any],
    loop: asyncio.AbstractEventLoop,
    *,
    stopped: Callable[[], bool],
) -> None:
    """Run a lane wait on the event loop from a worker thread; stop waiting once `stopped()`."""
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    while True:
        try:
            future.result(timeout=1.0)
            return
        except concurrent.futures.CancelledError:
            raise LaneCancelledError("Lane wait cancelled") from None
        except concurrent.futures.TimeoutError:
            if stopped():
                future.cancel()
                raise LaneCancelledError("Lane wait stopped") from None


class LaneSlot:
    """A held lane slot that its owner can lend to other kinds of work (see `hold`)."""

    def __init__(
        self,
        lane: PriorityLane,
        *,
        priority: int,
        order: int,
        cancel_event: asyncio.Event | None,
    ) -> None:
        self._lane = lane
        self._priority = priority
        self._order = order
        self._cancel_event = cancel_event
        self._held = True
        self._closed = False
        self._held_since = time.monotonic()

    async def _rest(self) -> None:
        """Keep the slot idle for a share of the time it was just used (lane `rest_ratio`).

        Other apps on the machine get the device meanwhile. A set cancel_event ends it early.
        """
        ratio = self._lane.rest_ratio
        if ratio <= 0 or not self._held:
            return
        seconds = min((time.monotonic() - self._held_since) * ratio, GPU_REST_MAX_SEC)
        if seconds <= 0.005:
            return
        if self._cancel_event is None:
            await asyncio.sleep(seconds)
            self._held_since = time.monotonic()
            return
        if self._cancel_event.is_set():
            return
        try:
            await asyncio.wait_for(self._cancel_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        # The next rest counts only the work done after this one.
        self._held_since = time.monotonic()

    async def yield_to_others(self) -> bool:
        """Lend the slot once to a waiter of another priority, then take it back.

        Waiters of the same priority are not served: alternating two equal jobs finishes
        neither of them sooner. Returns True when the slot was lent.

        This is also the rest checkpoint of long turns (OCR calls it every 60 s): when the
        lane rests, the slot rests here even if nobody waits.
        """
        if self._closed or not self._held:
            return False
        await self._rest()
        if not self._lane._has_other_waiter(self._priority):
            return False
        if self._closed or not self._held or not self._lane._hand_over(self._priority):
            return False
        self._held = False
        # Queue as the longest waiter: other aged waiters must not extend the loan.
        await self._lane.acquire_slot(
            priority=self._priority,
            order=self._order,
            cancel_event=self._cancel_event,
            since=float("-inf"),
        )
        if self._closed:
            # The owner left `hold()` while its worker thread was still waiting here.
            self._lane.release_slot()
            raise LaneCancelledError(f"Lane '{self._lane.name}' hold already ended")
        self._held = True
        self._held_since = time.monotonic()
        return True

    def _close(self) -> None:
        self._closed = True
        if self._held:
            self._held = False
            self._lane.release_slot()


class PriorityLane:
    """Async priority semaphore with dynamic capacity, job order, aging and cancel.

    Waiters are served by priority, then by `order` (a job's `ticket()`, so an earlier job
    keeps going first), then by arrival. When the first waiter of a priority has waited
    `AGING_SEC`, it goes ahead of the higher priorities.
    """

    def __init__(self, name: str, capacity: int = 1) -> None:
        self.name = name
        self._capacity = max(1, int(capacity))
        self._rest_ratio = 0.0
        self._in_use = 0
        self._seq = 0
        self._waiters: list[_Waiter] = []

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def rest_ratio(self) -> float:
        return self._rest_ratio

    def set_rest_ratio(self, ratio: float) -> None:
        """After a turn of t seconds the slot stays idle t * ratio seconds (0 = no rest)."""
        self._rest_ratio = max(0.0, float(ratio))

    @property
    def in_use(self) -> int:
        return self._in_use

    @property
    def waiting(self) -> int:
        self._prune_waiters()
        return len(self._waiters)

    def ticket(self) -> int:
        """Return an `order` value that places a multi-step job by its start time."""
        self._seq += 1
        return self._seq

    def _prune_waiters(self) -> None:
        self._waiters = [w for w in self._waiters if not w.future.done()]

    def has_waiting_higher_priority(self, priority: int) -> bool:
        """Return True if a non-cancelled waiter with strictly higher priority is queued."""
        self._prune_waiters()
        return any(w.priority < priority for w in self._waiters)

    def set_capacity(self, capacity: int) -> None:
        new_cap = max(1, int(capacity))
        if new_cap == self._capacity:
            return
        self._capacity = new_cap
        self._wake_next()

    def promote(self, order: int, priority: int) -> None:
        """Raise the priority of the queued waiters that belong to job `order`."""
        for w in self._waiters:
            if w.order == order:
                w.priority = min(w.priority, priority)

    def _pop_next(self, *, lender_priority: int | None = None) -> _Waiter | None:
        self._prune_waiters()
        heads: dict[int, _Waiter] = {}
        for w in self._waiters:
            if lender_priority is not None and (
                w.priority == lender_priority or w.priority >= PRIORITY_BACKGROUND
            ):
                continue
            head = heads.get(w.priority)
            if head is None or (w.order, w.seq) < (head.order, head.seq):
                heads[w.priority] = w
        if not heads:
            return None
        now = time.monotonic()
        aged = [
            w
            for w in heads.values()
            if w.priority < PRIORITY_BACKGROUND and now - w.since >= AGING_SEC
        ]
        chosen = min(aged, key=lambda w: w.since) if aged else heads[min(heads)]
        self._waiters.remove(chosen)
        return chosen

    def _has_other_waiter(self, own_priority: int) -> bool:
        """True when `_hand_over(own_priority)` would find a waiter to lend to."""
        self._prune_waiters()
        return any(
            w.priority != own_priority and w.priority < PRIORITY_BACKGROUND for w in self._waiters
        )

    def _hand_over(self, own_priority: int) -> bool:
        """Pass the caller's slot straight to a waiter of another priority, if there is one."""
        chosen = self._pop_next(lender_priority=own_priority)
        if chosen is None:
            return False
        chosen.future.set_result(None)
        return True

    def _wake_next(self) -> None:
        while self._in_use < self._capacity:
            chosen = self._pop_next()
            if chosen is None:
                return
            self._in_use += 1
            chosen.future.set_result(None)

    async def acquire_slot(
        self,
        *,
        priority: int = PRIORITY_NORMAL,
        order: int | None = None,
        label: str = "",
        cancel_event: asyncio.Event | None = None,
        since: float | None = None,
    ) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise LaneCancelledError(f"Cancelled before acquiring lane '{self.name}'")

        self._prune_waiters()
        if self._in_use < self._capacity and not self._waiters:
            self._in_use += 1
            return

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[None] = loop.create_future()
        seq = self.ticket()
        self._waiters.append(
            _Waiter(
                priority=int(priority),
                order=seq if order is None else int(order),
                seq=seq,
                since=time.monotonic() if since is None else since,
                future=fut,
            )
        )
        self._wake_next()
        if label:
            logger.debug(
                "Lane '%s' busy (%d/%d); waiting (priority=%d, label=%s)",
                self.name,
                self._in_use,
                self._capacity,
                priority,
                label,
            )

        if cancel_event is None:
            try:
                await fut
            except BaseException:
                if fut.done() and not fut.cancelled() and fut.exception() is None:
                    self.release_slot()
                else:
                    fut.cancel()
                raise
            return

        cancel_waiter = asyncio.create_task(cancel_event.wait())
        try:
            done, _ = await asyncio.wait(
                {fut, cancel_waiter},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if fut in done and not fut.cancelled():
                fut.result()
                return
            if fut.done() and not fut.cancelled() and fut.exception() is None:
                self.release_slot()
            else:
                fut.cancel()
            raise LaneCancelledError(f"Cancelled while waiting for lane '{self.name}'")
        except BaseException:
            if fut.done() and not fut.cancelled() and fut.exception() is None:
                self.release_slot()
            else:
                fut.cancel()
            raise
        finally:
            if not cancel_waiter.done():
                cancel_waiter.cancel()

    def release_slot(self) -> None:
        if self._in_use > 0:
            self._in_use -= 1
        self._wake_next()

    @asynccontextmanager
    async def hold(
        self,
        *,
        priority: int = PRIORITY_NORMAL,
        order: int | None = None,
        label: str = "",
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[LaneSlot]:
        slot_order = self.ticket() if order is None else int(order)
        await self.acquire_slot(
            priority=priority,
            order=slot_order,
            label=label,
            cancel_event=cancel_event,
        )
        slot = LaneSlot(self, priority=priority, order=slot_order, cancel_event=cancel_event)
        try:
            yield slot
            # Rest only after a normal turn: an error or a cancel leaves at once.
            await slot._rest()
        finally:
            slot._close()

    def snapshot(self) -> dict[str, int]:
        return {
            "in_use": self._in_use,
            "waiting": self.waiting,
            "capacity": self._capacity,
        }


class ResourceLanes:
    """Container for the 4 independent hardware execution lanes."""

    def __init__(
        self,
        *,
        gpu_compute_slots: int = 1,
        cpu_heavy_slots: int = 1,
        nvenc_slots: int = 2,
        network_slots: int = 4,
    ) -> None:
        self.gpu_compute = PriorityLane("gpu_compute", capacity=gpu_compute_slots)
        self.cpu_heavy = PriorityLane("cpu_heavy", capacity=cpu_heavy_slots)
        self.nvenc = PriorityLane("nvenc", capacity=nvenc_slots)
        self.network = PriorityLane("network", capacity=network_slots)

    def configure_from_limits(self, limits: Any) -> None:
        self.gpu_compute.set_capacity(getattr(limits, "gpu_compute_slots", 1))
        self.cpu_heavy.set_capacity(getattr(limits, "cpu_heavy_slots", 1))
        self.nvenc.set_capacity(getattr(limits, "nvenc_render_slots", 2))
        self.network.set_capacity(getattr(limits, "network_slots", 4))
        self.gpu_compute.set_rest_ratio(getattr(limits, "gpu_rest_ratio", 0.0))

    def snapshot(self) -> dict[str, dict[str, int]]:
        return {
            "gpu_compute": self.gpu_compute.snapshot(),
            "cpu_heavy": self.cpu_heavy.snapshot(),
            "nvenc": self.nvenc.snapshot(),
            "network": self.network.snapshot(),
        }


def is_local_omnivoice_url(api_url: str | None) -> bool:
    """Return True when OmniVoice runs on this machine's local GPU."""
    cleaned = (api_url or "").strip()
    if not cleaned:
        return True
    try:
        host = (urlparse(cleaned).hostname or "").strip().lower()
    except Exception:
        return True
    return not host or host in _LOCAL_HOSTS


def is_hardware_video_encoder(encoder: str | None) -> bool:
    """Return True when encoder uses dedicated hardware silicon (NVENC/QSV/AMF/VT)."""
    cleaned = (encoder or "").strip().lower()
    return cleaned in {
        "h264_nvenc",
        "hevc_nvenc",
        "h264_qsv",
        "h264_amf",
        "h264_videotoolbox",
    }


def is_local_cuda_asr_enabled(settings_obj: Any) -> bool:
    """Return True when Step 1 ASR uses local Faster-Whisper on CUDA (directly or via OCR fallback)."""
    provider = str(getattr(settings_obj, "ASR_PROVIDER", "hardsub_ocr") or "").strip().lower()
    if provider == "groq":
        return False
    device = str(getattr(settings_obj, "FASTER_WHISPER_DEVICE", "auto") or "auto").strip().lower()
    if device == "cpu":
        return False
    if device.startswith("cuda"):
        return True
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


lanes = ResourceLanes()


def reset_lanes(
    *,
    gpu_compute_slots: int = 1,
    cpu_heavy_slots: int = 1,
    nvenc_slots: int = 2,
    network_slots: int = 4,
) -> ResourceLanes:
    """Reset the shared lanes instance (intended for unit tests)."""
    global lanes
    lanes = ResourceLanes(
        gpu_compute_slots=gpu_compute_slots,
        cpu_heavy_slots=cpu_heavy_slots,
        nvenc_slots=nvenc_slots,
        network_slots=network_slots,
    )
    return lanes
