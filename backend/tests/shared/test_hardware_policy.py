from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.shared import hardware_policy, machine_settings


def test_resolve_hardware_limits_scales_across_modes() -> None:
    max_limits = hardware_policy.resolve_hardware_limits(
        "max",
        cpu_cores=12,
        ram_gib=32.0,
        base_max_jobs=2,
        base_max_render_jobs=2,
        worker_processes=1,
    )
    balanced_limits = hardware_policy.resolve_hardware_limits(
        "balanced",
        cpu_cores=12,
        ram_gib=32.0,
        base_max_jobs=2,
        base_max_render_jobs=2,
        worker_processes=1,
    )
    light_limits = hardware_policy.resolve_hardware_limits(
        "light",
        cpu_cores=12,
        ram_gib=32.0,
        base_max_jobs=2,
        base_max_render_jobs=2,
        worker_processes=1,
    )

    assert max_limits.mode == "max"
    assert max_limits.max_concurrent_media_jobs == 4
    assert max_limits.max_concurrent_render_jobs == 2
    # Since the 4-lane resource scheduler, "max" caps FFmpeg/Whisper threads (cores // 3,
    # ~75% of cores) instead of letting them claim every core.
    assert max_limits.ffmpeg_threads == 4
    assert max_limits.whisper_cpu_threads == 9
    assert max_limits.process_priority == "normal"

    assert balanced_limits.mode == "balanced"
    assert balanced_limits.max_concurrent_media_jobs == 2
    assert balanced_limits.max_concurrent_render_jobs == 2
    assert balanced_limits.ffmpeg_threads == 3
    assert balanced_limits.whisper_cpu_threads == 6
    assert balanced_limits.process_priority == "below_normal"

    assert light_limits.mode == "light"
    assert light_limits.max_concurrent_media_jobs == 1
    assert light_limits.max_concurrent_render_jobs == 1
    assert light_limits.ffmpeg_threads == 2
    assert light_limits.whisper_cpu_threads == 3
    assert light_limits.asr_chunk_concurrency == 1
    assert light_limits.diarization_threads == 1
    assert light_limits.process_priority == "idle"


def test_resolve_hardware_limits_scales_for_multi_worker_and_render() -> None:
    max_limits = hardware_policy.resolve_hardware_limits(
        "max",
        cpu_cores=20,
        ram_gib=16.0,
        base_max_jobs=2,
        base_max_render_jobs=4,
        worker_processes=4,
    )
    balanced_limits = hardware_policy.resolve_hardware_limits(
        "balanced",
        cpu_cores=20,
        ram_gib=16.0,
        base_max_jobs=2,
        base_max_render_jobs=4,
        worker_processes=4,
    )
    light_limits = hardware_policy.resolve_hardware_limits(
        "light",
        cpu_cores=20,
        ram_gib=16.0,
        base_max_jobs=2,
        base_max_render_jobs=4,
        worker_processes=4,
    )

    assert max_limits.worker_processes == 4
    assert max_limits.max_concurrent_media_jobs == 4
    assert max_limits.max_concurrent_render_jobs == 4
    assert max_limits.ffmpeg_threads == 2
    assert max_limits.whisper_cpu_threads == 5

    assert balanced_limits.worker_processes == 4
    assert balanced_limits.max_concurrent_media_jobs == 2
    assert balanced_limits.max_concurrent_render_jobs == 2
    assert balanced_limits.ffmpeg_threads == 2
    assert balanced_limits.whisper_cpu_threads == 2

    assert light_limits.worker_processes == 4
    assert light_limits.max_concurrent_media_jobs == 1
    assert light_limits.max_concurrent_render_jobs == 1
    assert light_limits.ffmpeg_threads == 1
    assert light_limits.whisper_cpu_threads == 1


def test_ffmpeg_thread_args_and_invalid_mode_fallback() -> None:
    assert hardware_policy.normalize_hardware_mode("invalid") == "balanced"
    assert hardware_policy.ffmpeg_thread_args(0) == []
    assert hardware_policy.ffmpeg_thread_args(3) == ["-threads", "3"]


def test_hardware_settings_api_get_and_put(tmp_path, monkeypatch) -> None:
    # The mode is stored on this machine, not on the shared profile row.
    monkeypatch.setattr(machine_settings.settings, "MEDIA_DATA_DIR", str(tmp_path))
    fake_profile = SimpleNamespace(
        id=uuid4(),
        email="owner@nozvi.local",
        full_name="Owner",
        role="admin",
        is_active=True,
        asr_provider="faster_whisper",
        hardware_mode="balanced",
    )
    commits = {"count": 0}

    class FakeDb:
        async def commit(self) -> None:
            commits["count"] += 1

    async def _fake_db():
        yield FakeDb()

    app.dependency_overrides[get_current_profile] = lambda: fake_profile
    app.dependency_overrides[get_db] = _fake_db
    try:
        client = TestClient(app)
        resp_get = client.get("/api/v1/auth/me/hardware")
        assert resp_get.status_code == 200
        body = resp_get.json()
        assert body["mode"] == "balanced"
        assert body["effectiveLimits"]["processPriority"] == "below_normal"

        resp_put = client.put("/api/v1/auth/me/hardware", json={"mode": "light"})
        assert resp_put.status_code == 200
        updated = resp_put.json()
        assert updated["mode"] == "light"
        assert updated["effectiveLimits"]["maxConcurrentMediaJobs"] == 1
        assert updated["effectiveLimits"]["processPriority"] == "idle"
        assert updated["effectiveLimits"]["gpuRestPercent"] == 50
        assert updated["effectiveLimits"]["gpuBatchesInFlight"] == 1
        assert updated["effectiveLimits"]["omnivoiceBatchSize"] >= 1
        assert machine_settings.load_hardware_mode() == "light"
        assert client.get("/api/v1/auth/me/hardware").json()["mode"] == "light"
        assert fake_profile.hardware_mode == "balanced"
        assert commits["count"] == 0

        resp_bad = client.put("/api/v1/auth/me/hardware", json={"mode": "turbo"})
        assert resp_bad.status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("mode", "rest", "batch", "in_flight"),
    [("max", 0.0, 32, 3), ("balanced", 0.25, 32, 1), ("light", 1.0, 6, 1)],
)
def test_gpu_limits_per_mode(monkeypatch, mode, rest, batch, in_flight) -> None:
    monkeypatch.setattr(hardware_policy.settings, "OMNIVOICE_BATCH_SIZE", 32)
    limits = hardware_policy.resolve_hardware_limits(mode, cpu_cores=16, ram_gib=32.0)
    assert (limits.gpu_rest_ratio, limits.omnivoice_batch_size, limits.gpu_batches_in_flight) == (rest, batch, in_flight)


def test_light_batch_never_exceeds_configured(monkeypatch) -> None:
    monkeypatch.setattr(hardware_policy.settings, "OMNIVOICE_BATCH_SIZE", 4)
    assert hardware_policy.resolve_hardware_limits("light", cpu_cores=16, ram_gib=32.0).omnivoice_batch_size == 4
