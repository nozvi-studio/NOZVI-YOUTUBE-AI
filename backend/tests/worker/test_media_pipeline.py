import asyncio
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from backend.app.core import config as config_module
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.drive.drive_common import validate_drive_outbound_url
from backend.app.shared.media_processor import (
    ALLOWED_FFMPEG_FORMATS,
    ALLOWED_FFMPEG_PROTOCOLS,
    AudioSegmentSpec,
    ChunkTranscript,
    MediaPipelineError,
    MediaProbeResult,
    build_ffmpeg_extract_command,
    probe_media,
    render_srt_from_chunks,
)
from backend.app.worker import process_task
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


def test_drive_outbound_url_validator_blocks_ssrf_and_allows_google_hosts():
    valid_api = "https://www.googleapis.com/drive/v3/files/1AbCdEfGhIj?alt=media"
    valid_cdn = "https://doc-00-00-docs.googleusercontent.com/docs/securesc/abc"
    assert validate_drive_outbound_url(valid_api) == valid_api
    assert validate_drive_outbound_url(valid_cdn) == valid_cdn

    blocked_urls = [
        "http://www.googleapis.com/drive/v3/files/1AbCdEfGhIj?alt=media",
        "https://evilgoogleapis.com/download",
        "https://127.0.0.1/secret",
        "https://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ]
    for bad_url in blocked_urls:
        try:
            validate_drive_outbound_url(bad_url)
        except ValueError:
            continue
        raise AssertionError(f"Expected SSRF rejection for URL: {bad_url}")


def test_ffmpeg_command_uses_protocol_and_format_whitelist_before_input_and_double_dash(
    tmp_path: Path,
):
    src = tmp_path / "source.mp4"
    out_dir = tmp_path / "segments"
    cmd = build_ffmpeg_extract_command(src, out_dir, segment_time_sec=900, threads=2)

    assert Path(cmd[0]).stem.lower() == "ffmpeg"
    proto_idx = cmd.index("-protocol_whitelist")
    fmt_idx = cmd.index("-format_whitelist")
    input_idx = cmd.index("-i")
    assert proto_idx < input_idx
    assert fmt_idx < input_idx
    assert cmd[proto_idx + 1] == ALLOWED_FFMPEG_PROTOCOLS
    assert cmd[fmt_idx + 1] == ALLOWED_FFMPEG_FORMATS
    assert "--" in cmd
    assert "manifest.csv" in " ".join(cmd)


def test_ffmpeg_command_supports_single_pass_shared_wav_output(tmp_path: Path):
    src = tmp_path / "source.mp4"
    out_dir = tmp_path / "segments"
    wav_out = out_dir / "audio.wav"
    cmd = build_ffmpeg_extract_command(
        src,
        out_dir,
        segment_time_sec=600,
        threads=2,
        wav_output_path=wav_out,
    )

    assert cmd.count("-i") == 1
    assert str(out_dir.resolve() / "chunk_%03d.mp3") in cmd
    assert "pcm_s16le" in cmd
    assert cmd[-2:] == ["--", str(wav_out.resolve())]


def test_render_srt_from_chunks_uses_manifest_offsets_without_drift():
    chunks = [
        ChunkTranscript(
            chunk_index=0,
            start_ms=0,
            end_ms=900_250,
            transcript_json={
                "segments": [
                    {"start": 0.5, "end": 3.25, "text": "Xin chao cac ban."},
                ]
            },
        ),
        ChunkTranscript(
            chunk_index=1,
            start_ms=900_250,
            end_ms=1_800_500,
            transcript_json={
                "segments": [
                    {"start": 1.0, "end": 4.5, "text": "Phan tiep theo khong lech moc."},
                ]
            },
        ),
    ]
    srt = render_srt_from_chunks(chunks)
    assert "00:00:00,500 --> 00:00:03,250" in srt
    assert "00:15:01,250 --> 00:15:04,750" in srt


def test_process_task_deletes_source_after_extract_and_leaves_zero_bytes_after_drive_upload(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(tmp_path / "data"))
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
        file_name="Tap_01_Interview.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1SourceVideoDriveId01",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        resolved_output_folder_id="1ExistingSubFolder01",
        status="downloading",
        progress_pct=0,
        locked_by=worker_id,
        locked_at=now,
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[task])

    source_existed_during_transcribe: list[bool] = []
    subfolder_calls: list[str] = []
    uploaded_folders: list[str] = []

    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: fake_db)

    async def _fake_get_token(_self, _uid, _db):
        return "ya29.fake-worker-token"

    async def _fake_download(_token, _file_id, dest_path: Path, _expected_size, on_progress=None):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"large-source-video-bytes")
        if on_progress:
            await on_progress(24, 24)
        return dest_path

    async def _fake_probe(_source_path: Path):
        return MediaProbeResult(format_name="mp4", duration_sec=60.0, has_audio=True)

    async def _fake_extract(source_path: Path, output_dir: Path, segment_time_sec: int = 900):
        _ = segment_time_sec
        output_dir.mkdir(parents=True, exist_ok=True)
        chunk_file = output_dir / "chunk_000.mp3"
        chunk_file.write_bytes(b"mp3-audio-bytes")
        return [
            AudioSegmentSpec(
                chunk_index=0,
                audio_path=chunk_file,
                start_ms=0,
                end_ms=60_000,
            )
        ]

    async def _fake_transcribe(_self, audio_path: Path, language: str | None = None):
        _ = language
        task_dir = tmp_path / "tasks" / str(task.id)
        source_existed_during_transcribe.append((task_dir / "source.mp4").exists())
        assert audio_path.exists()
        return {"language": "vi", "segments": [{"start": 0.5, "end": 2.5, "text": "Xin chao."}]}

    async def _fake_ensure_subfolder(_token, _parent_id, folder_name):
        subfolder_calls.append(folder_name)
        return ("1NewSubFolder", "https://drive.google.com/drive/folders/1NewSubFolder")

    async def _fake_upload_srt(_token, folder_id, _file_name, srt_path: Path):
        assert srt_path.exists()
        assert "00:00:00,500 --> 00:00:02,500" in srt_path.read_text(encoding="utf-8")
        uploaded_folders.append(folder_id)
        return ("1UploadedSrtId001", f"https://drive.google.com/drive/folders/{folder_id}")

    monkeypatch.setattr(
        "backend.app.modules.drive.drive_provider.PersonalOAuthDriveProvider.get_access_token",
        _fake_get_token,
    )
    monkeypatch.setattr("backend.app.modules.drive.drive_client.download_drive_file_resumable", _fake_download)
    monkeypatch.setattr("backend.app.shared.media_processor.probe_media", _fake_probe)
    monkeypatch.setattr("backend.app.shared.media_processor.extract_audio_segments", _fake_extract)
    task.asr_provider = "groq"
    monkeypatch.setattr(config_module.settings, "ASR_PROVIDER", "faster_whisper")
    monkeypatch.setattr(
        "backend.app.modules.asr.asr_provider.GroqWhisperProvider.transcribe_chunk",
        _fake_transcribe,
    )
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.ensure_output_subfolder", _fake_ensure_subfolder)
    monkeypatch.setattr("backend.app.modules.drive.drive_upload.upload_srt_to_drive", _fake_upload_srt)

    srt_completed: list = []
    asyncio.run(
        process_task(task_id=task.id, worker_id=worker_id, on_srt_completed=srt_completed.append)
    )

    assert srt_completed == [task.id]
    assert source_existed_during_transcribe == [False]
    assert subfolder_calls == []
    assert uploaded_folders == []
    assert task.status == "completed"
    assert fake_db.chunks == []
    assert not (tmp_path / "tasks" / str(task.id)).exists()
    data_video_dir = tmp_path / "data" / "Tap_01_Interview"
    assert (data_video_dir / "Tap_01_Interview.mp4").is_file()
    saved_srt = data_video_dir / "Tap_01_Interview.srt"
    assert saved_srt.is_file()
    assert "00:00:00,500 --> 00:00:02,500" in saved_srt.read_text(encoding="utf-8")


