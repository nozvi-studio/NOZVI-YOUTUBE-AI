"""Tests for Data-First Local SQLite WAL state, auto-pruning, job_runs tracking, and local SSE bridge."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.modules.pipeline.internal_router import router as internal_router
from backend.app.core import config as config_module
from backend.app.core import local_db
from backend.app.models.job_run import JobRun
from backend.app.models.market import Market
from backend.app.models.narration import Narration
from backend.app.models.profile import Profile
from backend.app.models.render_job import RenderJob
from backend.app.models.transvoice import DubBatch, DubTask, DubTaskChunk
from backend.app.modules.pipeline import job_tracker
from backend.app.modules.pipeline import local_data_scanner
from backend.app.shared import sse_hub
from backend.app.worker import job_queue as worker_queue


async def _init_cloud_sqlite(db_path: Path):
    """Create a lightweight in-file SQLite DB mimicking Supabase cloud tables for unit tests."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        execution_options={"schema_translate_map": {"public": None}},
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Profile.__table__.create(sync_conn, checkfirst=True)
        )
        await conn.run_sync(
            lambda sync_conn: Market.__table__.create(sync_conn, checkfirst=True)
        )
        await conn.run_sync(
            lambda sync_conn: JobRun.__table__.create(sync_conn, checkfirst=True)
        )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


def test_local_sqlite_wal_crud_upsert_and_worker_claim(tmp_path: Path, monkeypatch):
    """Verify SQLite WAL DDL, cross-dialect CRUD/upsert, CAS claim, and expired lease reclaim."""

    async def _run() -> None:
        data_dir = tmp_path / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
        monkeypatch.setattr(config_module.settings, "LOCAL_STATE_MODE", "sqlite")
        await local_db.dispose_local_engine()

        try:
            await local_db.ensure_local_db_ready()
            db_file = data_dir / ".nozvi_local.db"
            assert db_file.is_file()

            user_id = uuid4()
            batch_id = uuid4()
            task_id = uuid4()
            market_id = uuid4()
            worker_a = uuid4()
            worker_b = uuid4()

            async with local_db.LocalAsyncSessionLocal() as db:
                assert local_db.is_sqlite_session(db)
                db.add(
                    DubBatch(
                        id=batch_id,
                        user_id=user_id,
                        total_files=1,
                        output_mode="batch_root",
                        status="queued",
                    )
                )
                db.add(
                    DubTask(
                        id=task_id,
                        batch_id=batch_id,
                        user_id=user_id,
                        source_type="upload",
                        file_name="demo_video.mp4",
                        file_size=1024,
                        target_output_folder_id="demo_video",
                        status="queued",
                        pipeline_steps=["srt", "translate", "tts", "render"],
                        target_market_ids=[str(market_id)],
                    )
                )
                await db.flush()

                # Test cross-dialect INSERT OR IGNORE for DubTaskChunk
                chunk_stmt = local_db.build_insert_ignore_stmt(
                    db,
                    DubTaskChunk,
                    values={
                        "id": uuid4(),
                        "task_id": task_id,
                        "chunk_index": 0,
                        "start_ms": 0,
                        "end_ms": 30000,
                        "status": "completed",
                        "transcript_json": {"segments": [{"text": "hello"}]},
                    },
                )
                await db.execute(chunk_stmt)
                await db.execute(chunk_stmt)  # idempotent duplicate ignored

                # Test cross-dialect UPSERT for RenderJob
                now = datetime.now(timezone.utc)
                for stage_name in ("queued", "mixing"):
                    upsert_stmt = local_db.build_upsert_stmt(
                        db,
                        RenderJob,
                        values={
                            "task_id": task_id,
                            "market_id": market_id,
                            "state": stage_name,
                            "progress_pct": 10 if stage_name == "mixing" else 0,
                            "stage": stage_name,
                            "subtitle_config": {"enabled": False},
                            "created_at": now,
                            "updated_at": now,
                        },
                        index_elements=["task_id", "market_id"],
                        set_={
                            "state": stage_name,
                            "progress_pct": 10 if stage_name == "mixing" else 0,
                            "stage": stage_name,
                            "updated_at": now,
                        },
                    )
                    await db.execute(upsert_stmt)

                await db.commit()

                chunks = list(
                    (await db.execute(select(DubTaskChunk).where(DubTaskChunk.task_id == task_id)))
                    .scalars()
                    .all()
                )
                assert len(chunks) == 1
                rj = await db.get(RenderJob, (task_id, market_id))
                assert rj is not None and rj.state == "mixing" and rj.progress_pct == 10

            # Test SQLite CAS claim_next_task
            async with local_db.LocalAsyncSessionLocal() as db:
                claimed = await worker_queue.claim_next_task(
                    db, worker_id=worker_a
                )
                assert claimed is not None
                assert claimed.id == task_id
                assert claimed.locked_by == worker_a
                assert claimed.status == "extracting"
                assert claimed.attempts == 1

            # Second worker should NOT claim the already-locked task
            async with local_db.LocalAsyncSessionLocal() as db:
                claimed2 = await worker_queue.claim_next_task(
                    db, worker_id=worker_b
                )
                assert claimed2 is None

            # Expire lease artificially and verify Python-side reclaim works on SQLite
            async with local_db.LocalAsyncSessionLocal() as db:
                row = await db.get(DubTask, task_id)
                assert row is not None
                row.locked_at = datetime.now(timezone.utc) - timedelta(seconds=600)
                row.visibility_timeout_sec = 60
                await db.commit()

            async with local_db.LocalAsyncSessionLocal() as db:
                ws_dir = tmp_path / "workspace"
                ws_dir.mkdir(parents=True, exist_ok=True)
                reclaimed = await worker_queue.reclaim_expired_leases(db, ws_dir)
                assert reclaimed == 1
                row = await db.get(DubTask, task_id)
                assert row is not None
                assert row.status == "queued"
                assert row.locked_by is None
        finally:
            await local_db.dispose_local_engine()

    asyncio.run(_run())


