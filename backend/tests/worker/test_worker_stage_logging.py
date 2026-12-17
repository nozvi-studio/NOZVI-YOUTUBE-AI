import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubBatch, DubTask, DubTaskChunk
from backend.app.shared import media_processor
from backend.app.modules.asr.asr_provider import GroqWhisperProvider
from backend.app.worker import (
    TaskLeaseLostError,
    process_task,
    run_srt_stage,
    run_worker_loop,
)
from backend.app.worker import runner as worker_runner
from backend.app.worker.stages import srt_output_stage
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)

REPO_ROOT = Path(__file__).resolve().parents[3]
EMOJI_CHARS = (
    "\U0001F300",
    "\U0001F680",
    "\u2705",
    "\u274C",
    "\u26A0",
)


def _assert_no_emoji(text: str) -> None:
    for ch in text:
        code = ord(ch)
        assert not (
            0x1F300 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF
        ), f"Unexpected emoji/symbol U+{code:X} in log output: {text}"


def _make_batch_and_task(
    *,
    source_type: str = "gdrive",
    status: str = "downloading",
    attempts: int = 1,
    max_attempts: int = 3,
    worker_id=None,
    next_run_at=...,
    created_at=None,
) -> tuple[DubBatch, DubTask]:
    now = datetime.now(timezone.utc)
    user_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=user_id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="processing",
        created_at=now,
        updated_at=now,
    )
    resolved_created = now - timedelta(seconds=10) if created_at is None else created_at
    resolved_next_run = now - timedelta(seconds=5) if next_run_at is ... else next_run_at
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Stage_Logging_Clip.mp4",
        file_size=2 * 1024 * 1024,
        source_type=source_type,
        source_drive_file_id="1DriveSourceLogging01" if source_type == "gdrive" else None,
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        resolved_output_folder_id="1SubFolderLogging01",
        status=status,
        progress_pct=30 if source_type == "upload" else 0,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=attempts,
        max_attempts=max_attempts,
        next_run_at=resolved_next_run,
        created_at=resolved_created,
        updated_at=now,
    )
    return batch, task


def test_worker_emits_structured_stage_and_task_logs_for_gdrive_and_upload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    worker_id = uuid4()

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.secret_drive_token_value"

    async def _fake_download(_token, _file_id, dest_path: Path, _expected_size, on_progress=None):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"video-payload-bytes" * 64)
        if on_progress:
            await on_progress(1216, 1216)
        return dest_path

    async def _fake_probe(_source_path: Path):
        return media_processor.MediaProbeResult(format_name="mp4", duration_sec=42.5, has_audio=True)

    async def _fake_extract(_source_path: Path, output_dir: Path, segment_time_sec: int = 600):
        _ = segment_time_sec
        output_dir.mkdir(parents=True, exist_ok=True)
        chunk_file = output_dir / "chunk_000.mp3"
        chunk_file.write_bytes(b"mp3-bytes")
        (output_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,42.5\n", encoding="utf-8")
        return [
            media_processor.AudioSegmentSpec(
                chunk_index=0,
                audio_path=chunk_file,
                start_ms=0,
                end_ms=42_500,
            )
        ]

    # 3-argument legacy signature test for backward compatibility with existing tests
    async def _legacy_three_arg_transcribe(_self, audio_path: Path, language: str | None = None):
        _ = language
        assert audio_path.is_file()
        return {"language": "Vietnamese", "segments": [{"start": 0.0, "end": 2.0, "text": "Xin chao."}]}

    async def _fake_upload_srt(_token, folder_id, _name, _srt_path):
        return ("1UploadedSrtLog01", f"https://drive.google.com/drive/folders/{folder_id}")

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr(
        "backend.app.modules.drive.drive_client.download_drive_file_resumable",
        _fake_download,
    )
    monkeypatch.setattr("backend.app.shared.media_processor.probe_media", _fake_probe)
    monkeypatch.setattr("backend.app.shared.media_processor.extract_audio_segments", _fake_extract)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(
        "backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk",
        _legacy_three_arg_transcribe,
    )
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.upload_srt_to_drive", _fake_upload_srt)

    # 1. Google Drive full pipeline
    g_batch, g_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", worker_id=worker_id
    )
    g_db = FakeAsyncSession(batches=[g_batch], tasks=[g_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: g_db)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=g_task.id, worker_id=worker_id))

    g_logs = caplog.text
    _assert_no_emoji(g_logs)
    assert f"event=stage_completed stage=download task_id={g_task.id} batch_id={g_batch.id} source_type=gdrive" in g_logs
    assert "throughput_mb_s=" in g_logs
    assert f"event=stage_completed stage=extract task_id={g_task.id} batch_id={g_batch.id}" in g_logs
    assert "reused_segments=false" in g_logs
    assert f"event=stage_completed stage=transcribe task_id={g_task.id} batch_id={g_batch.id} segments_total=1 chunks_reused=0 chunks_transcribed=1 detected_language=vi retry_count=0" in g_logs
    assert f"event=stage_completed stage=upload_output task_id={g_task.id} batch_id={g_batch.id}" in g_logs
    assert f"event=task_finished task_id={g_task.id} batch_id={g_batch.id} source_type=gdrive status=completed attempt=1" in g_logs
    assert "queued_wait_s=" in g_logs
    assert "worker_total_s=" in g_logs
    assert "ya29.secret_drive_token_value" not in g_logs

    # 2. Local Upload full pipeline (no stage=download, download_s=0.000)
    u_batch, u_task = _make_batch_and_task(
        source_type="upload", status="extracting", worker_id=worker_id
    )
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / f"{u_task.id}.mp4").write_bytes(b"local-upload-payload")
    u_db = FakeAsyncSession(batches=[u_batch], tasks=[u_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: u_db)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=u_task.id, worker_id=worker_id))

    u_logs = caplog.text
    _assert_no_emoji(u_logs)
    assert "stage=download" not in u_logs
    assert f"event=stage_completed stage=extract task_id={u_task.id} batch_id={u_batch.id}" in u_logs
    assert f"event=stage_completed stage=transcribe task_id={u_task.id} batch_id={u_batch.id}" in u_logs
    assert f"event=stage_completed stage=upload_output task_id={u_task.id} batch_id={u_batch.id}" in u_logs
    assert f"event=task_finished task_id={u_task.id} batch_id={u_batch.id} source_type=upload status=completed attempt=1" in u_logs
    assert "download_s=0.000" in u_logs


