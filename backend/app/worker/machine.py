import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import socket
from uuid import uuid4

from sqlalchemy import select, update

from backend.app.core.database import AsyncSessionLocal
from backend.app.models.worker_machine import WorkerMachine
from backend.app.shared.machine_identity import local_machine_id
from backend.app.worker.benchmark import benchmark

log = logging.getLogger(__name__)

# The worker waits for this check before it takes the next job.
SYNC_TIMEOUT_SEC = 5
# Nobody checked this machine yet, or the cloud does not answer.
IDLE_POLL_SEC = 30


class PairingError(ValueError):
    pass


async def accept_code(code, *, enqueue=False):
    identity = local_machine_id(create=True)
    async with AsyncSessionLocal() as db:
        row = (await db.scalars(select(WorkerMachine).where(
            WorkerMachine.pairing_hash == hashlib.sha256(code.strip().encode()).hexdigest(),
            WorkerMachine.pairing_until > datetime.now(timezone.utc),
        ).with_for_update())).one_or_none()
        if row is None:
            raise PairingError("Yêu cầu đã hết hạn. Vui lòng bấm kiểm tra lại.")
        if row.machine_id != identity:
            raise PairingError("Trang này đang chạy trên máy khác. Hãy mở app trên chính máy cần kiểm tra.")
        active = row.status in {"queued", "running", "cancelling"}
        row.name = socket.gethostname()[:255]
        row.pairing_hash = row.pairing_until = None
        if enqueue and not active:
            row.run_id, row.status, row.result = uuid4(), "queued", None
        await db.commit()
        MachineMonitor.recheck = True
        return row.status


async def pair(code):
    try:
        await accept_code(code)
    except PairingError as err:
        raise SystemExit(str(err)) from None
    print("Đã ghép máy với tài khoản.")


class MachineMonitor:
    # Set when this machine was just paired, so that the check starts at once.
    recheck = False

    def __init__(self, workspace, process_id):
        self.workspace = workspace
        self.process_id = process_id
        self.identity = None
        self.task = None
        self.run_id = None
        self.next_poll = 0.0
        self.waiting = False
        self.render_encoder = None

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def execute(self, run_id):
        async def publish(result, status="running", *, auto_apply_encoder=None):
            async with AsyncSessionLocal() as db:
                values = {"result": result, "status": status}
                if auto_apply_encoder:
                    current_row = (
                        await db.scalars(
                            select(WorkerMachine).where(
                                WorkerMachine.machine_id == self.identity,
                                WorkerMachine.run_id == run_id,
                                WorkerMachine.process_id == self.process_id,
                                WorkerMachine.status == "running",
                            )
                        )
                    ).one_or_none()
                    if current_row is None:
                        raise asyncio.CancelledError()
                    if not current_row.render_encoder or current_row.render_encoder == "auto":
                        values["render_encoder"] = auto_apply_encoder
                        self.render_encoder = auto_apply_encoder
                updated = await db.execute(update(WorkerMachine).where(
                    WorkerMachine.machine_id == self.identity, WorkerMachine.run_id == run_id,
                    WorkerMachine.process_id == self.process_id, WorkerMachine.status == "running",
                ).values(**values))
                await db.commit()
                if updated.rowcount != 1:
                    raise asyncio.CancelledError()

        try:
            result = await benchmark(self.workspace, publish)
        except Exception:
            log.exception("Machine benchmark failed")
            await publish({"error": "Không thể hoàn tất bài kiểm tra."}, "failed")
        else:
            successful = not result.get("error") and all(
                test.get("highest") for test in result["tests"].values())
            recommended_encoder = (
                (result.get("recommendedRender") or {}).get("encoder")
                if successful
                else None
            )
            await publish(
                result,
                "completed" if successful else "failed",
                auto_apply_encoder=recommended_encoder,
            )

    async def poll(self, idle):
        now = asyncio.get_running_loop().time()
        if now < self.next_poll and not MachineMonitor.recheck:
            return self.waiting
        MachineMonitor.recheck = False
        self.next_poll = now + (2 if self.identity else 5)
        try:
            if self.identity is None:
                self.identity = local_machine_id()
                if self.identity is None:
                    return False
            self.waiting = await asyncio.wait_for(self.sync(idle), SYNC_TIMEOUT_SEC)
        except Exception as err:
            log.warning("Machine monitor: %s", type(err).__name__)
            await self.close()
            self.waiting = False
            if isinstance(err, TimeoutError):
                self.next_poll = asyncio.get_running_loop().time() + IDLE_POLL_SEC
        return self.waiting

    async def sync(self, idle):
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            row = (await db.scalars(select(WorkerMachine).where(
                WorkerMachine.machine_id == self.identity).with_for_update())).one_or_none()
            if not row:
                self.next_poll = asyncio.get_running_loop().time() + IDLE_POLL_SEC
                await self.close()
                return False
            if (row.process_id not in (None, self.process_id) and row.last_seen
                    and now - row.last_seen < timedelta(seconds=45)):
                await self.close()
                return False
            row.process_id, row.last_seen = self.process_id, now
            self.render_encoder = row.render_encoder
            if self.task and (self.task.done() or row.run_id != self.run_id or row.status != "running"):
                await self.close()
            if row.status == "cancelling":
                row.status = "cancelled"
            elif row.status == "running" and self.task is None:
                row.status = "failed"
                row.result = {**(row.result or {}), "error": "Bài kiểm tra bị gián đoạn."}
            launch = row.status == "queued" and idle
            if launch:
                row.status = "running"
            await db.commit()
            if launch:
                self.run_id = row.run_id
                self.task = asyncio.create_task(self.execute(self.run_id))
            return row.status in ("queued", "running")
