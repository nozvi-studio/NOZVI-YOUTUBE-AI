import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from backend.app.modules.pipeline.tasks_router import retry_failed_batch, retry_task
from backend.app.core import config as config_module
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.shared import media_processor
from backend.app.modules.asr.asr_provider import (
    GroqWhisperProvider,
    normalize_whisper_language_code,
)
from backend.app.modules.drive.drive_client import download_drive_file_resumable
from backend.app.worker import (
    TaskLeaseLostError,
    _fenced_update_task,
    claim_next_task,
    process_task,
    reclaim_expired_leases,
)
from backend.tests.support.fakes import (
    use_legacy_postgres_state_mode,
    FakeAsyncSession,
    FakeResult,
    _compile_stmt,
    _extract_param,
)


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


class FencedFakeAsyncSession(FakeAsyncSession):
    """Test-only extension enforcing SQL `status != 'cancelled'` on UPDATE queries."""

    async def execute(
        self, stmt: Any, params: dict[str, Any] | None = None
    ) -> FakeResult:
        sql_text, bound = _compile_stmt(stmt, params)
        sql_lower = sql_text.lower()
        if (
            "public.dub_tasks" in sql_lower
            and sql_lower.lstrip().startswith("update")
            and " where " in sql_lower
        ):
            where_part = sql_lower.split(" where ", 1)[1]
            if "status !=" in where_part or "status <>" in where_part:
                task_id = _extract_param(bound, "id", "task_id")
                for task in self.tasks:
                    if str(task.id) == str(task_id) and task.status == "cancelled":
                        self.executed_sql.append(sql_text)
                        return FakeResult(rows=[], rowcount=0)
        return await super().execute(stmt, params)


def test_groq_whisper_provider_sends_valid_async_multipart_without_runtime_error(
    tmp_path: Path,
    monkeypatch,
):
    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"ID3-fake-mp3-audio-payload")

    captured: dict[str, Any] = {}

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["content_type"] = request.headers.get("content-type", "")
        captured["body"] = body
        return httpx.Response(
            status_code=200,
            json={
                "language": "vietnamese",
                "segments": [{"start": 0.0, "end": 2.0, "text": "Xin chao."}],
            },
        )

    transport = httpx.MockTransport(_mock_handler)
    real_async_client = httpx.AsyncClient

    def _patched_async_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_async_client)

    provider = GroqWhisperProvider(api_key="gsk_test_key_only", max_concurrent_calls=2)
    result = asyncio.run(provider.transcribe_chunk(audio_file, language="Vietnamese"))

    assert result["language"] == "vietnamese"
    assert len(result["segments"]) == 1
    assert "multipart/form-data" in captured["content_type"]
    body_text = captured["body"].decode("utf-8", errors="ignore")
    assert 'name="model"' in body_text
    assert "whisper-large-v3-turbo" in body_text
    assert 'name="response_format"' in body_text
    assert "verbose_json" in body_text
    assert 'name="timestamp_granularities[]"' in body_text
    assert "segment" in body_text
    assert 'name="temperature"' in body_text
    assert 'name="language"' in body_text
    assert "\r\n\r\nvi\r\n" in body_text
    assert 'filename="chunk_000.mp3"' in body_text


def test_normalize_whisper_language_code_maps_full_names_to_iso_639_1():
    assert normalize_whisper_language_code("Vietnamese") == "vi"
    assert normalize_whisper_language_code("english") == "en"
    assert normalize_whisper_language_code("Chinese") == "zh"
    assert normalize_whisper_language_code("vi") == "vi"
    assert normalize_whisper_language_code("en-US") == "en"
    assert normalize_whisper_language_code("unknown_lang") is None
    assert normalize_whisper_language_code(None) is None