def test_worker_logs_reused_segments_chunk_retries_and_handles_naive_null_timestamps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    worker_id = uuid4()
    naive_created = datetime(2026, 11, 28, 2, 0, 0)
    batch, task = _make_batch_and_task(
        source_type="gdrive",
        status="transcribing",
        attempts=2,
        worker_id=worker_id,
        next_run_at=None,
        created_at=naive_created,
    )
    task.duration = None

    seg_dir = tmp_path / "tasks" / str(task.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    c0 = seg_dir / "chunk_000.mp3"
    c1 = seg_dir / "chunk_001.mp3"
    c0.write_bytes(b"audio-0")
    c1.write_bytes(b"audio-1")
    (seg_dir / "manifest.csv").write_text(
        "chunk_000.mp3,0.0,60.0\nchunk_001.mp3,60.0,120.0\n", encoding="utf-8"
    )
    media_processor.mark_audio_segments_complete(seg_dir)

    chunk_done = DubTaskChunk(
        id=uuid4(),
        task_id=task.id,
        chunk_index=0,
        start_ms=0,
        end_ms=60_000,
        status="completed",
        transcript_json={"language": "en", "segments": [{"start": 0.0, "end": 1.5, "text": "Hello"}]},
        updated_at=datetime.now(timezone.utc),
    )

    fake_db = FakeAsyncSession(batches=[batch], tasks=[task], chunks=[chunk_done])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-tok"

    async def _fake_upload_srt(_token, folder_id, _name, _srt_path):
        return ("1UploadedSrtReuse01", f"https://drive.google.com/drive/folders/{folder_id}")

    async def _fake_transcribe_with_retries(
        _self,
        _audio_path: Path,
        language: str | None = None,
        *,
        task_id: str | None = None,
        chunk_index: int | None = None,
        on_retry=None,
    ):
        assert language == "en"
        assert task_id == str(task.id)
        assert chunk_index == 1
        assert on_retry is not None
        on_retry()
        on_retry()
        return {"language": "en", "segments": [{"start": 0.0, "end": 2.0, "text": "World"}]}

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.upload_srt_to_drive", _fake_upload_srt)
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(GroqWhisperProvider, "transcribe_chunk", _fake_transcribe_with_retries)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=task.id, worker_id=worker_id))

    assert task.status == "completed"
    logs = caplog.text
    assert f"event=stage_completed stage=extract task_id={task.id} batch_id={batch.id} duration_sec=120.00 segments_count=2 reused_segments=true elapsed_s=0.000" in logs
    assert f"event=stage_completed stage=transcribe task_id={task.id} batch_id={batch.id} segments_total=2 chunks_reused=1 chunks_transcribed=1 detected_language=en retry_count=2" in logs
    assert f"event=task_finished task_id={task.id} batch_id={batch.id} source_type=gdrive status=completed attempt=2" in logs
    assert "extract_s=0.000" in logs


