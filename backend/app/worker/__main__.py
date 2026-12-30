import argparse
import asyncio
import logging
import os
import signal
import subprocess
import sys
import time

# Mark worker process role before importing database.py so the worker uses
# WORKER_DB_POOL_SIZE / WORKER_DB_MAX_OVERFLOW (safe for multi-process pooler limits).
os.environ.setdefault("NOZVI_PROCESS_ROLE", "worker")

from backend.app.worker.local_control import local_listener
from backend.app.worker.machine import pair

from backend.app.core.config import settings
from backend.app.core.database import (
    DatabaseNotUpgradedError,
    engine,
    ensure_schema_revision,
    watch_schema_revision,
)
from backend.app.worker.runner import run_worker_loop

logger = logging.getLogger(__name__)
# A crash exits with 1, so the launcher can tell the two apart.
OLD_DATABASE_EXIT_CODE = 3
NOT_UPGRADED_EXIT_CODE = 4


async def run_single() -> None:
    stop_event = asyncio.Event()
    # The check at startup is skipped when the machine is offline.
    watcher = asyncio.create_task(watch_schema_revision(stop_event.set))
    try:
        async with local_listener():
            await run_worker_loop(stop_event=stop_event)
    finally:
        watcher.cancel()


async def check_database() -> None:
    try:
        await ensure_schema_revision()
    except RuntimeError as err:
        sys.stderr.reconfigure(encoding="utf-8")
        raise SystemExit(str(err)) from err
    finally:
        # The connections belong to this event loop; the worker starts a new one.
        await engine.dispose()


def database_exit_code() -> int:
    """For setup/launch.ps1: 3 = old database, 4 = not upgraded yet, 0 = current or unreachable. Prints nothing."""
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(check_database())
    except SystemExit as err:
        if isinstance(err.__cause__, DatabaseNotUpgradedError):
            return NOT_UPGRADED_EXIT_CODE
        return OLD_DATABASE_EXIT_CODE
    finally:
        logging.disable(logging.NOTSET)
    return 0


def run_supervisor(worker_count: int) -> None:
    """Spawn and supervise N independent worker child processes."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [supervisor] %(levelname)s %(message)s",
    )
    count = max(1, min(8, int(worker_count)))
    logger.info("Starting media-worker supervisor with %d independent process(es)", count)

    stop_requested = False

    def _handle_stop(signum, _frame) -> None:
        nonlocal stop_requested
        if not stop_requested:
            logger.info("Supervisor received signal %s; stopping child workers...", signum)
            stop_requested = True

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    children: dict[int, subprocess.Popen] = {}

    def _spawn_child(index: int) -> subprocess.Popen:
        child_env = os.environ.copy()
        child_env["NOZVI_PROCESS_ROLE"] = "worker"
        child_env["NOZVI_WORKER_INDEX"] = str(index)
        cmd = [sys.executable, "-u", "-m", "backend.app.worker", "--single"]
        proc = subprocess.Popen(cmd, env=child_env)
        logger.info("Spawned worker #%d (pid=%d)", index, proc.pid)
        return proc

    try:
        for idx in range(1, count + 1):
            children[idx] = _spawn_child(idx)
            if idx < count and not stop_requested:
                time.sleep(0.5)

        while not stop_requested:
            time.sleep(1.0)
            for idx, proc in list(children.items()):
                rc = proc.poll()
                if rc is not None and not stop_requested:
                    logger.warning(
                        "Worker #%d (pid=%d) exited with code %s; restarting in 2s...",
                        idx,
                        proc.pid,
                        rc,
                    )
                    time.sleep(2.0)
                    if not stop_requested:
                        children[idx] = _spawn_child(idx)
    finally:
        for idx, proc in children.items():
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        deadline = time.monotonic() + 15.0
        for idx, proc in children.items():
            remaining = max(0.5, deadline - time.monotonic())
            if proc.poll() is None:
                try:
                    proc.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    logger.warning("Force killing worker #%d (pid=%d)", idx, proc.pid)
                    try:
                        proc.kill()
                    except OSError:
                        pass
        logger.info("Supervisor stopped all %d worker process(es)", count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pair", metavar="CODE")
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Number of independent worker processes (overrides WORKER_PROCESSES)",
    )
    parser.add_argument(
        "--single",
        action="store_true",
        help="Run a single worker process directly without supervisor",
    )
    parser.add_argument(
        "--check-database",
        action="store_true",
        help="Only report through the exit code whether this machine uses the old database",
    )
    args = parser.parse_args()
    if args.check_database:
        raise SystemExit(database_exit_code())
    asyncio.run(check_database())
    if args.pair:
        asyncio.run(pair(args.pair))
    elif args.single:
        asyncio.run(run_single())
    else:
        target_workers = (
            args.workers if args.workers is not None else settings.WORKER_PROCESSES
        )
        if target_workers > 1:
            run_supervisor(target_workers)
        else:
            asyncio.run(run_single())