def test_process_task_cancels_mid_drive_download_immediately_without_stale_sse(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    worker_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=uuid4(),
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=batch.user_id,
        file_name="Large_8GB_Video.mp4",
        file_size=8 * 1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1LargeDriveVideoId001",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="downloading",
        progress_pct=5,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FencedFakeAsyncSession(batches=[batch], tasks=[task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-worker-token"

    download_started = asyncio.Event()
    download_was_cancelled = False

    async def _slow_download(
        _token,
        _file_id,
        dest_path: Path,
        expected_size: int,
        on_progress=None,
        refresh_access_token=None,
    ):
        nonlocal download_was_cancelled
        _ = refresh_access_token
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"partial-chunk")
        if on_progress:
            await on_progress(expected_size // 6, expected_size)
        download_started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            download_was_cancelled = True
            raise
        return dest_path

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr(
        "backend.app.modules.drive.drive_client.download_drive_file_resumable",
        _slow_download,
    )

    async def _scenario():
        cancel_ev = asyncio.Event()
        runner = asyncio.create_task(
            process_task(task_id=task.id, worker_id=worker_id, cancel_event=cancel_ev)
        )
        await asyncio.wait_for(download_started.wait(), timeout=3.0)
        progress_at_cancel = task.progress_pct
        notifications_before_cancel = len(fake_db.notifications)

        # Simulate API cancel_task mutating DB + sending instant cancel event
        task.status = "cancelled"
        task.locked_by = None
        task.locked_at = None
        cancel_ev.set()

        await asyncio.wait_for(runner, timeout=3.0)

        post_cancel_notifs = [
            json.loads(payload)
            for _ch, payload in fake_db.notifications[notifications_before_cancel:]
        ]
        assert download_was_cancelled is True
        assert task.status == "cancelled"
        assert task.progress_pct == progress_at_cancel
        assert not (tmp_path / "tasks" / str(task.id)).exists()
        assert not any(
            item.get("status") == "downloading" for item in post_cancel_notifs
        )

    asyncio.run(_scenario())


def test_fenced_update_blocks_zombie_worker_from_mutating_db_or_emitting_sse():
    now = datetime.now(timezone.utc)
    worker_live = uuid4()
    worker_zombie = uuid4()

    task_stolen = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Stolen_Task.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1StolenDriveFile00001",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="downloading",
        progress_pct=12,
        locked_by=worker_live,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=2,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    task_cancelled = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Cancelled_Task.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1CancelledDriveFile01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="cancelled",
        progress_pct=18,
        locked_by=worker_zombie,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FencedFakeAsyncSession(tasks=[task_stolen, task_cancelled])

    async def _scenario():
        ev_1 = asyncio.Event()
        with pytest.raises(TaskLeaseLostError):
            await _fenced_update_task(
                fake_db,
                task_stolen,
                worker_id=worker_zombie,
                attempts=1,
                lost_lease_event=ev_1,
                values={"progress_pct": 25},
                emit_sse=True,
            )
        assert ev_1.is_set()
        assert task_stolen.progress_pct == 12
        assert fake_db.notifications == []

        ev_2 = asyncio.Event()
        with pytest.raises(TaskLeaseLostError):
            await _fenced_update_task(
                fake_db,
                task_cancelled,
                worker_id=worker_zombie,
                attempts=1,
                lost_lease_event=ev_2,
                values={"progress_pct": 29},
                emit_sse=True,
            )
        assert ev_2.is_set()
        assert task_cancelled.progress_pct == 18
        assert fake_db.notifications == []

    asyncio.run(_scenario())


def test_download_drive_file_refreshes_token_once_on_401_and_resumes_range(
    tmp_path: Path,
    monkeypatch,
):
    part1 = b"AAAA-first-half-bytes-"
    part2 = b"BBBB-second-half-bytes"
    full_payload = part1 + part2

    class _InterruptingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield part1
            raise httpx.ReadError("simulated mid-download drop")

    request_log: list[tuple[str | None, str | None]] = []
    call_count = 0

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        auth = request.headers.get("authorization")
        rng = request.headers.get("range")
        request_log.append((auth, rng))

        if call_count == 1:
            return httpx.Response(
                status_code=200,
                headers={"Content-Length": str(len(full_payload))},
                stream=_InterruptingStream(),
            )
        if call_count == 2:
            assert rng == f"bytes={len(part1)}-"
            assert auth == "Bearer ya29.expired-token"
            return httpx.Response(status_code=401, json={"error": "unauthorized"})
        if call_count == 3:
            assert rng == f"bytes={len(part1)}-"
            assert auth == "Bearer ya29.fresh-token"
            return httpx.Response(
                status_code=206,
                headers={
                    "Content-Range": f"bytes {len(part1)}-{len(full_payload) - 1}/{len(full_payload)}",
                    "Content-Length": str(len(part2)),
                },
                content=part2,
            )
        raise AssertionError(f"Unexpected call count: {call_count}")

    transport = httpx.MockTransport(_mock_handler)
    real_async_client = httpx.AsyncClient

    def _patched_async_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_async_client)

    async def _noop_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _noop_sleep)

    refresh_calls = 0

    async def _refresh_token() -> str:
        nonlocal refresh_calls
        refresh_calls += 1
        return "ya29.fresh-token"

    dest_file = tmp_path / "source.mp4"
    result_path = asyncio.run(
        download_drive_file_resumable(
            access_token="ya29.expired-token",
            file_id="1ResumableDriveFile01",
            dest_path=dest_file,
            expected_size=0,
            refresh_access_token=_refresh_token,
        )
    )

    assert result_path == dest_file
    assert dest_file.read_bytes() == full_payload
    assert refresh_calls == 1
    assert len(request_log) == 3


def test_extract_audio_segments_terminates_subprocess_on_cancel(
    tmp_path: Path,
    monkeypatch,
):
    src = tmp_path / "source.mp4"
    src.write_bytes(b"fake-video-placeholder")
    out_dir = tmp_path / "segments"

    spawned_procs: list[asyncio.subprocess.Process] = []
    terminate_called = False
    real_create_subprocess_exec = asyncio.create_subprocess_exec
    real_terminate = media_processor._terminate_subprocess

    async def _fake_exec(*_args, **kwargs):
        proc = await real_create_subprocess_exec(
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
            **kwargs,
        )
        spawned_procs.append(proc)
        return proc

    async def _spy_terminate(proc: asyncio.subprocess.Process, timeout: float = 3.0):
        nonlocal terminate_called
        terminate_called = True
        await real_terminate(proc, timeout=timeout)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    monkeypatch.setattr(media_processor, "_terminate_subprocess", _spy_terminate)

    async def _scenario():
        task = asyncio.create_task(
            media_processor.extract_audio_segments(src, out_dir, segment_time_sec=900)
        )
        for _ in range(50):
            if spawned_procs:
                break
            await asyncio.sleep(0.05)
        assert len(spawned_procs) == 1
        assert spawned_procs[0].returncode is None

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert terminate_called is True
        assert spawned_procs[0].returncode is not None

    asyncio.run(_scenario())


def test_groq_whisper_provider_uses_fresh_no_keepalive_http1_client_per_retry_and_logs_cause_chain(
    tmp_path: Path,
    monkeypatch,
    caplog,
):
    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"ID3-fake-mp3-audio-payload")

    client_inits: list[dict[str, Any]] = []
    attempt_count = 0

    async def _mock_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            try:
                raise BrokenPipeError("underlying socket reset")
            except BrokenPipeError as cause:
                raise httpx.ReadError("outer stream drop") from cause
        if attempt_count == 2:
            return httpx.Response(status_code=520, text="cloudflare origin error")
        return httpx.Response(
            status_code=200,
            json={"language": "vi", "segments": [{"start": 0.0, "end": 1.2, "text": "Ok"}]},
        )

    transport = httpx.MockTransport(_mock_handler)
    real_async_client = httpx.AsyncClient

    def _spy_async_client(*args, **kwargs):
        limits = kwargs.get("limits")
        client_inits.append(
            {
                "http2": kwargs.get("http2"),
                "max_keepalive": getattr(limits, "max_keepalive_connections", None),
                "timeout": kwargs.get("timeout"),
            }
        )
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _spy_async_client)

    async def _noop_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _noop_sleep)

    secret_key = "gsk_secret_should_never_be_logged"
    provider = GroqWhisperProvider(api_key=secret_key, max_concurrent_calls=2)

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(provider.transcribe_chunk(audio_file, language="vi"))

    assert result["language"] == "vi"
    assert attempt_count == 3
    assert len(client_inits) == 3
    assert all(item["http2"] is False for item in client_inits)
    assert all(item["max_keepalive"] == 0 for item in client_inits)
    assert all(item["timeout"].write == 60.0 and item["timeout"].read == 120.0 for item in client_inits)
    log_text = caplog.text
    assert "BrokenPipeError" in log_text
    assert "chunk_000.mp3" in log_text
    assert "status=520" in log_text
    assert secret_key not in log_text