def test_completion_fencing_raises_lease_lost_and_prevents_zombie_finished_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    worker_id = uuid4()
    batch, task = _make_batch_and_task(
        source_type="upload", status="transcribing", attempts=1, worker_id=worker_id
    )
    seg_dir = tmp_path / "tasks" / str(task.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    chunk_0 = seg_dir / "chunk_000.mp3"
    chunk_0.write_bytes(b"mp3-bytes")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,30.0\n", encoding="utf-8")
    media_processor.mark_audio_segments_complete(seg_dir)

    fake_db = FakeAsyncSession(batches=[batch], tasks=[task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-tok"

    async def _fake_transcribe(_self, _audio_path, language=None):
        _ = language
        return {"language": "vi", "segments": [{"start": 0.0, "end": 1.0, "text": "Test"}]}

    async def _fake_upload_srt(_token, folder_id, _name, _srt_path):
        return ("1Srt01", f"https://drive.google.com/drive/folders/{folder_id}")

    async def _fenced_false(*_args, **_kwargs) -> bool:
        # Simulate another worker stealing the lease while DB status is NOT cancelled
        task.locked_by = uuid4()
        return False

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "groq")
    monkeypatch.setattr(GroqWhisperProvider, "transcribe_chunk", _fake_transcribe)
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.upload_srt_to_drive", _fake_upload_srt)
    monkeypatch.setattr(srt_output_stage, "commit_task_completion", _fenced_false)

    # Direct run_srt_stage call must raise TaskLeaseLostError
    lost_event = asyncio.Event()
    with pytest.raises(TaskLeaseLostError):
        asyncio.run(
            run_srt_stage(
                db=fake_db,  # type: ignore[arg-type]
                task=task,
                worker_id=worker_id,
                attempts=1,
                workspace_dir=tmp_path,
                task_dir=tmp_path / "tasks" / str(task.id),
                lost_lease_event=lost_event,
                reserved_state={"reserved": False},
            )
        )
    assert lost_event.is_set()

    # process_task must NOT emit event=task_finished for zombie worker
    task.locked_by = worker_id
    task.status = "transcribing"
    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=task.id, worker_id=worker_id))

    assert "event=stage_completed stage=upload_output" not in caplog.text
    assert "event=task_finished" not in caplog.text


def test_process_task_early_guards_and_terminal_statuses_logging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    worker_id = uuid4()

    # 1. Early guard: missing task & wrong locked_by emit zero task_finished logs
    batch, wrong_owner_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", worker_id=uuid4()
    )
    guard_db = FakeAsyncSession(batches=[batch], tasks=[wrong_owner_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: guard_db)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=uuid4(), worker_id=worker_id))
        asyncio.run(process_task(task_id=wrong_owner_task.id, worker_id=worker_id))
    assert "event=task_finished" not in caplog.text

    # 2. Failed (exhausted attempts) + CWE-532 / CWE-117 exception log sanitization
    f_batch, f_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", attempts=3, max_attempts=3, worker_id=worker_id
    )
    f_db = FakeAsyncSession(batches=[f_batch], tasks=[f_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: f_db)

    secret_url = (
        "https://www.googleapis.com/upload/drive/v3/files"
        "?uploadType=resumable&upload_id=SECRET_UP_123&session_crd=SECRET_SESS_456"
        "&api_key=gsk_secret999&token=ya29.secret_tok\r\nFAKE_INJECTED_LOG_LINE"
    )

    async def _boom_pipeline(**_kwargs):
        raise RuntimeError(f"Drive transfer aborted at {secret_url}")

    monkeypatch.setattr(worker_runner, "run_srt_stage", _boom_pipeline)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=f_task.id, worker_id=worker_id))

    assert f_task.status == "failed"
    assert f"event=task_finished task_id={f_task.id} batch_id={f_batch.id} source_type=gdrive status=failed attempt=3" in caplog.text
    assert "SECRET_UP_123" not in caplog.text
    assert "SECRET_SESS_456" not in caplog.text
    assert "gsk_secret999" not in caplog.text
    assert "ya29.secret_tok" not in caplog.text
    assert "\r\nFAKE_INJECTED_LOG_LINE" not in caplog.text
    assert "[REDACTED]" in caplog.text
    assert "uploadType=resumable" in caplog.text

    # 3. Cancelled task emits status=cancelled
    c_batch, c_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", attempts=1, worker_id=worker_id
    )
    c_db = FakeAsyncSession(batches=[c_batch], tasks=[c_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: c_db)

    async def _cancel_pipeline(**kwargs):
        c_task.status = "cancelled"
        kwargs["lost_lease_event"].set()
        raise TaskLeaseLostError("cancelled by user")

    monkeypatch.setattr(worker_runner, "run_srt_stage", _cancel_pipeline)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=c_task.id, worker_id=worker_id))
    assert f"event=task_finished task_id={c_task.id} batch_id={c_batch.id} source_type=gdrive status=cancelled attempt=1" in caplog.text

    # 4. Requeued via ScratchDiskBusyError
    d_batch, d_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", attempts=1, worker_id=worker_id
    )
    d_db = FakeAsyncSession(batches=[d_batch], tasks=[d_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: d_db)

    async def _disk_busy_pipeline(**_kwargs):
        raise worker_runner.ScratchDiskBusyError("disk busy")

    monkeypatch.setattr(worker_runner, "run_srt_stage", _disk_busy_pipeline)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=d_task.id, worker_id=worker_id))
    assert d_task.status == "queued"
    assert d_task.attempts == 0
    assert f"event=task_finished task_id={d_task.id} batch_id={d_batch.id} source_type=gdrive status=requeued attempt=1" in caplog.text

    # 5. Requeued via retryable error (attempts < max_attempts)
    r_batch, r_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", attempts=1, max_attempts=3, worker_id=worker_id
    )
    r_db = FakeAsyncSession(batches=[r_batch], tasks=[r_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: r_db)
    monkeypatch.setattr(worker_runner, "run_srt_stage", _boom_pipeline)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(process_task(task_id=r_task.id, worker_id=worker_id))
    assert f"event=task_finished task_id={r_task.id} batch_id={r_batch.id} source_type=gdrive status=requeued attempt=1" in caplog.text

    # 6. Requeued via graceful worker shutdown
    s_batch, s_task = _make_batch_and_task(
        source_type="gdrive", status="downloading", attempts=1, worker_id=worker_id
    )
    s_db = FakeAsyncSession(batches=[s_batch], tasks=[s_task])
    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: s_db)
    stop_ev = asyncio.Event()

    async def _shutdown_pipeline(**kwargs):
        stop_ev.set()
        kwargs["lost_lease_event"].set()
        raise TaskLeaseLostError("worker stopping")

    monkeypatch.setattr(worker_runner, "run_srt_stage", _shutdown_pipeline)

    caplog.clear()
    with caplog.at_level(logging.INFO):
        asyncio.run(
            process_task(
                task_id=s_task.id,
                worker_id=worker_id,
                worker_stop_event=stop_ev,
            )
        )
    assert f"event=task_finished task_id={s_task.id} batch_id={s_batch.id} source_type=gdrive status=requeued attempt=1" in caplog.text