def test_data_first_scanner_discovers_prunes_and_shares_across_users(
    tmp_path: Path, monkeypatch
):
    """Folder added to data/ appears immediately, deleted folder is pruned, shared across users."""

    async def _run() -> None:
        data_dir = tmp_path / "data"
        video_dir = data_dir / "EP01"
        video_dir.mkdir(parents=True, exist_ok=True)
        (video_dir / "EP01.mp4").write_bytes(b"0" * 1024)
        (video_dir / "EP01.srt").write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nXin chao\n", encoding="utf-8"
        )
        (video_dir / "EP01.KR.srt").write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nAnnyeong\n", encoding="utf-8"
        )
        (video_dir / "EP01.KR.mp3").write_bytes(b"ID3" + b"\x00" * 256)
        (video_dir / "EP01.KR.mp4").write_bytes(b"ftyp" + b"\x00" * 256)

        monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
        monkeypatch.setattr(config_module.settings, "LOCAL_STATE_MODE", "sqlite")
        await local_db.dispose_local_engine()

        cloud_engine, cloud_factory = await _init_cloud_sqlite(tmp_path / "cloud.db")
        market_id = uuid4()
        user_a = uuid4()
        user_b = uuid4()

        try:
            async with cloud_factory() as cdb:
                cdb.add(
                    Market(
                        id=market_id,
                        user_id=user_a,
                        code="KR",
                        name="Han Quoc",
                        target_language="Korean",
                        chars_per_second=14.0,
                        is_active=True,
                    )
                )
                await cdb.commit()

            await local_db.ensure_local_db_ready()
            folders_a = await local_data_scanner.reconcile_local_data_for_user(
                user_a,
                data_dir=data_dir,
                force=True,
                cloud_session_factory=cloud_factory,
            )
            assert len(folders_a) == 1

            async with local_db.LocalAsyncSessionLocal() as ldb:
                tasks = list((await ldb.execute(select(DubTask))).scalars().all())
                assert len(tasks) == 1
                task = tasks[0]
                assert task.file_name == "EP01.mp4"
                assert task.status == "completed"
                assert str(market_id) in (task.market_translations or {})

                narr = await ldb.get(Narration, (task.id, market_id))
                assert narr is not None and narr.state == "ready"
                rj = await ldb.get(RenderJob, (task.id, market_id))
                assert rj is not None and rj.state == "ready"

            # User B signs in on the SAME machine -> sees the same video without duplicating!
            folders_b = await local_data_scanner.reconcile_local_data_for_user(
                user_b,
                data_dir=data_dir,
                force=True,
                cloud_session_factory=cloud_factory,
            )
            assert len(folders_b) == 1
            async with local_db.LocalAsyncSessionLocal() as ldb:
                tasks_b = list((await ldb.execute(select(DubTask))).scalars().all())
                assert len(tasks_b) == 1

            # Delete folder from data/ -> next scan auto-prunes the task and empty batch!
            for child in list(video_dir.iterdir()):
                child.unlink()
            video_dir.rmdir()

            folders_after = await local_data_scanner.reconcile_local_data_for_user(
                user_b,
                data_dir=data_dir,
                force=True,
                cloud_session_factory=cloud_factory,
            )
            assert len(folders_after) == 0
            async with local_db.LocalAsyncSessionLocal() as ldb:
                remaining_tasks = list((await ldb.execute(select(DubTask))).scalars().all())
                remaining_batches = list((await ldb.execute(select(DubBatch))).scalars().all())
                assert len(remaining_tasks) == 0
                assert len(remaining_batches) == 0
        finally:
            await local_db.dispose_local_engine()
            await cloud_engine.dispose()

    asyncio.run(_run())