def test_media_processor_defaults_to_10min_48k_and_validates_extracted_sentinel(
    tmp_path: Path,
):
    src = tmp_path / "source.mp4"
    seg_dir = tmp_path / "segments"
    cmd = media_processor.build_ffmpeg_extract_command(src, seg_dir)
    assert cmd[cmd.index("-segment_time") + 1] == "600"
    assert cmd[cmd.index("-b:a") + 1] == "48k"

    seg_dir.mkdir(parents=True, exist_ok=True)
    chunk_0 = seg_dir / "chunk_000.mp3"
    chunk_0.write_bytes(b"audio-chunk-0")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,600.0\n", encoding="utf-8")

    # Missing .extracted sentinel -> not reusable
    assert media_processor.load_reusable_audio_segments(seg_dir) == []

    # With .extracted sentinel -> reusable
    media_processor.mark_audio_segments_complete(seg_dir)
    loaded = media_processor.load_reusable_audio_segments(seg_dir)
    assert len(loaded) == 1
    assert loaded[0].audio_path == chunk_0.resolve()
    assert loaded[0].end_ms == 600_000

    # Empty (0-byte) chunk invalidates reuse
    chunk_1 = seg_dir / "chunk_001.mp3"
    chunk_1.write_bytes(b"")
    (seg_dir / "manifest.csv").write_text(
        "chunk_000.mp3,0.0,600.0\nchunk_001.mp3,600.0,900.0\n", encoding="utf-8"
    )
    assert media_processor.load_reusable_audio_segments(seg_dir) == []

    # Missing second chunk or escaping path invalidates reuse
    chunk_1.unlink()
    assert media_processor.load_reusable_audio_segments(seg_dir) == []


