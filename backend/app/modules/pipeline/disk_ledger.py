from collections.abc import Iterator
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from uuid import UUID

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from backend.app.core import config as config_module


class DiskReservationLedger:
    """Cross-process file-backed scratch disk reservation ledger enforcing MIN_FREE_DISK_GB."""

    def __init__(
        self,
        workspace_dir: Path | None = None,
        min_free_disk_gb: int | None = None,
    ) -> None:
        self._explicit_workspace_dir = workspace_dir
        self._explicit_min_free_disk_gb = min_free_disk_gb
        self._lock = threading.Lock()

    @property
    def workspace_dir(self) -> Path:
        if self._explicit_workspace_dir is not None:
            return self._explicit_workspace_dir
        return Path(config_module.settings.MEDIA_WORKSPACE_DIR)

    @property
    def min_free_disk_gb(self) -> int:
        if self._explicit_min_free_disk_gb is not None:
            return self._explicit_min_free_disk_gb
        return config_module.settings.MIN_FREE_DISK_GB

    def _resolve_existing_dir(self) -> Path:
        target = self.workspace_dir
        if target.exists():
            return target
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _reservations_dir(self, ws_dir: Path) -> Path:
        res_dir = ws_dir / ".reservations"
        res_dir.mkdir(parents=True, exist_ok=True)
        return res_dir

    @contextmanager
    def _locked_workspace(self) -> Iterator[tuple[Path, Path]]:
        with self._lock:
            ws_dir = self._resolve_existing_dir()
            res_dir = self._reservations_dir(ws_dir)
            lock_path = res_dir / ".lock"
            with lock_path.open("a+b") as lock_file:
                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"0")
                    lock_file.flush()
                if sys.platform == "win32":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield ws_dir, res_dir
                finally:
                    if sys.platform == "win32":
                        lock_file.seek(0)
                        with suppress(OSError):
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        with suppress(OSError):
                            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _actual_on_disk_bytes(ws_dir: Path, task_id: UUID) -> int:
        total = 0
        for candidate in (
            ws_dir / "uploads" / f"{task_id}.mp4",
            ws_dir / "tasks" / str(task_id) / "source.mp4",
        ):
            with suppress(OSError):
                if candidate.is_file():
                    total += int(candidate.stat().st_size)
        return total

    @staticmethod
    def _has_active_task_files(ws_dir: Path, task_id: UUID) -> bool:
        if (ws_dir / "uploads" / f"{task_id}.mp4").is_file():
            return True
        if (ws_dir / "tasks" / str(task_id)).is_dir():
            return True
        return False

    def _scan_effective_reservations(self, ws_dir: Path, res_dir: Path) -> dict[UUID, int]:
        ttl_sec = max(1, int(config_module.settings.TUS_UPLOAD_TTL_HOURS)) * 3600
        now_ts = time.time()
        effective: dict[UUID, int] = {}

        for entry in res_dir.iterdir():
            if not entry.is_file() or entry.suffix != ".json":
                continue
            try:
                task_id = UUID(entry.stem)
            except ValueError:
                continue

            try:
                payload = json.loads(entry.read_text(encoding="utf-8"))
                declared_bytes = max(0, int(payload.get("bytes", 0)))
                updated_at = float(payload.get("updated_at", now_ts))
            except (OSError, ValueError, TypeError):
                with suppress(OSError):
                    entry.unlink(missing_ok=True)
                continue

            if (now_ts - updated_at) > ttl_sec and not self._has_active_task_files(
                ws_dir, task_id
            ):
                with suppress(OSError):
                    entry.unlink(missing_ok=True)
                continue

            already_written = self._actual_on_disk_bytes(ws_dir, task_id)
            remaining = max(0, declared_bytes - already_written)
            effective[task_id] = remaining

        return effective

    def get_free_disk_bytes(self) -> int:
        usage = shutil.disk_usage(self._resolve_existing_dir())
        return int(usage.free)

    def exceeds_physical_capacity(self, required_bytes: int) -> bool:
        if required_bytes < 0:
            return True
        usage = shutil.disk_usage(self._resolve_existing_dir())
        min_free_bytes = self.min_free_disk_gb * (1024**3)
        return (required_bytes + min_free_bytes) > int(usage.total)

    def get_reserved_bytes(self) -> int:
        with self._locked_workspace() as (ws_dir, res_dir):
            reservations = self._scan_effective_reservations(ws_dir, res_dir)
            return sum(reservations.values())

    def can_reserve(self, required_bytes: int) -> bool:
        if required_bytes < 0:
            return False
        min_free_bytes = self.min_free_disk_gb * (1024**3)
        with self._locked_workspace() as (ws_dir, res_dir):
            free_bytes = int(shutil.disk_usage(ws_dir).free)
            reservations = self._scan_effective_reservations(ws_dir, res_dir)
            reserved_bytes = sum(reservations.values())
            return free_bytes >= (reserved_bytes + required_bytes + min_free_bytes)

    def reserve(self, task_id: UUID, required_bytes: int) -> None:
        if required_bytes < 0:
            raise ValueError("Dung lượng cần đặt chỗ không hợp lệ.")
        min_free_bytes = self.min_free_disk_gb * (1024**3)
        with self._locked_workspace() as (ws_dir, res_dir):
            free_bytes = int(shutil.disk_usage(ws_dir).free)
            reservations = self._scan_effective_reservations(ws_dir, res_dir)
            other_reserved = sum(
                val for tid, val in reservations.items() if tid != task_id
            )
            new_effective = max(
                0, required_bytes - self._actual_on_disk_bytes(ws_dir, task_id)
            )
            if free_bytes < (other_reserved + new_effective + min_free_bytes):
                raise OSError(
                    "Máy chủ hiện không đủ dung lượng đĩa dự phòng để nhận file tải lên. Vui lòng thử lại sau."
                )

            target_path = res_dir / f"{task_id}.json"
            tmp_path = res_dir / f"{task_id}.json.tmp.{os.getpid()}.{threading.get_ident()}"
            payload = json.dumps(
                {"bytes": int(required_bytes), "updated_at": time.time()},
                separators=(",", ":"),
            )
            try:
                tmp_path.write_text(payload, encoding="utf-8")
                os.replace(tmp_path, target_path)
            except Exception:
                with suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
                raise

    def release(self, task_id: UUID) -> None:
        with self._locked_workspace() as (_ws_dir, res_dir):
            with suppress(OSError):
                (res_dir / f"{task_id}.json").unlink(missing_ok=True)


shared_disk_ledger = DiskReservationLedger()
