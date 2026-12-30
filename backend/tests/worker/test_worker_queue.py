import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from backend.app.models.transvoice import DubTask, DubTaskChunk
from backend.app.worker import (
    claim_next_task,
    commit_task_completion,
    reclaim_expired_leases,
    renew_task_lease,
)
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


def _make_task(**overrides) -> DubTask:
    now = datetime.now(timezone.utc)
    defaults = dict(
        id=uuid4(),
        batch_id=uuid4(),
        user_id=uuid4(),
        file_name="Worker_Test.mp4",
        file_size=1024 * 1024,
        source_type="gdrive",
        source_drive_file_id="1WorkerDriveFile0001",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=0,
        locked_by=None,
        locked_at=None,
        visibility_timeout_sec=90,
        attempts=0,
        max_attempts=3,
        next_run_at=now - timedelta(seconds=1),
        created_at=now - timedelta(seconds=5),
        updated_at=now,
    )
    defaults.update(overrides)
    return DubTask(**defaults)


def test_claim_next_task_uses_skip_locked_and_sets_lease_and_attempts():
    queued_task = _make_task(status="queued", attempts=0)
    fake_db = FakeAsyncSession(tasks=[queued_task])
    worker_id = uuid4()

    claimed = asyncio.run(
        claim_next_task(
            db=fake_db,
            worker_id=worker_id,
            lease_timeout_sec=90,
        )
    )
    assert claimed is not None
    assert claimed.id == queued_task.id
    assert claimed.locked_by == worker_id
    assert claimed.locked_at is not None
    assert claimed.attempts == 1
    assert any("skip locked" in sql.lower() for sql in fake_db.executed_sql)


def test_renew_task_lease_updates_locked_at_only_for_active_owner():
    worker_a = uuid4()
    worker_b = uuid4()
    active_task = _make_task(
        status="transcribing",
        locked_by=worker_a,
        locked_at=datetime.now(timezone.utc) - timedelta(seconds=40),
        attempts=1,
    )
    fake_db = FakeAsyncSession(tasks=[active_task])

    renewed_owner = asyncio.run(
        renew_task_lease(
            db=fake_db,
            task_id=active_task.id,
            worker_id=worker_a,
            attempts=1,
        )
    )
    renewed_wrong_worker = asyncio.run(
        renew_task_lease(
            db=fake_db,
            task_id=active_task.id,
            worker_id=worker_b,
            attempts=1,
        )
    )
    assert renewed_owner is True
    assert renewed_wrong_worker is False


def test_commit_task_completion_fencing_blocks_zombie_worker_and_deletes_chunks():
    worker_live = uuid4()
    worker_zombie = uuid4()
    now = datetime.now(timezone.utc)
    task = _make_task(
        status="uploading_output",
        locked_by=worker_live,
        locked_at=now,
        attempts=2,
    )
    chunk_0 = DubTaskChunk(
        id=uuid4(),
        task_id=task.id,
        chunk_index=0,
        start_ms=0,
        end_ms=900_000,
        status="completed",
        transcript_json={"segments": []},
        updated_at=now,
    )
    fake_db = FakeAsyncSession(tasks=[task], chunks=[chunk_0])

    zombie_result = asyncio.run(
        commit_task_completion(
            db=fake_db,
            task_id=task.id,
            worker_id=worker_zombie,
            attempts=1,
            output_srt_drive_file_id="1ZombieSrtFileId0001",
            output_drive_web_link="https://drive.google.com/drive/folders/1Zombie",
        )
    )
    assert zombie_result is False
    assert len(fake_db.chunks) == 1

    live_result = asyncio.run(
        commit_task_completion(
            db=fake_db,
            task_id=task.id,
            worker_id=worker_live,
            attempts=2,
            output_srt_drive_file_id="1OutputSrtDriveFileId001",
            output_drive_web_link="https://drive.google.com/drive/folders/1OutputFolder001",
        )
    )
    assert live_result is True
    assert task.status == "completed"
    assert task.output_srt_drive_file_id == "1OutputSrtDriveFileId001"
    assert fake_db.chunks == []


def test_lease_reclaimer_requeues_expired_lease_and_never_cancels_queued_tasks(tmp_path: Path):
    now = datetime.now(timezone.utc)
    expired_retryable = _make_task(
        status="transcribing",
        locked_by=uuid4(),
        locked_at=now - timedelta(seconds=300),
        visibility_timeout_sec=90,
        attempts=1,
        max_attempts=3,
    )
    expired_exhausted = _make_task(
        status="downloading",
        locked_by=uuid4(),
        locked_at=now - timedelta(seconds=300),
        visibility_timeout_sec=90,
        attempts=3,
        max_attempts=3,
    )
    untouched_queued = _make_task(status="queued", attempts=0)

    orphan_id = uuid4()
    orphan_dir = tmp_path / "tasks" / str(orphan_id)
    orphan_dir.mkdir(parents=True, exist_ok=True)
    (orphan_dir / "temp.mp3").write_bytes(b"orphan")

    fake_db = FakeAsyncSession(
        tasks=[expired_retryable, expired_exhausted, untouched_queued]
    )

    reclaimed_count = asyncio.run(
        reclaim_expired_leases(
            db=fake_db,
            workspace_dir=tmp_path,
        )
    )
    assert reclaimed_count == 2
    assert expired_retryable.status == "queued"
    assert expired_retryable.locked_by is None
    assert expired_exhausted.status == "failed"
    assert untouched_queued.status == "queued"
    assert not orphan_dir.exists()


def test_a_restarted_worker_goes_on_with_the_episodes_that_wait_for_a_table(monkeypatch):
    """Only the worker may restart; the API, which also does this at its start, keeps running."""
    from backend.app.worker import runner

    async def nothing(*_args, **_kwargs):
        return None

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr("backend.app.core.database.AsyncSessionLocal", lambda: _Session())
    monkeypatch.setattr(runner, "_cancel_listener_loop", nothing)
    monkeypatch.setattr(runner, "reclaim_expired_leases", nothing)
    monkeypatch.setattr(runner, "claim_next_task", nothing)
    monkeypatch.setattr(runner.tus_uploads, "cleanup_abandoned_tus_uploads", nothing)

    async def scenario():
        stop, resumed = asyncio.Event(), asyncio.Event()

        async def resume():
            resumed.set()
            raise OSError("database is locked")  # Must not end the worker.

        monkeypatch.setattr(runner.srt_translator, "resume_all_waiting", resume)
        worker = asyncio.create_task(runner.run_worker_loop(stop_event=stop))
        try:
            await asyncio.wait_for(resumed.wait(), timeout=5)
            await asyncio.sleep(0.1)
            assert not worker.done()
        finally:
            stop.set()
            await asyncio.wait_for(worker, timeout=10)

    asyncio.run(scenario())