def test_process_task_preserves_segments_on_retryable_whisper_failure_and_resumes_without_redownload_or_zero_pct(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    worker_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=uuid4(),
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=batch.user_id,
        file_name="Large_Drive_Video.mp4",
        file_size=5_000_000_000,
        source_type="gdrive",
        source_drive_file_id="1LargeDriveRetryVideo01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        resolved_output_folder_id="1SubFolderRetry01",
        status="queued",
        progress_pct=0,
        locked_by=None,
        locked_at=None,
        visibility_timeout_sec=90,
        attempts=0,
        max_attempts=3,
        next_run_at=now - timedelta(seconds=1),
        created_at=now,
        updated_at=now,
    )
    fake_db = FencedFakeAsyncSession(batches=[batch], tasks=[task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    download_calls = 0
    extract_calls = 0
    whisper_calls = 0

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-token"

    async def _fake_download(_token, _file_id, dest_path: Path, expected_size, on_progress=None, refresh_access_token=None):
        nonlocal download_calls
        _ = (expected_size, refresh_access_token)
        download_calls += 1
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"video-bytes")
        if on_progress:
            await on_progress(10, 10)
        return dest_path

    async def _fake_probe(_source_path: Path):
        return media_processor.MediaProbeResult(format_name="mp4", duration_sec=600.0, has_audio=True)

    async def _fake_extract(_source_path: Path, output_dir: Path, segment_time_sec: int = 600):
        nonlocal extract_calls
        _ = segment_time_sec
        extract_calls += 1
        output_dir.mkdir(parents=True, exist_ok=True)
        chunk_0 = output_dir / "chunk_000.mp3"
        chunk_0.write_bytes(b"mp3-bytes-0")
        (output_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,600.0\n", encoding="utf-8")
        return [
            media_processor.AudioSegmentSpec(
                chunk_index=0,
                audio_path=chunk_0,
                start_ms=0,
                end_ms=600_000,
            )
        ]

    async def _flaky_transcribe(_self, _audio_path: Path, language: str | None = None):
        nonlocal whisper_calls
        _ = language
        whisper_calls += 1
        if whisper_calls == 1:
            raise media_processor.MediaPipelineError("whisper_failed", "Loi mang tam thoi.")
        return {"language": "vi", "segments": [{"start": 0.0, "end": 3.0, "text": "Thanh cong."}]}

    async def _fake_upload_srt(_token, folder_id, _name, _srt_path):
        return ("1UploadedSrt001", f"https://drive.google.com/drive/folders/{folder_id}")

    monkeypatch.setattr("backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token", _fake_get_token)
    monkeypatch.setattr("backend.app.modules.drive.drive_client.download_drive_file_resumable", _fake_download)
    monkeypatch.setattr("backend.app.shared.media_processor.probe_media", _fake_probe)
    monkeypatch.setattr("backend.app.shared.media_processor.extract_audio_segments", _fake_extract)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr("backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk", _flaky_transcribe)
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.upload_srt_to_drive", _fake_upload_srt)

    async def _scenario():
        claimed_1 = await claim_next_task(fake_db, worker_id)
        assert claimed_1 is not None and claimed_1.status == "downloading"
        await process_task(task_id=task.id, worker_id=worker_id)

        assert task.status == "queued"
        assert task.progress_pct == 40
        assert (tmp_path / "tasks" / str(task.id) / "segments" / media_processor.SEGMENTS_COMPLETE_SENTINEL).is_file()
        assert not (tmp_path / "tasks" / str(task.id) / "source.mp4").exists()

        task.next_run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        claimed_2 = await claim_next_task(fake_db, worker_id)
        assert claimed_2 is not None and claimed_2.status == "transcribing"
        await process_task(task_id=task.id, worker_id=worker_id)

        assert task.status == "completed"
        assert task.progress_pct == 100
        assert download_calls == 1
        assert extract_calls == 1
        assert whisper_calls == 2
        assert not (tmp_path / "tasks" / str(task.id)).exists()

    asyncio.run(_scenario())


def test_process_task_purges_scratch_to_zero_bytes_on_terminal_failure(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    worker_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=uuid4(),
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=batch.user_id,
        file_name="Terminal_Fail.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1TerminalFailDrive01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="transcribing",
        progress_pct=40,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=3,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    seg_dir = tmp_path / "tasks" / str(task.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    chunk_0 = seg_dir / "chunk_000.mp3"
    chunk_0.write_bytes(b"leftover-audio")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,60.0\n", encoding="utf-8")
    media_processor.mark_audio_segments_complete(seg_dir)

    fake_db = FencedFakeAsyncSession(batches=[batch], tasks=[task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _always_fail(_self, _audio_path: Path, language: str | None = None):
        _ = language
        raise media_processor.MediaPipelineError("whisper_failed", "Failed after max attempts.")

    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr("backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk", _always_fail)

    asyncio.run(process_task(task_id=task.id, worker_id=worker_id))

    assert task.status == "failed"
    assert not (tmp_path / "tasks" / str(task.id)).exists()


def test_reclaim_expired_leases_preserves_queued_retry_segments_while_cleaning_orphans(
    tmp_path: Path,
):
    now = datetime.now(timezone.utc)
    queued_retry_task = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Queued_Retry.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1QueuedRetryDrive01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=40,
        locked_by=None,
        locked_at=None,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now + timedelta(seconds=60),
        created_at=now - timedelta(minutes=5),
        updated_at=now,
    )
    stale_queued_task = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Stale_Queued.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1StaleQueuedDrive01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=40,
        locked_by=None,
        locked_at=None,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now - timedelta(hours=10),
        updated_at=now - timedelta(hours=10),
    )
    failed_task = DubTask(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Failed_Task.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1FailedTaskDrive01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="failed",
        progress_pct=40,
        locked_by=None,
        locked_at=None,
        visibility_timeout_sec=90,
        attempts=3,
        max_attempts=3,
        next_run_at=now,
        created_at=now - timedelta(minutes=10),
        updated_at=now,
    )

    for tid in (queued_retry_task.id, stale_queued_task.id, failed_task.id):
        d = tmp_path / "tasks" / str(tid) / "segments"
        d.mkdir(parents=True, exist_ok=True)
        (d / "chunk_000.mp3").write_bytes(b"audio")

    orphan_dir = tmp_path / "tasks" / str(uuid4()) / "segments"
    orphan_dir.mkdir(parents=True, exist_ok=True)
    (orphan_dir / "chunk_000.mp3").write_bytes(b"orphan")

    fake_db = FencedFakeAsyncSession(
        tasks=[queued_retry_task, stale_queued_task, failed_task]
    )
    asyncio.run(reclaim_expired_leases(db=fake_db, workspace_dir=tmp_path))

    assert (tmp_path / "tasks" / str(queued_retry_task.id) / "segments" / "chunk_000.mp3").is_file()
    assert not (tmp_path / "tasks" / str(stale_queued_task.id)).exists()
    assert not (tmp_path / "tasks" / str(failed_task.id)).exists()
    assert not orphan_dir.parent.exists()


def test_shared_whisper_semaphore_caps_concurrency_across_multiple_tasks(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MAX_CONCURRENT_WHISPER_CALLS", 2)
    monkeypatch.setattr("backend.app.worker._whisper_semaphore", None)
    monkeypatch.setattr("backend.app.worker._whisper_semaphore_loop", None)
    monkeypatch.setattr("backend.app.worker._whisper_semaphore_limit", 0)

    active_calls = 0
    max_observed_calls = 0
    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"audio-payload")

    async def _slow_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal active_calls, max_observed_calls
        active_calls += 1
        max_observed_calls = max(max_observed_calls, active_calls)
        await asyncio.sleep(0.05)
        active_calls -= 1
        return httpx.Response(status_code=200, json={"language": "vi", "segments": []})

    transport = httpx.MockTransport(_slow_handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(*args, **{**kwargs, "transport": transport}),
    )

    from backend.app.worker import _get_whisper_semaphore

    async def _scenario():
        shared_sem = _get_whisper_semaphore()
        providers = [
            GroqWhisperProvider(api_key="gsk_test", max_concurrent_calls=2, semaphore=shared_sem)
            for _ in range(4)
        ]
        await asyncio.gather(*(p.transcribe_chunk(audio_file) for p in providers))

    asyncio.run(_scenario())
    assert max_observed_calls <= 2


def test_retry_task_and_batch_allow_upload_task_with_reusable_segments(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    user_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=user_id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="failed",
        created_at=now,
        updated_at=now,
    )
    upload_task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Local_Segmented_Video.mp4",
        file_size=1024 * 1024,
        source_type="upload",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="failed",
        progress_pct=40,
        attempts=3,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    seg_dir = tmp_path / "tasks" / str(upload_task.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    (seg_dir / "chunk_000.mp3").write_bytes(b"mp3-bytes")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,60.0\n", encoding="utf-8")
    media_processor.mark_audio_segments_complete(seg_dir)

    profile = SimpleNamespace(id=user_id, role="member", is_active=True)
    fake_db = FencedFakeAsyncSession(batches=[batch], tasks=[upload_task])

    res_single = asyncio.run(
        retry_task(task_id=upload_task.id, current_profile=profile, db=fake_db)
    )
    assert res_single.status == "queued"
    assert res_single.attempts == 0

    upload_task.status = "failed"
    upload_task.attempts = 3
    res_batch = asyncio.run(
        retry_failed_batch(batch_id=batch.id, current_profile=profile, db=fake_db)
    )
    assert res_batch.retried_count == 1
    assert upload_task.status == "queued"


def test_groq_whisper_provider_logs_task_chunk_context_and_sanitizes_secrets(
    tmp_path: Path,
    monkeypatch,
    caplog,
):
    audio_file = tmp_path / "chunk_003.mp3"
    audio_file.write_bytes(b"ID3-fake-mp3-audio-payload")

    attempt_count = 0

    async def _mock_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            raise httpx.ReadError(
                "drop at https://api.groq.com/audio?api_key=gsk_leaked123&token=ya29.leaked_tok\r\nFORGED_LOG"
            )
        if attempt_count == 2:
            return httpx.Response(
                status_code=503,
                text="upstream retry session_crd=SESS_SECRET_99\nupload_id=UP_SECRET_88",
            )
        return httpx.Response(
            status_code=200,
            json={"language": "vi", "segments": [{"start": 0.0, "end": 1.0, "text": "Ok"}]},
        )

    transport = httpx.MockTransport(_mock_handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: real_async_client(*args, **{**kwargs, "transport": transport}),
    )

    async def _noop_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _noop_sleep)

    retry_counter = 0

    def _on_retry() -> None:
        nonlocal retry_counter
        retry_counter += 1

    provider = GroqWhisperProvider(api_key="gsk_primary_secret_key", max_concurrent_calls=2)
    task_id_str = str(uuid4())
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            provider.transcribe_chunk(
                audio_file,
                language="vi",
                task_id=task_id_str,
                chunk_index=3,
                on_retry=_on_retry,
            )
        )

    assert result["language"] == "vi"
    assert retry_counter == 2
    assert f"task_id={task_id_str}" in caplog.text
    assert "chunk_index=3" in caplog.text
    assert "chunk_003.mp3" in caplog.text
    assert "status=503" in caplog.text
    assert "gsk_leaked123" not in caplog.text
    assert "gsk_primary_secret_key" not in caplog.text
    assert "ya29.leaked_tok" not in caplog.text
    assert "SESS_SECRET_99" not in caplog.text
    assert "UP_SECRET_88" not in caplog.text
    assert "\r\nFORGED_LOG" not in caplog.text
    assert "[REDACTED]" in caplog.text
