"""Unit tests for Step 4 vocal separation (STFT/iSTFT, cache) and FFmpeg video renderer."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from backend.app.schemas.transvoice import _normalize_pipeline_steps
from backend.app.modules.render import render_encoders
from backend.app.modules.render import render_ffmpeg
from backend.app.modules.render import render_job_queue
from backend.app.modules.render import render_subtitles
from backend.app.modules.render import video_renderer
from backend.app.modules.render import vocal_separator


def test_stft_istft_mdx_roundtrip_reconstructs_signal():
    """Pure NumPy STFT -> iSTFT must accurately reconstruct a stereo waveform."""
    rng = np.random.default_rng(42)
    t = np.arange(vocal_separator.CHUNK_SAMPLES, dtype=np.float32) / vocal_separator.SAMPLE_RATE
    left = 0.5 * np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
    right = 0.4 * np.cos(2.0 * np.pi * 880.0 * t).astype(np.float32)
    stereo = np.stack([left, right], axis=0)

    spec = vocal_separator.stft_mdx(stereo)
    assert spec.shape == (1, 4, vocal_separator.DIM_F, vocal_separator.DIM_T)
    assert spec.dtype == np.float32

    reconstructed = vocal_separator.istft_mdx(spec)
    assert reconstructed.shape == stereo.shape
    # Interior region (excluding reflect boundary) should match very closely
    margin = vocal_separator.N_FFT
    max_err = float(np.max(np.abs(stereo[:, margin:-margin] - reconstructed[:, margin:-margin])))
    assert max_err < 1e-3, f"STFT/iSTFT reconstruction error too high: {max_err}"
    _ = rng


def test_instrumental_cache_path_and_detection(tmp_path: Path):
    """Instrumental track path lives inside data/<video_stem>/<video_stem>.instrumental.m4a."""
    inst_path = vocal_separator.resolve_instrumental_path(
        "TT062415.mp4",
        None,
        data_dir=tmp_path,
    )
    assert inst_path == (tmp_path / "TT062415" / "TT062415.instrumental.m4a").resolve()
    assert not vocal_separator.has_cached_instrumental("TT062415.mp4", None, data_dir=tmp_path)

    inst_path.parent.mkdir(parents=True, exist_ok=True)
    inst_path.write_bytes(b"\x00" * 8192)
    assert vocal_separator.has_cached_instrumental("TT062415.mp4", None, data_dir=tmp_path)


def test_render_output_path_by_market(tmp_path: Path):
    """Rendered output video is saved alongside original video with .<MARKET_CODE>.mp4 suffix."""
    task = SimpleNamespace(
        id=uuid4(),
        file_name="TT062415.mp4",
        resolved_output_folder_id=None,
    )
    market_ph = SimpleNamespace(id=uuid4(), code="ph")
    market_id = SimpleNamespace(id=uuid4(), code="ID")

    out_ph = video_renderer.resolve_render_output_path(task, market_ph, data_dir=tmp_path)
    out_id = video_renderer.resolve_render_output_path(task, market_id, data_dir=tmp_path)

    assert out_ph == (tmp_path / "TT062415" / "TT062415.PH.mp4").resolve()
    assert out_id == (tmp_path / "TT062415" / "TT062415.ID.mp4").resolve()


def test_build_remux_command_uses_stream_copy_and_amix(tmp_path: Path):
    """FFmpeg remux command must use `-c:v copy`, mix voice + instrumental, and encode AAC 192k."""
    cmd = render_ffmpeg.build_remux_command(
        tmp_path / "src.mp4",
        tmp_path / "dub.mp3",
        tmp_path / "inst.m4a",
        tmp_path / "out.mp4",
        voice_volume=1.0,
        bg_volume=0.75,
        ffmpeg_threads=4,
    )
    assert "-c:v" in cmd
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert "-c:a" in cmd
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert "-threads" in cmd
    assert cmd[cmd.index("-threads") + 1] == "4"
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=1.00[voice]" in fc
    assert "volume=0.75[bg]" in fc
    assert "amix=inputs=2" in fc
    assert "alimiter=limit=0.95" in fc


def test_pipeline_steps_render_cascades_all_prerequisites():
    """Selecting `tts` or `render` cascades `srt -> translate -> tts -> render`."""
    assert _normalize_pipeline_steps(["render"]) == ["srt", "translate", "tts", "render"]
    assert _normalize_pipeline_steps(["tts"]) == ["srt", "translate", "tts", "render"]
    assert _normalize_pipeline_steps(["translate"]) == ["srt", "translate"]
    assert _normalize_pipeline_steps(["srt"]) == ["srt"]


@pytest.mark.asyncio
async def test_enqueue_render_if_enabled_respects_pipeline_steps(monkeypatch):
    """Auto-chaining from Step 3 to Step 4 enqueues when `tts` or `render` is in task.pipeline_steps."""
    task_id = uuid4()
    market_id = uuid4()
    called = []

    async def fake_enqueue(db, *, task, market, force=False):
        called.append((task.id, market.id))
        return SimpleNamespace(state="queued")

    monkeypatch.setattr(render_job_queue, "enqueue_render_job", fake_enqueue)

    class FakeDB:
        def __init__(self, steps):
            self._task = SimpleNamespace(id=task_id, pipeline_steps=steps)
            self._market = SimpleNamespace(id=market_id, code="PH")

        async def get(self, model, key):
            if model.__name__ == "DubTask":
                return self._task
            if model.__name__ == "Market":
                return self._market
            return None

    # Translate only (TTS not enabled) -> returns False, does not enqueue
    enqueued_off = await video_renderer.enqueue_render_if_enabled(
        FakeDB(["srt", "translate"]),
        task_id=task_id,
        market_id=market_id,
    )
    assert enqueued_off is False
    assert called == []

    # Legacy TTS row without explicit "render" -> returns True, enqueues
    enqueued_tts = await video_renderer.enqueue_render_if_enabled(
        FakeDB(["srt", "translate", "tts"]),
        task_id=task_id,
        market_id=market_id,
    )
    assert enqueued_tts is True
    assert called == [(task_id, market_id)]

    # Explicit render -> returns True, enqueues
    enqueued_on = await video_renderer.enqueue_render_if_enabled(
        FakeDB(["srt", "translate", "tts", "render"]),
        task_id=task_id,
        market_id=market_id,
    )
    assert enqueued_on is True
    assert called == [(task_id, market_id), (task_id, market_id)]


def test_update_task_never_resets_ready_narration_source_guard():
    """Guard: transvoice_service.update_task must exclude 'ready' from TTS reset and enqueue render."""
    src = Path("backend/app/modules/pipeline/transvoice_service.py").read_text(encoding="utf-8")
    assert 'existing_narration.state not in ("preparing", "queued", "running", "ready")' in src
    assert 'if "render" in new_steps:' in src
    assert "video_renderer.enqueue_render_job(" in src


@pytest.mark.asyncio
async def test_update_job_progress_ignores_late_mixing_after_ready(monkeypatch):
    """Late async mixing/separating progress callbacks must never overwrite a ready render job."""
    task_id = uuid4()
    market_id = uuid4()
    user_id = uuid4()
    fake_job = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="ready",
        progress_pct=100,
        stage="done",
        output_path="out.mp4",
        file_size=12345,
        message=None,
        updated_at=None,
    )

    class FakeDB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, model, key):
            return fake_job

        async def commit(self):
            raise AssertionError("Should not commit when ignoring stale progress")

    monkeypatch.setattr(render_job_queue, "AsyncSessionLocal", lambda: FakeDB())
    await render_job_queue._update_job_progress(
        task_id,
        market_id,
        user_id,
        state="mixing",
        progress_pct=99,
        stage="mixing",
    )
    assert fake_job.state == "ready"
    assert fake_job.progress_pct == 100


@pytest.mark.asyncio
async def test_update_job_progress_fences_stale_worker_id(monkeypatch) -> None:
    task_id = uuid4()
    market_id = uuid4()
    user_id = uuid4()
    owner_worker = uuid4()
    stale_worker = uuid4()

    fake_job = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="mixing",
        progress_pct=80,
        stage="mixing",
        output_path=None,
        file_size=None,
        message=None,
        locked_by=owner_worker,
        locked_at=None,
        updated_at=None,
    )

    class FakeDB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, model, key):
            return fake_job

        async def commit(self):
            raise AssertionError("Stale worker must not commit updates")

    monkeypatch.setattr(render_job_queue, "AsyncSessionLocal", lambda: FakeDB())
    await render_job_queue._update_job_progress(
        task_id,
        market_id,
        user_id,
        state="mixing",
        progress_pct=95,
        stage="mixing",
        worker_id=stale_worker,
    )
    assert fake_job.progress_pct == 80
    assert fake_job.locked_by == owner_worker


def test_process_file_lock_serializes_concurrent_threads(tmp_path: Path) -> None:
    import threading
    import time
    from backend.app.core.file_lock import process_file_lock

    lock_path = tmp_path / "gpu.lock"
    events: list[str] = []

    def _worker(tag: str) -> None:
        with process_file_lock(lock_path, timeout_sec=5.0):
            events.append(f"enter-{tag}")
            time.sleep(0.05)
            events.append(f"exit-{tag}")

    t1 = threading.Thread(target=_worker, args=("A",))
    t2 = threading.Thread(target=_worker, args=("B",))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert len(events) == 4
    # Must never interleave enter-A, enter-B
    assert events in (
        ["enter-A", "exit-A", "enter-B", "exit-B"],
        ["enter-B", "exit-B", "enter-A", "exit-A"],
    )


def test_build_remux_command_blur_subtitle_overlay_and_ass_generation(tmp_path: Path) -> None:
    """When subtitle_ass_path + blur mode are passed, FFmpeg builds crop+boxblur+overlay+ass + libx264."""
    ass_path = render_subtitles.write_ass_subtitle_file(
        [(500, 2400, "Xin chào\nthế giới"), (3000, 5200, "Câu thứ hai")],
        tmp_path / "sample.VI.ass",
        video_width=1080,
        video_height=1920,
        subtitle_config={"enabled": True, "maskMode": "blur", "marginBottomPct": 6, "maskHeightPct": 14},
    )
    ass_text = ass_path.read_text(encoding="utf-8-sig")
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text
    assert r"Dialogue: 0,0:00:00.50,0:00:02.40,Default,,0,0,0,,Xin chào\Nthế giới" in ass_text

    cmd = render_ffmpeg.build_remux_command(
        tmp_path / "in.mp4",
        tmp_path / "dub.mp3",
        tmp_path / "inst.m4a",
        tmp_path / "out.mp4",
        subtitle_ass_path=ass_path,
        subtitle_config={"enabled": True, "maskMode": "blur", "marginBottomPct": 6, "maskHeightPct": 14, "blurStrength": 14},
        video_width=1080,
        video_height=1920,
    )
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "[0:v]format=yuv420p,split=2[vbg][vblur_src];" in fc
    assert "crop=1080:" in fc
    assert "scale=270:66:flags=bilinear,avgblur=sizeX=5:sizeY=5,scale=1080:268:flags=bilinear[vblur];" in fc
    assert "[vbg][vblur]overlay=0:" in fc
    assert ":format=yuv420[vmasked];" in fc
    assert "[vmasked]ass='" in fc
    assert "[vout]" in fc
    assert "libx264" in cmd
    assert "yuv420p" in cmd
    assert "copy" not in cmd

    # Low-resolution clamp test (360p with small mask must stay valid and never corrupt chroma)
    cmd_low = render_ffmpeg.build_remux_command(
        tmp_path / "in.mp4",
        tmp_path / "dub.mp3",
        tmp_path / "inst.m4a",
        tmp_path / "out_low.mp4",
        subtitle_ass_path=ass_path,
        subtitle_config={"enabled": True, "maskMode": "blur", "maskHeightPct": 5, "blurStrength": 30},
        video_width=640,
        video_height=360,
    )
    fc_low = cmd_low[cmd_low.index("-filter_complex") + 1]
    assert "scale=160:16:flags=bilinear,avgblur=sizeX=10:sizeY=10,scale=640:18:flags=bilinear[vblur];" in fc_low

    # Box mode uses drawbox + ass
    cmd_box = render_ffmpeg.build_remux_command(
        tmp_path / "in.mp4",
        tmp_path / "dub.mp3",
        tmp_path / "inst.m4a",
        tmp_path / "out_box.mp4",
        subtitle_ass_path=ass_path,
        subtitle_config={"enabled": True, "maskMode": "box"},
        video_width=1280,
        video_height=720,
    )
    fc_box = cmd_box[cmd_box.index("-filter_complex") + 1]
    assert "drawbox=x=0:y=" in fc_box
    assert "color=black@0.82:t=fill" in fc_box
    assert "ass='" in fc_box

    # Disabled subtitle config keeps fast -c:v copy
    cmd_off = render_ffmpeg.build_remux_command(
        tmp_path / "in.mp4",
        tmp_path / "dub.mp3",
        tmp_path / "inst.m4a",
        tmp_path / "out_off.mp4",
        subtitle_ass_path=ass_path,
        subtitle_config={"enabled": False},
    )
    assert "copy" in cmd_off
    assert "libx264" not in cmd_off


@pytest.mark.asyncio
async def test_start_render_job_force_requeues_active_job_and_clears_lease(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from fastapi import HTTPException
    from backend.app.modules.render import router as render_endpoint
    from backend.app.modules.pipeline import batch_state

    task_id, market_id, user_id = uuid4(), uuid4(), uuid4()
    narr = SimpleNamespace(state="ready")
    existing = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="mixing",
        progress_pct=75,
        stage="mixing",
        output_path=None,
        file_size=None,
        message=None,
        subtitle_config=None,
        locked_by=uuid4(),
        locked_at=datetime.now(timezone.utc),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    task = SimpleNamespace(
        id=task_id,
        user_id=user_id,
        file_name="clip.mp4",
        resolved_output_folder_id=None,
    )
    market = SimpleNamespace(id=market_id, code="VN")

    class FakeDb:
        async def get(self, model, _key):
            if model is render_endpoint.Narration:
                return narr
            if model is render_endpoint.RenderJob:
                return existing
            return None

        async def commit(self):
            return None

    fake_db = FakeDb()
    monkeypatch.setattr(batch_state, "emit_render_update", AsyncMock())

    with pytest.raises(HTTPException) as exc_info:
        await render_endpoint.start_render_job(force=False, payload=None, ctx=(fake_db, task, market))
    assert exc_info.value.status_code == 409

    summary = await render_endpoint.start_render_job(force=True, payload=None, ctx=(fake_db, task, market))
    assert summary.state == "queued"
    assert existing.state == "queued"
    assert existing.locked_by is None
    assert existing.locked_at is None
    assert existing.progress_pct == 0


def test_build_remux_command_uses_downscale_blur_and_hardware_encoders(tmp_path: Path) -> None:
    video = tmp_path / "in.mp4"
    dub = tmp_path / "dub.mp3"
    inst = tmp_path / "inst.m4a"
    out = tmp_path / "out.mp4"
    ass = tmp_path / "sub.ass"

    cmd_qsv = render_ffmpeg.build_remux_command(
        video,
        dub,
        inst,
        out,
        subtitle_ass_path=ass,
        subtitle_config={"enabled": True, "maskMode": "blur", "blurStrength": 16},
        video_width=1920,
        video_height=1080,
        video_encoder="h264_qsv",
    )
    assert "h264_qsv" in cmd_qsv
    assert "-global_quality" in cmd_qsv
    assert "nv12" in cmd_qsv
    fc = cmd_qsv[cmd_qsv.index("-filter_complex") + 1]
    assert "scale=480:" in fc
    assert "flags=bilinear" in fc
    assert "avgblur=sizeX=" in fc

    cmd_nvenc = render_ffmpeg.build_remux_command(
        video,
        dub,
        inst,
        out,
        subtitle_ass_path=ass,
        subtitle_config={"enabled": True, "maskMode": "box"},
        video_encoder="h264_nvenc",
    )
    assert "h264_nvenc" in cmd_nvenc
    assert "-cq" in cmd_nvenc
    assert "p3" in cmd_nvenc


@pytest.mark.asyncio
async def test_run_ffmpeg_remux_falls_back_to_libx264_when_hw_encoder_fails(
    tmp_path: Path, monkeypatch
) -> None:
    video = tmp_path / "in.mp4"
    dub = tmp_path / "dub.mp3"
    inst = tmp_path / "inst.m4a"
    out = tmp_path / "out.mp4"
    ass = tmp_path / "sub.ass"
    for p in (video, dub, inst, ass):
        p.write_bytes(b"0" * 2048)

    monkeypatch.setattr(render_ffmpeg, "detect_video_encoder", lambda _pref=None: "h264_qsv")

    seen_attempts: list[tuple[str, bool]] = []

    class FakeStream:
        def __init__(self, payload: bytes = b""):
            self._payload = payload
            self._done = False

        async def readline(self) -> bytes:
            return b""

        async def read(self) -> bytes:
            return self._payload

    class FakeProc:
        def __init__(self, rc: int, err: bytes):
            self.stdout = FakeStream()
            self.stderr = FakeStream(err)
            self._rc = rc

        async def wait(self) -> int:
            return self._rc

        def kill(self) -> None:
            pass

    async def fake_exec(*cmd, **_kwargs):
        enc = cmd[cmd.index("-c:v") + 1]
        has_hwaccel = "-hwaccel" in cmd
        seen_attempts.append((enc, has_hwaccel))
        tmp_out = Path(cmd[-1])
        if enc == "h264_qsv":
            return FakeProc(1, b"QSV init failed")
        tmp_out.write_bytes(b"1" * 4096)
        return FakeProc(0, b"")

    monkeypatch.setattr(render_ffmpeg.asyncio, "create_subprocess_exec", fake_exec)

    res = await render_ffmpeg._run_ffmpeg_remux(
        video,
        dub,
        inst,
        out,
        duration_sec=5.0,
        subtitle_ass_path=ass,
        subtitle_config={"enabled": True, "maskMode": "blur"},
    )
    assert res == out
    assert out.is_file()
    assert seen_attempts == [("h264_qsv", True), ("h264_qsv", False), ("libx264", False)]


def test_video_encoder_amf_args_and_machine_preference_priority(monkeypatch):
    amf_args = render_encoders._video_encoder_args("h264_amf")
    assert "-c:v" in amf_args and "h264_amf" in amf_args
    assert "-qvbr_quality_level" in amf_args

    monkeypatch.setattr(render_encoders.settings, "RENDER_NVENC_PRESET", "p2")
    nvenc_args = render_encoders._video_encoder_args("h264_nvenc")
    assert nvenc_args[nvenc_args.index("-preset") + 1] == "p2"

    monkeypatch.setattr(render_encoders, "_cached_video_encoder", None)
    monkeypatch.setattr(render_encoders.settings, "RENDER_VIDEO_ENCODER", "auto")
    assert render_encoders.detect_video_encoder("h264_amf") == "h264_amf"

    monkeypatch.setattr(render_encoders.settings, "RENDER_VIDEO_ENCODER", "nvenc")
    assert render_encoders.detect_video_encoder("h264_amf") == "h264_nvenc"


def test_vocal_separator_vectorized_istft_and_gpu_batching():
    import numpy as np
    from backend.app.modules.render import vocal_separator

    rng = np.random.default_rng(42)
    chunk_a = rng.uniform(-0.5, 0.5, size=(2, vocal_separator.CHUNK_SAMPLES)).astype(np.float32)
    chunk_b = rng.uniform(-0.5, 0.5, size=(2, vocal_separator.CHUNK_SAMPLES)).astype(np.float32)

    # Round-trip STFT -> vectorized ISTFT should reconstruct interior signal accurately
    spec = vocal_separator.stft_mdx(chunk_a)
    reconstructed = vocal_separator.istft_mdx(spec)
    assert reconstructed.shape == chunk_a.shape
    interior = slice(vocal_separator.CHUNK_MARGIN, -vocal_separator.CHUNK_MARGIN)
    assert np.allclose(reconstructed[:, interior], chunk_a[:, interior], atol=1e-2)

    # Dynamic batching sends both chunks together, in two passes (signal and negated signal)
    batch_shapes = []

    class FakeBatchRunner:
        max_batch_size = 4

        def run_spec(self, spec_in):
            batch_shapes.append(spec_in.shape)
            return spec_in

    out_list = vocal_separator.separate_chunks_batch(FakeBatchRunner(), [chunk_a, chunk_b])
    assert len(out_list) == 2
    assert batch_shapes == [(2, 4, vocal_separator.DIM_F, vocal_separator.DIM_T)] * 2


@pytest.mark.asyncio
async def test_stream_rendered_video_uses_local_db_only_and_supports_download(tmp_path: Path):
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from backend.app.modules.render import router as render_router

    task_id = uuid4()
    market_id = uuid4()
    video_file = tmp_path / "rendered.KR.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    fake_job = SimpleNamespace(
        task_id=task_id,
        market_id=market_id,
        state="ready",
        output_path=str(video_file),
    )
    local_db = SimpleNamespace(get=AsyncMock(return_value=fake_job))
    token = render_router._create_stream_token(task_id, market_id)

    resp = await render_router.stream_rendered_video(
        task_id=task_id,
        market_id=market_id,
        token=token,
        download=False,
        db=local_db,
    )
    assert resp.headers.get("accept-ranges") == "bytes"
    assert "content-disposition" not in {k.lower() for k in resp.headers.keys()}

    dl_resp = await render_router.stream_rendered_video(
        task_id=task_id,
        market_id=market_id,
        token=token,
        download=True,
        db=local_db,
    )
    assert "rendered.KR.mp4" in dl_resp.headers.get("content-disposition", "")


@pytest.mark.asyncio
async def test_render_capabilities_probes_sidecars_concurrently(monkeypatch: pytest.MonkeyPatch):
    import asyncio
    from backend.app.modules.render import audio_separator_3stem, router as render_router, video_inpaint
    from backend.app.shared import hardware_policy

    started: list[str] = []
    both_started = asyncio.Event()

    async def fake_sep3():
        started.append("sep3")
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1.0)
        return {"ok": True, "cuda": True, "aiReady": True}

    async def fake_inpaint():
        started.append("inpaint")
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1.0)
        return {"ok": True, "gpuReady": True, "cuda": True, "freeVramGb": 12.0, "minVramGb": 7.5, "engines": {"propainter": True}}

    monkeypatch.setattr(audio_separator_3stem, "is_sep3_configured", lambda: True)
    monkeypatch.setattr(audio_separator_3stem, "probe_sep3_health", fake_sep3)
    monkeypatch.setattr(video_inpaint, "is_inpaint_configured", lambda: True)
    monkeypatch.setattr(video_inpaint, "probe_inpaint_health", fake_inpaint)
    monkeypatch.setattr(
        hardware_policy,
        "probe_gpu_capabilities",
        lambda: SimpleNamespace(supports_gpu_inpaint=True),
    )

    result = await render_router.get_render_capabilities(_profile=SimpleNamespace(id="u1"))
    assert result["sep3Available"] is True
    assert result["sep3AiReady"] is True
    assert result["inpaintAvailable"] is True
    assert set(started) == {"sep3", "inpaint"}
