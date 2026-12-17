from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend.app.modules.drive import drive_download
from backend.app.worker.stages import download_stage


class _FakeRangeResponse:
    def __init__(self, payload: bytes, start: int, end: int, total: int) -> None:
        self.status_code = 206
        self.headers = {
            "content-range": f"bytes {start}-{end}/{total}",
            "content-length": str(len(payload)),
        }
        self._payload = payload

    async def __aenter__(self) -> _FakeRangeResponse:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def aiter_bytes(self, chunk_size: int = 1024):
        step = max(1, min(chunk_size, len(self._payload) // 4 or 1))
        for offset in range(0, len(self._payload), step):
            await asyncio.sleep(0)
            yield self._payload[offset : offset + step]


class _FakeAsyncClient:
    def __init__(self, full_payload: bytes) -> None:
        self._full_payload = full_payload

    async def __aenter__(self) -> _FakeAsyncClient:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    def stream(self, method: str, url: str, headers: dict[str, str] | None = None):
        assert method == "GET"
        range_header = (headers or {}).get("Range", "")
        assert range_header.startswith("bytes=")
        start_s, end_s = range_header.removeprefix("bytes=").split("-", 1)
        start, end = int(start_s), int(end_s)
        chunk = self._full_payload[start : end + 1]
        return _FakeRangeResponse(chunk, start, end, len(self._full_payload))


@pytest.mark.asyncio
async def test_parallel_range_download_never_overlaps_on_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    total_size = 128 * 1024  # 128 KiB test payload across 4 streams
    full_payload = bytes((i % 251 for i in range(total_size)))
    dest = tmp_path / "video.mp4"

    monkeypatch.setattr(drive_download, "_PROGRESS_EMIT_BYTES", 4 * 1024)
    monkeypatch.setattr(
        drive_download.httpx,
        "AsyncClient",
        lambda **_kwargs: _FakeAsyncClient(full_payload),
    )

    active_calls = 0
    max_concurrent = 0
    seen_done: list[int] = []

    async def slow_on_progress(done: int, total: int) -> None:
        nonlocal active_calls, max_concurrent
        active_calls += 1
        max_concurrent = max(max_concurrent, active_calls)
        try:
            await asyncio.sleep(0.02)
            seen_done.append(done)
        finally:
            active_calls -= 1

    out_path = await drive_download._download_drive_file_parallel_ranges(
        access_token="tok",
        base_url="https://www.googleapis.com/drive/v3/files/file123?alt=media",
        dest_path=dest,
        total_size=total_size,
        num_streams=4,
        on_progress=slow_on_progress,
    )

    assert out_path == dest
    assert dest.read_bytes() == full_payload
    assert max_concurrent == 1
    assert seen_done[-1] == total_size


@pytest.mark.asyncio
async def test_acquire_media_source_serializes_concurrent_progress_db_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = SimpleNamespace(
        id="task-1",
        batch_id="batch-1",
        user_id="user-1",
        source_type="gdrive",
        source_drive_file_id="drive-file-1",
        file_name="clip.mp4",
        file_size=100 * 1024 * 1024,
        status="queued",
        progress_pct=0,
    )
    lost_lease_event = asyncio.Event()

    active_db_calls = 0
    max_concurrent_db_calls = 0
    recorded_pcts: list[int] = []

    async def fake_fenced_update(db, t, **kwargs):
        nonlocal active_db_calls, max_concurrent_db_calls
        active_db_calls += 1
        max_concurrent_db_calls = max(max_concurrent_db_calls, active_db_calls)
        try:
            await asyncio.sleep(0.015)
            values = kwargs.get("values") or {}
            if "progress_pct" in values:
                t.progress_pct = values["progress_pct"]
                recorded_pcts.append(values["progress_pct"])
        finally:
            active_db_calls -= 1

    async def fake_parallel_download(
        access_token: str,
        file_id: str,
        dest_path: Path,
        expected_size: int,
        on_progress=None,
        refresh_access_token=None,
    ) -> Path:
        assert on_progress is not None
        # Deliberately fire overlapping progress callbacks concurrently
        await asyncio.gather(
            on_progress(10 * 1024 * 1024, expected_size),
            on_progress(20 * 1024 * 1024, expected_size),
            on_progress(35 * 1024 * 1024, expected_size),
            on_progress(50 * 1024 * 1024, expected_size),
            on_progress(expected_size, expected_size),
        )
        dest_path.write_bytes(b"fake-video")
        return dest_path

    fake_provider = SimpleNamespace(
        get_access_token=AsyncMock(return_value="token-abc")
    )
    fake_db = SimpleNamespace(commit=AsyncMock())

    monkeypatch.setattr(download_stage.config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(download_stage, "_fenced_update_task", fake_fenced_update)
    monkeypatch.setattr(
        download_stage.drive_client,
        "download_drive_file_resumable",
        fake_parallel_download,
    )
    monkeypatch.setattr(
        download_stage.disk_ledger.shared_disk_ledger,
        "can_reserve",
        lambda _size: False,
    )
    monkeypatch.setattr(download_stage.config_module.settings, "APP_ENV", "development")

    with patch.object(
        download_stage.monitoring_service, "record_task_telemetry", return_value=None
    ):
        video_path = await download_stage._acquire_media_source(
            db=fake_db,  # type: ignore[arg-type]
            task=task,  # type: ignore[arg-type]
            worker_id="w-1",
            attempts=1,
            workspace_dir=tmp_path / "ws",
            task_dir=tmp_path / "ws" / "task-1",
            lost_lease_event=lost_lease_event,
            reserved_state={"reserved": False},
            provider=fake_provider,  # type: ignore[arg-type]
        )

    assert video_path.is_file()
    assert max_concurrent_db_calls == 1
    assert recorded_pcts == sorted(recorded_pcts)
    assert recorded_pcts[-1] == 30