def test_job_tracker_milestones_cost_and_rbac(tmp_path: Path):
    """Verify job_runs upserts milestones, sums USD costs, and enforces member vs admin RBAC."""

    async def _run() -> None:
        cloud_engine, cloud_factory = await _init_cloud_sqlite(tmp_path / "cloud_jobs.db")
        user_a = uuid4()
        user_b = uuid4()
        task_a = uuid4()
        task_b = uuid4()

        try:
            async with cloud_factory() as cdb:
                cdb.add(Profile(id=user_a, email="alice@nozvi.com", role="member"))
                cdb.add(Profile(id=user_b, email="bob@nozvi.com", role="admin"))
                await cdb.commit()

            ok1 = await job_tracker.record_job_run_milestone(
                task_id=task_a,
                user_id=user_a,
                video_name="Movie_A.mp4",
                folder_name="Movie_A",
                duration_sec=120.5,
                pipeline_steps=["srt", "translate", "tts", "render"],
                current_stage="srt",
                status="running",
                progress_pct=15,
                session_factory=cloud_factory,
            )
            assert ok1 is True

            ok2 = await job_tracker.record_job_run_milestone(
                task_id=task_a,
                user_id=user_a,
                video_name="Movie_A.mp4",
                market_codes=["KR"],
                current_stage="tts",
                status="running",
                progress_pct=60,
                delta_cost_usd=0.0125,
                session_factory=cloud_factory,
            )
            assert ok2 is True

            ok3 = await job_tracker.record_job_run_milestone(
                task_id=task_a,
                user_id=user_a,
                video_name="Movie_A.mp4",
                market_codes=["PH"],
                current_stage="completed",
                status="completed",
                progress_pct=100,
                delta_cost_usd=0.0075,
                session_factory=cloud_factory,
            )
            assert ok3 is True

            await job_tracker.record_job_run_milestone(
                task_id=task_b,
                user_id=user_b,
                video_name="Movie_B.mp4",
                current_stage="srt",
                status="failed",
                error_message="Network timeout",
                session_factory=cloud_factory,
            )

            async with cloud_factory() as cdb:
                member_items, member_total = await job_tracker.list_job_runs(
                    cdb, user_id=user_a, is_admin=False
                )
                assert member_total == 1
                item = member_items[0]
                assert item["videoName"] == "Movie_A.mp4"
                assert item["actorEmail"] == "alice@nozvi.com"
                assert item["marketCodes"] == ["KR", "PH"]
                assert item["status"] == "completed"
                assert item["progressPct"] == 100
                assert abs(item["costUsd"] - 0.02) < 1e-6
                assert item["finishedAt"] is not None

                admin_items, admin_total = await job_tracker.list_job_runs(
                    cdb, user_id=user_b, is_admin=True
                )
                assert admin_total == 2
                failed_items, failed_total = await job_tracker.list_job_runs(
                    cdb, user_id=user_b, is_admin=True, status="failed"
                )
                assert failed_total == 1
                assert failed_items[0]["errorMessage"] == "Network timeout"
        finally:
            await cloud_engine.dispose()

    asyncio.run(_run())


def test_local_sse_bridge_token_and_broadcast(monkeypatch):
    """Verify internal SSE push validates token and dispatches to local machine subscribers."""
    monkeypatch.setattr(config_module.settings, "LOCAL_STATE_MODE", "sqlite")
    monkeypatch.setattr(config_module.settings, "LOCAL_SSE_PUSH_TOKEN", "test-bridge-secret")

    app = FastAPI()
    app.include_router(internal_router, prefix="/api/v1/internal")

    user_a = uuid4()
    user_b = uuid4()

    async def _subscribe_both():
        qa = await sse_hub.notification_hub.subscribe(user_a, is_admin=False)
        qb = await sse_hub.notification_hub.subscribe(user_b, is_admin=False)
        return qa, qb

    async def _unsubscribe_both(qa, qb):
        await sse_hub.notification_hub.unsubscribe(user_a, qa)
        await sse_hub.notification_hub.unsubscribe(user_b, qb)

    qa, qb = asyncio.run(_subscribe_both())
    try:
        client = TestClient(app, client=("127.0.0.1", 50000))
        payload = {
            "event": "task_update",
            "type": "task_update",
            "userId": str(user_a),
            "taskId": str(uuid4()),
            "status": "completed",
            "progressPct": 100,
        }
        bad = client.post(
            "/api/v1/internal/sse-push",
            json=payload,
            headers={"X-Nozvi-Internal-Token": "wrong"},
        )
        assert bad.status_code == 401

        ok = client.post(
            "/api/v1/internal/sse-push",
            json=payload,
            headers={"X-Nozvi-Internal-Token": "test-bridge-secret"},
        )
        assert ok.status_code == 200
        assert ok.json()["ok"] is True

        # Both users on the same local machine receive task_update
        evt_a = qa.get_nowait()
        evt_b = qb.get_nowait()
        assert evt_a["taskId"] == payload["taskId"]
        assert evt_b["taskId"] == payload["taskId"]
    finally:
        asyncio.run(_unsubscribe_both(qa, qb))
