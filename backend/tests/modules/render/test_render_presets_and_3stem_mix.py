"""Phase 3 tests: bundled fonts, video speed, aspect presets, 3-stem audio mixing, and quick preview."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import time

import httpx
import pytest

from backend.app.core import config as config_module
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.render import audio_separator_3stem
from backend.app.modules.render import render_fonts
from backend.app.modules.render import render_ffmpeg
from backend.app.modules.render import render_subtitles
from backend.app.modules.render import render_preview
from backend.app.modules.render import video_renderer


def test_render_fonts_market_mapping_and_dir_discovery(tmp_path: Path, monkeypatch):
    assert render_fonts.resolve_font_for_market("KR") == "Noto Sans KR"
    assert render_fonts.resolve_font_for_market("JP") == "Noto Sans JP"
    assert render_fonts.resolve_font_for_market("TH") == "Noto Sans Thai"
    assert render_fonts.resolve_font_for_market("AR") == "Noto Sans Arabic"
    assert render_fonts.resolve_font_for_market("HI") == "Noto Sans Devanagari"
    assert render_fonts.resolve_font_for_market("VI") == "Be Vietnam Pro"
    assert render_fonts.resolve_font_for_market("EN") == "Noto Sans"
    assert render_fonts.resolve_font_for_market("XX", "Korean") == "Noto Sans KR"
    assert render_fonts.resolve_font_for_market("KR", font_override="CustomFont") == "CustomFont"

    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_module.settings, "RENDER_FONTS_DIR", str(fonts_dir))
    # Empty override dir is skipped in favour of the bundled backend/assets/fonts directory
    assert render_fonts.resolve_fonts_dir() == render_fonts.default_fonts_dir().resolve()
    assert "NotoSansKR-Bold.otf" in render_fonts.list_bundled_fonts()

    (fonts_dir / "NotoSansKR-Bold.ttf").write_bytes(b"fake-ttf")
    assert render_fonts.resolve_fonts_dir() == fonts_dir.resolve()
    assert render_fonts.list_bundled_fonts() == ["NotoSansKR-Bold.ttf"]


def test_ass_subtitle_aspect_speed_and_3stem_ffmpeg_command(tmp_path: Path):
    cfg = video_renderer.normalize_subtitle_config(
        {
            "enabled": True,
            "maskMode": "blur",
            "videoSpeed": 1.05,
            "aspectPreset": "9:16",
            "separationMode": "cinematic_3stem",
            "voiceGain": 1.15,
            "musicGain": 0.6,
            "sfxGain": 0.9,
        }
    )
    assert cfg["videoSpeed"] == 1.05
    assert cfg["aspectPreset"] == "9:16"
    assert cfg["separationMode"] == "cinematic_3stem"
    assert cfg["voiceGain"] == 1.15
    assert cfg["musicGain"] == 0.6
    assert cfg["sfxGain"] == 0.9

    ass_path = tmp_path / "test.ass"
    render_subtitles.write_ass_subtitle_file(
        [(10_500, 12_600, "Annyeong")],
        ass_path,
        video_width=1920,
        video_height=1080,
        subtitle_config=cfg,
        market_code="KR",
        start_offset_ms=5_000,
    )
    ass_text = ass_path.read_text(encoding="utf-8-sig")
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text
    assert "Style: Default,Noto Sans KR," in ass_text
    # (10500 - 5000) / 1.05 = 5238ms -> 0:00:05.23
    assert "0:00:05.23," in ass_text

    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    cmd = render_ffmpeg.build_remux_command(
        tmp_path / "in.mp4",
        tmp_path / "voice.mp3",
        tmp_path / "music.m4a",
        tmp_path / "out.mp4",
        sfx_path=tmp_path / "sfx.m4a",
        subtitle_ass_path=ass_path,
        subtitle_config=cfg,
        video_width=1920,
        video_height=1080,
        fonts_dir=fonts_dir,
    )
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "setpts=PTS/1.0500" in fc
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in fc
    assert "fontsdir=" in fc
    assert "amix=inputs=3:duration=longest" in fc
    assert "volume=1.15[voice]" in fc
    assert "volume=0.60[music]" in fc
    assert "volume=0.90[sfx]" in fc
    assert "atempo=1.0500[aout]" in fc


def test_quick_preview_png_and_mp4_e2e(tmp_path: Path, monkeypatch):
    """End-to-end FFmpeg test generating a PNG frame and 3s MP4 preview clip."""
    data_dir = tmp_path / "data"
    video_dir = data_dir / "clip"
    video_dir.mkdir(parents=True, exist_ok=True)
    src_mp4 = video_dir / "clip.mp4"
    subprocess.run(
        [
            resolve_ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=640x360:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=4",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(src_mp4),
        ],
        check=True,
    )
    (video_dir / "clip.KR.srt").write_text(
        "1\n00:00:00,200 --> 00:00:03,500\nHello Preview\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))

    task = SimpleNamespace(
        id=uuid4(),
        file_name="clip.mp4",
        resolved_output_folder_id="clip",
        target_output_folder_id="clip",
        translated_srt_path=None,
        duration=4.0,
    )
    market = SimpleNamespace(id=uuid4(), code="KR", target_language="Korean")

    async def _run() -> None:
        png_bytes, png_mime = await video_renderer.render_quick_preview(
            task,
            market,
            None,
            start_sec=0.5,
            duration_sec=3.0,
            output_format="png",
            subtitle_config={"enabled": True, "maskMode": "box", "aspectPreset": "3:4"},
        )
        assert png_mime == "image/png"
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

        mp4_bytes, mp4_mime = await video_renderer.render_quick_preview(
            task,
            market,
            None,
            start_sec=0.0,
            duration_sec=3.0,
            output_format="mp4",
            subtitle_config={"enabled": True, "maskMode": "blur", "videoSpeed": 1.03},
        )
        assert mp4_mime == "video/mp4"
        assert len(mp4_bytes) > 2048

        # With a dubbed voice and a music stem, the preview lowers the music like the render.
        monkeypatch.setattr(render_preview, "resolve_dubbed_audio_path", lambda *_: src_mp4)
        monkeypatch.setattr(render_preview.vocal_separator, "has_cached_instrumental", lambda *_: True)
        monkeypatch.setattr(render_preview.vocal_separator, "resolve_instrumental_path", lambda *_: src_mp4)
        graphs: list[str] = []
        build = render_preview.build_audio_filter

        def _spy(**kwargs):
            graphs.append(build(**kwargs))
            return graphs[-1]

        monkeypatch.setattr(render_preview, "build_audio_filter", _spy)
        ducked, _ = await video_renderer.render_quick_preview(
            task,
            market,
            None,
            start_sec=0.0,
            duration_sec=3.0,
            output_format="mp4",
            subtitle_config={"enabled": True, "maskMode": "blur", "musicDuckGain": 0.3},
        )
        assert len(ducked) > 2048
        assert len(graphs) == 1 and "sidechaincompress" in graphs[0]

    asyncio.run(_run())


def test_audio_separator_3stem_client_and_cache(tmp_path: Path, monkeypatch):
    data_dir = tmp_path / "data"
    video_dir = data_dir / "movie"
    video_dir.mkdir(parents=True, exist_ok=True)
    src_mp4 = video_dir / "movie.mp4"
    src_mp4.write_bytes(b"0" * 2048)

    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
    monkeypatch.setattr(config_module.settings, "AUDIO_SEP3_API_URL", "http://remote-gpu.internal:8882")

    music_blob = b"M4A_MUSIC" + b"\x01" * 2048
    sfx_blob = b"M4A_SFX" + b"\x02" * 2048

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"ok": True, "cuda": True})
        if request.url.path == "/separate-3stem/upload":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "musicBase64": base64.b64encode(music_blob).decode("ascii"),
                    "sfxBase64": base64.b64encode(sfx_blob).decode("ascii"),
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    orig_client = httpx.AsyncClient

    def _mock_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    async def _run() -> None:
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", _mock_client):
            health = await audio_separator_3stem.probe_sep3_health()
            assert health is not None and health["ok"] is True

            assert not audio_separator_3stem.has_cached_3stem("movie.mp4", "movie", data_dir=data_dir)
            stems = await audio_separator_3stem.separate_3stem(
                src_mp4,
                "movie.mp4",
                "movie",
                data_dir=data_dir,
            )
            assert stems.music_path.read_bytes() == music_blob
            assert stems.sfx_path.read_bytes() == sfx_blob
            assert audio_separator_3stem.has_cached_3stem("movie.mp4", "movie", data_dir=data_dir)

    asyncio.run(_run())


def test_blur_band_zero_green_chroma_corruption_on_nv12(tmp_path: Path):
    """Ensure avgblur + format=yuv420p never produces green chroma artifacts on NV12/CUDA frames."""
    import numpy as np

    src_mp4 = tmp_path / "nv12_src.mp4"
    out_rgb = tmp_path / "out.rgb"
    subprocess.run(
        [
            resolve_ffmpeg_bin(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x223344:s=640x360:d=1",
            "-pix_fmt",
            "nv12",
            "-c:v",
            "libx264",
            str(src_mp4),
        ],
        check=True,
    )
    ass_path = render_subtitles.write_ass_subtitle_file(
        [(0, 900, "Test")],
        tmp_path / "t.ass",
        video_width=640,
        video_height=360,
        subtitle_config={"enabled": True, "maskMode": "blur", "blurStrength": 14},
    )
    cmd = render_ffmpeg.build_remux_command(
        src_mp4,
        tmp_path / "dummy.mp3",
        tmp_path / "dummy.m4a",
        tmp_path / "out.mp4",
        subtitle_ass_path=ass_path,
        subtitle_config={"enabled": True, "maskMode": "blur", "blurStrength": 14},
        video_width=640,
        video_height=360,
    )
    fc_full = cmd[cmd.index("-filter_complex") + 1]
    video_fc = fc_full.split(";[1:a]", 1)[0]
    subprocess.run(
        [
            resolve_ffmpeg_bin(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src_mp4),
            "-filter_complex",
            video_fc,
            "-map",
            "[vout]",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            str(out_rgb),
        ],
        check=True,
    )
    arr = np.frombuffer(out_rgb.read_bytes(), dtype=np.uint8).reshape(360, 640, 3)
    band = arr[280:335, :, :]
    green_dominance = int(
        (band[:, :, 1].astype(int) - np.maximum(band[:, :, 0], band[:, :, 2]).astype(int)).max()
    )
    assert green_dominance < 25, f"Green chroma corruption detected: {green_dominance}"


# ---------------------------------------------------------------------------
# Local sidecar background jobs
# ---------------------------------------------------------------------------

LOCAL_SEP3_URL = "http://127.0.0.1:8882"


def _local_job_setup(tmp_path: Path, monkeypatch, get_responses, *, post_response=None):
    """Mock a local sidecar: POST /jobs records the body, GET /jobs/<id> replays `get_responses`."""
    data_dir = tmp_path / "data"
    (data_dir / "movie").mkdir(parents=True, exist_ok=True)
    src_mp4 = data_dir / "movie" / "movie.mp4"
    src_mp4.write_bytes(b"0" * 2048)
    monkeypatch.setattr(config_module.settings, "MEDIA_DATA_DIR", str(data_dir))
    monkeypatch.setattr(config_module.settings, "AUDIO_SEP3_API_URL", LOCAL_SEP3_URL)

    calls: dict = {"post": None, "gets": 0, "deletes": []}
    responses = list(get_responses)

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/jobs":
            if post_response is not None:
                return post_response
            calls["post"] = json.loads(request.content)
            return httpx.Response(202, json={"jobId": "job1"})
        if request.method == "GET" and request.url.path == "/jobs/job1":
            calls["gets"] += 1
            item = responses.pop(0) if len(responses) > 1 else responses[0]
            return item(calls) if callable(item) else item
        if request.method == "DELETE" and request.url.path.startswith("/jobs/"):
            calls["deletes"].append(request.url.path)
            return httpx.Response(202, json={})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    orig_client = httpx.AsyncClient

    def _mock_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    return src_mp4, data_dir, calls, _mock_client


def _running(done: int, total: int = 3) -> httpx.Response:
    return httpx.Response(200, json={"jobId": "job1", "state": "running", "chunksDone": done, "chunksTotal": total,
                                     "progress": done * 100 // total, "result": None, "error": None})


def _done_writing_stems(calls: dict) -> httpx.Response:
    body = calls["post"]
    Path(body["musicOutputPath"]).write_bytes(b"M" * 4096)
    Path(body["sfxOutputPath"]).write_bytes(b"S" * 4096)
    result = {"ok": True, "engine": "roformer:x", "musicPath": body["musicOutputPath"], "sfxPath": body["sfxOutputPath"],
              "dialoguePath": None, "cleanup": {"requested": False}, "chunks": 3}
    return httpx.Response(200, json={"jobId": "job1", "state": "done", "chunksDone": 3, "chunksTotal": 3,
                                     "progress": 100, "result": result, "error": None})


def test_local_sidecar_job_reports_progress_and_writes_meta(tmp_path: Path, monkeypatch):
    src, data_dir, calls, mock_client = _local_job_setup(
        tmp_path, monkeypatch, [_running(1), _running(2), _done_writing_stems]
    )
    progress: list[int] = []

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            return await audio_separator_3stem.separate_3stem(
                src, "movie.mp4", "movie", data_dir=data_dir, progress_cb=progress.append, poll_interval_sec=0.01
            )

    stems = asyncio.run(_run())
    assert stems.music_path.read_bytes() == b"M" * 4096
    assert progress == sorted(progress) and progress[-1] >= 90
    assert json.loads(stems.meta_path.read_text(encoding="utf-8"))["chunks"] == 3


def test_local_sidecar_stall_cancels_job(tmp_path: Path, monkeypatch):
    src, data_dir, calls, mock_client = _local_job_setup(tmp_path, monkeypatch, [_running(1)])
    monkeypatch.setattr(config_module.settings, "AUDIO_SEP3_TIMEOUT_SECONDS", 0.05)

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            await audio_separator_3stem.separate_3stem(src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01)

    with pytest.raises(audio_separator_3stem.AudioSep3Error, match="no progress"):
        asyncio.run(_run())
    assert calls["deletes"] == ["/jobs/job1"]


def test_local_sidecar_restart_fails_fast(tmp_path: Path, monkeypatch):
    src, data_dir, calls, mock_client = _local_job_setup(tmp_path, monkeypatch, [httpx.Response(404, json={})])

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            await audio_separator_3stem.separate_3stem(src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01)

    started = time.monotonic()
    with pytest.raises(audio_separator_3stem.AudioSep3Error):
        asyncio.run(_run())
    assert time.monotonic() - started < 1.0


def test_local_sidecar_ai_unavailable(tmp_path: Path, monkeypatch):
    rejected = httpx.Response(503, json={"detail": {"code": "ai_unavailable", "reason": "torch has no CUDA"}})
    src, data_dir, calls, mock_client = _local_job_setup(tmp_path, monkeypatch, [_running(1)], post_response=rejected)

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            await audio_separator_3stem.separate_3stem(src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01)

    with pytest.raises(audio_separator_3stem.AudioSep3Error, match="AI unavailable"):
        asyncio.run(_run())


def test_local_sidecar_stops_when_render_is_cancelled(tmp_path: Path, monkeypatch):
    # Review fix: cancelling the render must cancel the sidecar job and free the GPU.
    src, data_dir, calls, mock_client = _local_job_setup(tmp_path, monkeypatch, [_running(1)])
    checks = {"n": 0}

    async def should_stop() -> bool:
        checks["n"] += 1
        return checks["n"] >= 2

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            await audio_separator_3stem.separate_3stem(
                src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01, should_stop=should_stop
            )

    with pytest.raises(audio_separator_3stem.AudioSep3Cancelled):
        asyncio.run(_run())
    assert calls["deletes"] == ["/jobs/job1"]


def _job(state: str, done: int = 0, phase: str = "") -> httpx.Response:
    return httpx.Response(200, json={"jobId": "job1", "state": state, "phase": phase, "chunksDone": done,
                                     "chunksTotal": 3, "progress": done * 100 // 3, "result": None, "error": None})


def test_local_sidecar_queued_time_is_not_a_stall(tmp_path: Path, monkeypatch):
    # Review fix: a job waiting behind another sidecar job must not be cancelled as stalled.
    queued = [_job("queued")] * 30
    src, data_dir, calls, mock_client = _local_job_setup(
        tmp_path, monkeypatch, queued + [_job("running", 1), _done_writing_stems]
    )
    monkeypatch.setattr(config_module.settings, "AUDIO_SEP3_TIMEOUT_SECONDS", 0.1)

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            return await audio_separator_3stem.separate_3stem(
                src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01
            )

    stems = asyncio.run(_run())
    assert stems.music_path.is_file() and calls["deletes"] == []


def test_local_sidecar_phase_change_counts_as_progress(tmp_path: Path, monkeypatch):
    # Review fix: model download / extraction before the first chunk must not look stalled.
    phases = [_job("running", 0, "loading_model")] * 8 + [_job("running", 0, "extracting")] * 8 \
        + [_job("running", 0, "chunk")] * 8 + [_job("running", 1, "chunk")]
    src, data_dir, calls, mock_client = _local_job_setup(tmp_path, monkeypatch, phases + [_done_writing_stems])
    monkeypatch.setattr(config_module.settings, "AUDIO_SEP3_TIMEOUT_SECONDS", 0.15)

    async def _run():
        with patch.object(audio_separator_3stem.httpx, "AsyncClient", mock_client):
            return await audio_separator_3stem.separate_3stem(
                src, "movie.mp4", "movie", data_dir=data_dir, poll_interval_sec=0.01
            )

    assert asyncio.run(_run()).music_path.is_file()
    assert calls["deletes"] == []
