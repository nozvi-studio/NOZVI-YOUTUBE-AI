"""Tests for the 3-stem GPU sidecar (scripts/audio_sep3_server.py) and its chunking helpers."""

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from scripts import sep3_chunking as ch

PCM16_STEP = 1.0 / 32768.0


def _join(tmp_path: Path, blocks: list[np.ndarray], overlap: int, sr: int = 100) -> np.ndarray:
    out = tmp_path / "joined.wav"
    joiner = ch.OverlapJoiner(out, sample_rate=sr, channels=blocks[0].shape[1], overlap=overlap)
    for block in blocks:
        joiner.push(block)
    joiner.close()
    data, _ = sf.read(str(out), dtype="float32", always_2d=True)
    return data


def test_plan_chunks_covers_source_with_overlap():
    chunks = ch.plan_chunks(n_samples=2500, sample_rate=100, chunk_sec=10, overlap_sec=1)
    assert chunks[0] == (0, 1000)
    assert chunks[-1][1] == 2500
    for (_a0, a1), (b0, _b1) in zip(chunks, chunks[1:]):
        assert a1 - b0 == 100


def test_plan_chunks_short_source_is_one_chunk():
    assert ch.plan_chunks(150, 100, chunk_sec=10, overlap_sec=2) == [(0, 150)]


def test_plan_chunks_tiny_tail_is_merged():
    # After (900, 1900) only 50 new samples remain (< overlap): extend that chunk, no 150-sample chunk.
    assert ch.plan_chunks(n_samples=1950, sample_rate=100, chunk_sec=10, overlap_sec=1) == [(0, 1000), (900, 1950)]


def test_overlap_joiner_preserves_length_and_constant_signal(tmp_path):
    n = 2500
    signal = np.full((n, 2), 0.5, dtype=np.float32)
    blocks = [signal[a:b] for a, b in ch.plan_chunks(n, 100, chunk_sec=10, overlap_sec=1)]
    data = _join(tmp_path, blocks, overlap=100)
    assert data.shape == (n, 2)
    assert np.allclose(data, 0.5, atol=PCM16_STEP)


def test_overlap_joiner_crossfades_linearly(tmp_path):
    a = np.ones((1000, 2), dtype=np.float32) * 0.5
    b = np.zeros((1000, 2), dtype=np.float32)
    data = _join(tmp_path, [a, b], overlap=100)
    assert data.shape == (1900, 2)
    assert np.allclose(data[:900], 0.5, atol=PCM16_STEP)
    assert np.allclose(data[1000:], 0.0, atol=PCM16_STEP)
    fade = data[900:1000, 0]
    assert np.all(np.diff(fade) <= PCM16_STEP)
    assert fade[0] == pytest.approx(0.5 * (1 - 0.5 / 100), abs=2 * PCM16_STEP)
    assert fade[-1] == pytest.approx(0.5 * (0.5 / 100), abs=2 * PCM16_STEP)


# ---------------------------------------------------------------------------
# Sidecar separation pipeline
# ---------------------------------------------------------------------------

import subprocess  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin, resolve_ffprobe_bin  # noqa: E402
import scripts.audio_sep3_server as srv  # noqa: E402


@pytest.fixture(autouse=True)
def _sidecar_ffmpeg(monkeypatch):
    monkeypatch.setattr(srv, "FFMPEG_BIN", resolve_ffmpeg_bin())


def make_tone_video(tmp_path: Path, seconds: float) -> Path:
    out = tmp_path / f"tone_{seconds}.mp4"
    subprocess.run(
        [resolve_ffmpeg_bin(), "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", f"sine=frequency=440:duration={seconds}", "-ac", "2", "-c:a", "aac", str(out)],
        check=True,
    )
    return out


