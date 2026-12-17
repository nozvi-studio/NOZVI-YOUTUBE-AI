import asyncio
from datetime import datetime, timezone
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import get_db
from backend.app.core.local_db import get_local_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.shared.sse_hub import NotificationHub
from backend.tests.support.fakes import FakeAsyncSession, use_legacy_postgres_state_mode


@pytest.fixture(autouse=True)
def _legacy_postgres_state_mode(monkeypatch):
    use_legacy_postgres_state_mode(monkeypatch)


def _make_profile(email: str = "editor@nozvi.studio") -> Profile:
    return Profile(
        id=uuid4(),
        email=email,
        full_name="Nguyen Minh Anh",
        role="admin",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_sse_endpoint_requires_bearer_auth_401_and_sets_no_buffering_headers():
    client = TestClient(app)
    unauth = client.get("/api/v1/transvoice/events")
    assert unauth.status_code == 401

    profile = _make_profile()
    now = datetime.now(timezone.utc)
    batch = DubBatch(
        id=uuid4(),
        user_id=profile.id,
        total_files=1,
        output_mode="batch_root",
        default_output_folder_id="1RootOutputFolder0001",
        status="queued",
        created_at=now,
        updated_at=now,
    )
    task = DubTask(
        id=uuid4(),
        batch_id=batch.id,
        user_id=profile.id,
        file_name="Stream_Test.mp4",
        file_size=1024,
        source_type="gdrive",
        source_drive_file_id="1StreamDriveFile0001",
        target_output_folder_id="1RootOutputFolder0001",
        create_video_subfolder=True,
        status="queued",
        progress_pct=0,
        attempts=0,
        max_attempts=3,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    fake_db = FakeAsyncSession(batches=[batch], tasks=[task])

    async def _override_profile():
        return profile

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_current_profile] = _override_profile
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_local_db] = _override_db
    try:
        with client.stream("GET", "/api/v1/transvoice/events") as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            assert "no-cache" in resp.headers.get("cache-control", "")
            assert resp.headers.get("x-accel-buffering") == "no"
    finally:
        app.dependency_overrides.clear()


def test_sse_subscribes_before_snapshot_and_isolates_events_by_user_id():
    hub = NotificationHub()
    user_a = uuid4()
    user_b = uuid4()

    async def _scenario():
        queue_a = await hub.subscribe(user_a, maxsize=10)
        queue_b = await hub.subscribe(user_b, maxsize=10)
        try:
            hub.dispatch_raw_payload(
                json.dumps(
                    {
                        "userId": str(user_a),
                        "event": "task_update",
                        "taskId": str(uuid4()),
                        "status": "transcribing",
                        "progressPct": 50,
                    }
                )
            )
            item_a = queue_a.get_nowait()
            assert item_a["status"] == "transcribing"
            assert queue_b.empty()
        finally:
            await hub.unsubscribe(user_a, queue_a)
            await hub.unsubscribe(user_b, queue_b)

    asyncio.run(_scenario())


def test_sse_hub_handles_slow_consumer_queue_full_with_resync_signal():
    hub = NotificationHub()
    user_a = uuid4()

    async def _scenario():
        queue_a = await hub.subscribe(user_a, maxsize=1)
        try:
            for pct in (10, 20, 30):
                hub.dispatch_raw_payload(
                    json.dumps(
                        {
                            "userId": str(user_a),
                            "event": "task_update",
                            "taskId": str(uuid4()),
                            "status": "transcribing",
                            "progressPct": pct,
                        }
                    )
                )
            items = []
            while not queue_a.empty():
                items.append(queue_a.get_nowait())
            assert any(item.get("event") == "resync_required" for item in items)
        finally:
            await hub.unsubscribe(user_a, queue_a)

    asyncio.run(_scenario())