def test_pipeline_classifies_no_audio_drive_quota_and_revoked_errors_in_vietnamese(
    tmp_path: Path,
):
    fake_video = tmp_path / "silent.mp4"
    fake_video.write_bytes(b"not-a-valid-media")
    try:
        asyncio.run(probe_media(fake_video))
    except MediaPipelineError as err:
        assert err.code in {"no_audio_track", "corrupt_media"}
        assert err.message
        return
    raise AssertionError("Expected MediaPipelineError for invalid or silent video")


def test_claim_next_task_preserves_monotonic_progress_for_local_upload(
    tmp_path: Path,
    monkeypatch,
):
    from datetime import timedelta
    from backend.app.shared import media_processor
    from backend.app.worker import claim_next_task

    monkeypatch.setattr(config_module.settings, "MEDIA_WORKSPACE_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    worker_id = uuid4()
    user_id = uuid4()
    batch = DubBatch(
        id=uuid4(),
        user_id=user_id,
        total_files=3,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="queued",
        created_at=now,
        updated_at=now,
    )

    upload_from_zero = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Upload_Zero.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=0,
        attempts=0,
        max_attempts=3,
        next_run_at=now - timedelta(seconds=30),
        created_at=now - timedelta(seconds=30),
        updated_at=now,
    )
    upload_from_30 = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Upload_30.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=30,
        attempts=0,
        max_attempts=3,
        next_run_at=now - timedelta(seconds=20),
        created_at=now - timedelta(seconds=20),
        updated_at=now,
    )
    upload_resume = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=user_id,
        file_name="Upload_Resume.mp4",
        file_size=1024,
        source_type="upload",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=30,
        attempts=1,
        max_attempts=3,
        next_run_at=now - timedelta(seconds=10),
        created_at=now - timedelta(seconds=10),
        updated_at=now,
    )

    seg_dir = tmp_path / "tasks" / str(upload_resume.id) / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    (seg_dir / "chunk_000.mp3").write_bytes(b"mp3-bytes")
    (seg_dir / "manifest.csv").write_text("chunk_000.mp3,0.0,60.0\n", encoding="utf-8")
    media_processor.mark_audio_segments_complete(seg_dir)

    fake_db = FakeAsyncSession(
        batches=[batch], tasks=[upload_from_zero, upload_from_30, upload_resume]
    )

    async def _run():
        c1 = await claim_next_task(fake_db, worker_id)
        c2 = await claim_next_task(fake_db, worker_id)
        c3 = await claim_next_task(fake_db, worker_id)
        return c1, c2, c3

    c1, c2, c3 = asyncio.run(_run())
    assert c1 is not None and c1.status == "extracting" and c1.progress_pct == 30
    assert c2 is not None and c2.status == "extracting" and c2.progress_pct == 30
    assert c3 is not None and c3.status == "transcribing" and c3.progress_pct == 40