def probe_duration(path: Path) -> float:
    res = subprocess.run(
        [resolve_ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(res.stdout.strip())


class FakeRemover:
    """Stands in for the AI vocal remover: returns the chunk as both instrumental and vocals."""

    def split(self, chunk_wav: Path, work_dir: Path) -> tuple[Path, Path | None]:
        return chunk_wav, chunk_wav


def test_separate_requires_ai_when_no_remover(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "ai_status", lambda: (False, "audio_separator not installed"))
    with pytest.raises(srv.AiUnavailable):
        srv._separate_video_to_3stem(make_tone_video(tmp_path, 3), tmp_path / "m.m4a", tmp_path / "s.m4a")


def test_separate_in_chunks_keeps_duration(tmp_path):
    src = make_tone_video(tmp_path, 25)
    music, sfx, dialogue = tmp_path / "m.m4a", tmp_path / "s.m4a", tmp_path / "d.m4a"
    calls: list[tuple[int, int]] = []
    result = srv._separate_video_to_3stem(
        src, music, sfx, dialogue, remover=FakeRemover(),
        on_chunk=lambda done, total: calls.append((done, total)), chunk_sec=10, overlap_sec=1,
    )
    assert result["chunks"] == 3 and calls[-1] == (3, 3)
    assert calls[0] == (0, 3)  # total is reported before the first (slow) chunk finishes
    assert result["dialogue"] is True
    for stem in (music, sfx, dialogue):
        assert abs(probe_duration(stem) - 25.0) < 0.1


def test_separate_stops_between_chunks_when_cancelled(tmp_path):
    src = make_tone_video(tmp_path, 25)
    with pytest.raises(srv.JobCancelled):
        srv._separate_video_to_3stem(
            src, tmp_path / "m.m4a", tmp_path / "s.m4a", remover=FakeRemover(),
            should_cancel=lambda: True, chunk_sec=10, overlap_sec=1,
        )


def test_deep_clean_without_panns_files_still_produces_stems(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "_has_panns", lambda: True)
    monkeypatch.setattr(srv, "ensure_panns_files", lambda: None)
    music = tmp_path / "m.m4a"
    result = srv._separate_video_to_3stem(
        make_tone_video(tmp_path, 12), music, tmp_path / "s.m4a", remover=FakeRemover(),
        deep_clean=True, chunk_sec=10, overlap_sec=1,
    )
    assert result["cleanup"]["speechGate"] is False
    assert music.is_file() and music.stat().st_size > 1024


def test_health_reports_ai_readiness(monkeypatch):
    monkeypatch.setattr(srv, "ai_status", lambda: (False, "torch has no CUDA"))
    body = TestClient(srv.app).get("/health").json()
    assert body["aiReady"] is False
    assert body["aiReason"] == "torch has no CUDA"
    assert "stemModel" not in body


# ---------------------------------------------------------------------------
# Background job API
# ---------------------------------------------------------------------------

import threading  # noqa: E402
import time  # noqa: E402


@pytest.fixture
def jobs_client(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "JOBS", srv.JobManager())
    monkeypatch.setattr(srv, "ai_status", lambda: (True, ""))
    src = tmp_path / "src.mp4"
    src.write_bytes(b"\0" * 2048)
    body = {"videoPath": str(src), "musicOutputPath": str(tmp_path / "m.m4a"), "sfxOutputPath": str(tmp_path / "s.m4a")}
    return TestClient(srv.app), body


def _wait_state(client: TestClient, job_id: str, states: set[str], timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/jobs/{job_id}").json()
        if job["state"] in states:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never reached {states}: {job}")


def _fake_separation(release: threading.Event | None = None):
    def fake(video_path, music_out, sfx_out, dialogue_out=None, *, deep_clean=False, on_chunk=None,
             should_cancel=None, **_kw):
        for done in (1, 2):
            if release is not None:
                while not release.wait(0.01):
                    if should_cancel is not None and should_cancel():
                        raise srv.JobCancelled("cancelled")
            on_chunk(done, 2)
        return {"engine": "fake", "dialogue": False, "cleanup": {}, "chunks": 2}
    return fake


def test_job_runs_and_reports_result(monkeypatch, jobs_client):
    client, body = jobs_client
    monkeypatch.setattr(srv, "_separate_video_to_3stem", _fake_separation())
    resp = client.post("/jobs", json=body)
    assert resp.status_code == 202
    job = _wait_state(client, resp.json()["jobId"], {"done", "failed"})
    assert job["state"] == "done"
    assert job["progress"] == 100 and job["chunksDone"] == 2 and job["chunksTotal"] == 2
    assert job["result"]["engine"] == "fake" and job["result"]["chunks"] == 2


def test_second_job_waits_for_first(monkeypatch, jobs_client):
    client, body = jobs_client
    release = threading.Event()
    monkeypatch.setattr(srv, "_separate_video_to_3stem", _fake_separation(release))
    first = client.post("/jobs", json=body).json()["jobId"]
    _wait_state(client, first, {"running"})
    second = client.post("/jobs", json=body).json()["jobId"]
    time.sleep(0.1)
    assert client.get(f"/jobs/{second}").json()["state"] == "queued"
    release.set()
    assert _wait_state(client, first, {"done", "failed"})["state"] == "done"
    assert _wait_state(client, second, {"done", "failed"})["state"] == "done"


def test_cancel_marks_job_cancelled(monkeypatch, jobs_client):
    client, body = jobs_client
    monkeypatch.setattr(srv, "_separate_video_to_3stem", _fake_separation(threading.Event()))
    job_id = client.post("/jobs", json=body).json()["jobId"]
    _wait_state(client, job_id, {"running"})
    assert client.delete(f"/jobs/{job_id}").status_code == 202
    assert _wait_state(client, job_id, {"cancelled", "done", "failed"})["state"] == "cancelled"


def test_job_rejected_when_ai_missing(monkeypatch, jobs_client):
    client, body = jobs_client
    monkeypatch.setattr(srv, "ai_status", lambda: (False, "torch has no CUDA"))
    resp = client.post("/jobs", json=body)
    assert resp.status_code == 503
    assert resp.json()["detail"] == {"code": "ai_unavailable", "reason": "torch has no CUDA"}


def test_unknown_job_is_404(jobs_client):
    client, _body = jobs_client
    assert client.get("/jobs/nope").status_code == 404
    assert client.delete("/jobs/nope").status_code == 404


# ---------------------------------------------------------------------------
# Review fixes: phases and stale temp cleanup
# ---------------------------------------------------------------------------


def test_separate_reports_phases_before_chunks(tmp_path):
    phases: list[str] = []
    srv._separate_video_to_3stem(
        make_tone_video(tmp_path, 12), tmp_path / "m.m4a", tmp_path / "s.m4a", remover=FakeRemover(),
        on_phase=phases.append, chunk_sec=10, overlap_sec=1,
    )
    assert phases[0] == "extracting" and phases[-1] == "encoding"
    assert "chunk" in phases


def test_job_snapshot_exposes_phase(monkeypatch, jobs_client):
    client, body = jobs_client

    def fake(video_path, music_out, sfx_out, dialogue_out=None, *, on_phase=None, on_chunk=None, **_kw):
        on_phase("loading_model")
        on_chunk(1, 1)
        return {"engine": "fake", "dialogue": False, "cleanup": {}, "chunks": 1}

    monkeypatch.setattr(srv, "_separate_video_to_3stem", fake)
    job = _wait_state(client, client.post("/jobs", json=body).json()["jobId"], {"done", "failed"})
    assert job["state"] == "done" and job["phase"] == "loading_model"


def test_cleanup_removes_orphan_temp_dirs_but_not_live_ones(tmp_path):
    orphan = tmp_path / "nozvi_sep3_orphan"
    orphan.mkdir()
    (orphan / srv.LOCK_NAME).write_text("")
    (orphan / "source.wav").write_bytes(b"\0" * 1024)
    live = tmp_path / "nozvi_sep3_live"
    live.mkdir()
    unrelated = tmp_path / "other_dir"
    unrelated.mkdir()
    with (live / srv.LOCK_NAME).open("w"):
        removed = srv.cleanup_orphan_temp_dirs(tmp_path)
    assert removed == 1
    assert not orphan.exists() and live.exists() and unrelated.exists()


# --- Model prefetch used by setup/install.ps1 -Sep3 ------------------------------------------


def test_prefetch_loads_roformer_and_panns(tmp_path):
    seen = []
    errors = srv.prefetch_models(
        remover_factory=lambda d, name, out: seen.append((name, out.is_dir())),
        panns=lambda: tmp_path / "ckpt",
        has_panns=lambda: True,
    )
    assert errors == []
    assert seen == [(srv.ROFORMER_MODEL, True)]


def test_prefetch_reports_panns_failure():
    errors = srv.prefetch_models(remover_factory=lambda *a: None, panns=lambda: None, has_panns=lambda: True)
    assert len(errors) == 1
    assert "PANNs" in errors[0]


def test_prefetch_skips_panns_when_not_installed():
    def never():
        raise AssertionError("panns must not be fetched")

    assert srv.prefetch_models(remover_factory=lambda *a: None, panns=never, has_panns=lambda: False) == []


def test_prefetch_reports_roformer_failure():
    def broken(*args):
        raise RuntimeError("x")

    errors = srv.prefetch_models(remover_factory=broken, panns=lambda: Path("ok"), has_panns=lambda: True)
    assert len(errors) == 1
    assert "RoFormer" in errors[0]