def test_worker_httpx_log_level_config_validation_and_env_example(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    assert config_module.parse_worker_httpx_log_level(None) == "WARNING"
    assert config_module.parse_worker_httpx_log_level("   ") == "WARNING"
    assert config_module.parse_worker_httpx_log_level("info") == "INFO"
    assert config_module.parse_worker_httpx_log_level("error") == "ERROR"

    for invalid in ("VERBOSE", "TRACE", "123", 42):
        with pytest.raises(ValueError):
            config_module.parse_worker_httpx_log_level(invalid)  # type: ignore[arg-type]

    monkeypatch.setenv("WORKER_HTTPX_LOG_LEVEL", "INVALID_LEVEL")
    with pytest.raises(ValueError):
        config_module.Settings()
    monkeypatch.delenv("WORKER_HTTPX_LOG_LEVEL", raising=False)

    bad_cfg = config_module.Settings()
    bad_cfg.WORKER_HTTPX_LOG_LEVEL = "INVALID"
    with pytest.raises(ValueError):
        bad_cfg.validate_phase3_runtime_settings()

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    block2 = env_example.split("BLOCK 2: OPTIONAL TUNING & LEGACY FALLBACKS", 1)[1]
    assert "# WORKER_HTTPX_LOG_LEVEL=WARNING" in block2

    # Verify run_worker_loop sets httpx and httpcore loggers to WARNING
    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    prev_httpx_level = httpx_logger.level
    prev_httpcore_level = httpcore_logger.level
    httpx_logger.setLevel(logging.INFO)
    httpcore_logger.setLevel(logging.DEBUG)

    monkeypatch.setattr(config_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(config_module.settings, "DATABASE_URL", "postgresql+asyncpg://localhost:5432/test")
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "WORKER_HTTPX_LOG_LEVEL", "WARNING")

    async def _noop_cancel_listener(_events, _stop):
        return None

    monkeypatch.setattr(worker_runner, "_cancel_listener_loop", _noop_cancel_listener)

    stop_ev = asyncio.Event()
    stop_ev.set()
    try:
        asyncio.run(run_worker_loop(stop_event=stop_ev))
        assert httpx_logger.level == logging.WARNING
        assert httpcore_logger.level == logging.WARNING
    finally:
        httpx_logger.setLevel(prev_httpx_level)
        httpcore_logger.setLevel(prev_httpcore_level)
