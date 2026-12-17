"""Standalone GPU sidecar for hardsub removal by video inpainting (ProPainter / STTN).

Runs in an isolated environment (e.g. `.venv-gpu-inpaint`) on `127.0.0.1:8883` so the main
NOZVI worker stays free of PyTorch. Mirrors the 3-stem sidecar (`scripts/audio_sep3_server.py`).

Pipeline (keeps VRAM low by only processing the subtitle band):
1. Probe the source (size, fps).
2. Cut the band around the mask rectangle (+ context above/below) into a lossless-ish strip video.
3. Inpaint the strip with the selected engine:
   - `propainter`: official ProPainter repo CLI (`INPAINT_PROPAINTER_DIR`, or a custom
     `INPAINT_PROPAINTER_CMD` template).
   - `sttn`: STTN via a command template (`INPAINT_STTN_CMD`).
   - `opencv`: per-frame `cv2.inpaint` (Telea) on CPU. Only used when the request allows CPU
     fallback, or when explicitly requested.
4. Overlay only the mask rectangle of the inpainted strip back onto the source, copying the
   original audio track unchanged.

GPU engines need at least `INPAINT_MIN_VRAM_GB` free VRAM; otherwise the API answers HTTP 503 with
`{"detail": {"code": "insufficient_vram", ...}}` and the NOZVI renderer falls back to blur/box.

Command templates are formatted with: {python} {repo} {video} {mask} {output_dir} {fps} {fp16}.

Usage:
    uvicorn scripts.inpaint_server:app --host 127.0.0.1 --port 8883
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

logger = logging.getLogger("inpaint_server")
logging.basicConfig(level=logging.INFO)

API_KEY = os.getenv("INPAINT_API_KEY", "").strip()
FFMPEG_BIN = os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg"
FFPROBE_BIN = os.getenv("FFPROBE_PATH", "").strip() or "ffprobe"
ENGINE_PREFERENCE = [
    e.strip().lower()
    for e in os.getenv("INPAINT_ENGINES", "propainter,sttn").split(",")
    if e.strip()
]
MIN_VRAM_GB = float(os.getenv("INPAINT_MIN_VRAM_GB", "6"))
CONTEXT_RATIO = float(os.getenv("INPAINT_CONTEXT_RATIO", "0.6"))
PROPAINTER_DIR = os.getenv("INPAINT_PROPAINTER_DIR", "").strip()
PROPAINTER_PYTHON = os.getenv("INPAINT_PROPAINTER_PYTHON", "").strip() or sys.executable
PROPAINTER_CMD = os.getenv(
    "INPAINT_PROPAINTER_CMD",
    "{python} inference_propainter.py --video {video} --mask {mask} --output {output_dir} "
    "--save_fps {fps} --subvideo_length 50 {fp16}",
).strip()
STTN_CMD = os.getenv("INPAINT_STTN_CMD", "").strip()
STTN_DIR = os.getenv("INPAINT_STTN_DIR", "").strip()
ENGINE_TIMEOUT_SECONDS = int(os.getenv("INPAINT_ENGINE_TIMEOUT_SECONDS", "7200"))

app = FastAPI(title="NOZVI Hardsub Inpainting Sidecar", version="1.0.0")


class SidecarError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **extra: object) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.extra = extra

    def detail(self) -> dict:
        return {"code": self.code, "message": str(self), **self.extra}


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


class MaskModel(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class LocalInpaintRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    video_path: str = Field(alias="videoPath")
    output_path: str = Field(alias="outputPath")
    mask: MaskModel
    engine: str | None = None
    allow_cpu_fallback: bool = Field(default=False, alias="allowCpuFallback")


# ---------------------------------------------------------------------------
# Capability probes
# ---------------------------------------------------------------------------


def _verify_key(x_api_key: str | None) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")


def cuda_vram_gb() -> tuple[bool, float, float]:
    """Return (cuda_available, free_gb, total_gb)."""
    try:
        import torch

        if not torch.cuda.is_available():
            return False, 0.0, 0.0
        free, total = torch.cuda.mem_get_info()
        return True, round(free / 1024**3, 2), round(total / 1024**3, 2)
    except Exception:
        return False, 0.0, 0.0


def _has_opencv() -> bool:
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401

        return True
    except Exception:
        return False


def available_engines() -> dict[str, bool]:
    propainter = bool(PROPAINTER_DIR) and (Path(PROPAINTER_DIR) / "inference_propainter.py").is_file()
    return {
        "propainter": propainter,
        "sttn": bool(STTN_CMD),
        "opencv": _has_opencv(),
    }


def select_engine(
    requested: str | None,
    *,
    allow_cpu_fallback: bool,
    engines: dict[str, bool] | None = None,
    vram: tuple[bool, float, float] | None = None,
) -> str:
    engines = engines if engines is not None else available_engines()
    cuda, free_gb, total_gb = vram if vram is not None else cuda_vram_gb()
    wanted = (requested or "").strip().lower()
    if wanted == "opencv":
        if not engines.get("opencv"):
            raise SidecarError(503, "engine_unavailable", "OpenCV is not installed in the sidecar.")
        return "opencv"
    order = [wanted] if wanted in ("propainter", "sttn") else ENGINE_PREFERENCE
    gpu_candidates = [e for e in order if engines.get(e)]
    if gpu_candidates:
        if cuda and free_gb >= MIN_VRAM_GB:
            return gpu_candidates[0]
        if allow_cpu_fallback and engines.get("opencv"):
            return "opencv"
        raise SidecarError(
            503,
            "insufficient_vram",
            f"GPU inpainting needs {MIN_VRAM_GB:.1f} GB free VRAM (free {free_gb:.1f} GB).",
            freeVramGb=free_gb,
            totalVramGb=total_gb,
            cuda=cuda,
        )
    if allow_cpu_fallback and engines.get("opencv"):
        return "opencv"
    raise SidecarError(503, "engine_unavailable", "No GPU inpainting engine is installed.")


# ---------------------------------------------------------------------------
# Media helpers
# ---------------------------------------------------------------------------


def _run(cmd: list[str], *, cwd: str | None = None, timeout: int | None = None) -> None:
    res = subprocess.run(cmd, capture_output=True, cwd=cwd, timeout=timeout)
    if res.returncode != 0:
        tail = (res.stderr or res.stdout or b"").decode("utf-8", errors="ignore")[-600:]
        raise SidecarError(500, "process_failed", f"{Path(cmd[0]).name} failed: {tail}")


def probe_video(path: Path) -> tuple[int, int, float]:
    res = subprocess.run(
        [
            FFPROBE_BIN, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", str(path),
        ],
        capture_output=True,
    )
    if res.returncode != 0:
        raise SidecarError(422, "probe_failed", "Cannot read the source video.")
    stream = (json.loads(res.stdout or b"{}").get("streams") or [{}])[0]
    num, _, den = str(stream.get("r_frame_rate") or "25/1").partition("/")
    try:
        fps = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        fps = 25.0
    return int(stream.get("width") or 0), int(stream.get("height") or 0), round(fps if fps > 0 else 25.0, 3)


def _even(value: int) -> int:
    return value - (value % 2)


def clamp_rect(rect: Rect, width: int, height: int) -> Rect:
    x = max(0, min(width - 2, rect.x))
    y = max(0, min(height - 2, rect.y))
    w = max(2, min(width - x, rect.w))
    h = max(2, min(height - y, rect.h))
    return Rect(_even(x), _even(y), max(2, _even(w)), max(2, _even(h)))


def band_for(rect: Rect, width: int, height: int, context_ratio: float = CONTEXT_RATIO) -> Rect:
    """Full-width strip around the mask with temporal/spatial context above and below."""
    ctx = int(rect.h * max(0.0, context_ratio))
    top = max(0, rect.y - ctx)
    bottom = min(height, rect.y + rect.h + ctx)
    return Rect(0, _even(top), _even(width), max(2, _even(bottom - _even(top))))


def write_mask_png(path: Path, band: Rect, rect: Rect) -> None:
    import cv2
    import numpy as np

    mask = np.zeros((band.h, band.w), dtype=np.uint8)
    y0 = rect.y - band.y
    mask[max(0, y0) : max(0, y0) + rect.h, rect.x : rect.x + rect.w] = 255
    cv2.imwrite(str(path), mask)


def _engine_cmd(template: str, *, repo: str, video: Path, mask: Path, output_dir: Path, fps: float) -> list[str]:
    cuda, _free, _total = cuda_vram_gb()
    rendered = template.format(
        python=shlex.quote(PROPAINTER_PYTHON),
        repo=shlex.quote(repo),
        video=shlex.quote(str(video)),
        mask=shlex.quote(str(mask)),
        output_dir=shlex.quote(str(output_dir)),
        fps=f"{fps:g}",
        fp16="--fp16" if cuda else "",
    )
    return shlex.split(rendered, posix=True)


def _find_output_video(output_dir: Path) -> Path:
    candidates = sorted(output_dir.rglob("inpaint_out.mp4")) or sorted(
        p for p in output_dir.rglob("*.mp4") if "mask" not in p.name.lower()
    )
    if not candidates:
        raise SidecarError(500, "engine_no_output", "Inpainting engine produced no video.")
    return candidates[0]


def _run_template_engine(template: str, repo: str, strip: Path, mask: Path, work: Path, fps: float) -> Path:
    out_dir = work / "engine_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = _engine_cmd(template, repo=repo, video=strip, mask=mask, output_dir=out_dir, fps=fps)
    _run(cmd, cwd=repo or None, timeout=ENGINE_TIMEOUT_SECONDS)
    return _find_output_video(out_dir)


def _run_opencv_engine(strip: Path, mask_png: Path, band: Rect, fps: float, out_path: Path) -> Path:
    import cv2
    import numpy as np

    mask = cv2.imread(str(mask_png), cv2.IMREAD_GRAYSCALE)
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
    frame_bytes = band.w * band.h * 3
    decoder = subprocess.Popen(
        [FFMPEG_BIN, "-v", "error", "-i", str(strip), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE,
    )
    encoder = subprocess.Popen(
        [
            FFMPEG_BIN, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{band.w}x{band.h}", "-r", f"{fps:g}", "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", str(out_path),
        ],
        stdin=subprocess.PIPE,
    )
    assert decoder.stdout is not None and encoder.stdin is not None
    try:
        while True:
            buf = decoder.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape(band.h, band.w, 3)
            encoder.stdin.write(cv2.inpaint(frame, mask, 3, cv2.INPAINT_TELEA).tobytes())
    finally:
        encoder.stdin.close()
        decoder.wait()
        encoder.wait()
    if encoder.returncode != 0 or not out_path.is_file():
        raise SidecarError(500, "process_failed", "OpenCV inpainting encode failed.")
    return out_path


def inpaint_video(
    video_path: Path,
    output_path: Path,
    rect_in: Rect,
    *,
    engine: str | None = None,
    allow_cpu_fallback: bool = False,
) -> dict:
    width, height, fps = probe_video(video_path)
    if width <= 0 or height <= 0:
        raise SidecarError(422, "probe_failed", "Source video has no readable video stream.")
    rect = clamp_rect(rect_in, width, height)
    chosen = select_engine(engine, allow_cpu_fallback=allow_cpu_fallback)
    band = band_for(rect, width, height)

    with tempfile.TemporaryDirectory(prefix="nozvi_inpaint_") as tmp:
        work = Path(tmp)
        strip = work / "strip.mp4"
        mask_png = work / "mask.png"
        _run(
            [
                FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path),
                "-vf", f"crop={band.w}:{band.h}:{band.x}:{band.y}", "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p", str(strip),
            ]
        )
        write_mask_png(mask_png, band, rect)

        if chosen == "propainter":
            result = _run_template_engine(PROPAINTER_CMD, PROPAINTER_DIR, strip, mask_png, work, fps)
        elif chosen == "sttn":
            result = _run_template_engine(STTN_CMD, STTN_DIR, strip, mask_png, work, fps)
        else:
            result = _run_opencv_engine(strip, mask_png, band, fps, work / "strip_out.mp4")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = output_path.with_name(f"{output_path.stem}.{os.getpid()}.tmp.mp4")
        rx, ry = rect.x - band.x, rect.y - band.y
        _run(
            [
                FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(video_path), "-i", str(result),
                "-filter_complex",
                f"[1:v]setpts=PTS-STARTPTS,scale={band.w}:{band.h},crop={rect.w}:{rect.h}:{rx}:{ry}[patch];"
                f"[0:v][patch]overlay={rect.x}:{rect.y}:eof_action=pass[v]",
                "-map", "[v]", "-map", "0:a?", "-c:a", "copy",
                "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(tmp_out),
            ]
        )
        os.replace(tmp_out, output_path)

    return {
        "ok": True,
        "engine": chosen,
        "mask": {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h},
        "band": {"y": band.y, "h": band.h},
        "fps": fps,
    }


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------


@app.get("/health")
def health(x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    cuda, free_gb, total_gb = cuda_vram_gb()
    engines = available_engines()
    gpu_ready = cuda and free_gb >= MIN_VRAM_GB and (engines["propainter"] or engines["sttn"])
    return {
        "ok": True,
        "cuda": cuda,
        "freeVramGb": free_gb,
        "totalVramGb": total_gb,
        "minVramGb": MIN_VRAM_GB,
        "engines": engines,
        "preferredEngines": ENGINE_PREFERENCE,
        "gpuReady": bool(gpu_ready),
    }


def _http_error(exc: SidecarError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


@app.post("/inpaint")
def inpaint_local(req: LocalInpaintRequest, x_api_key: str | None = Header(default=None)) -> dict:
    _verify_key(x_api_key)
    src = Path(req.video_path)
    if not src.is_file():
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Source video not found"})
    try:
        return {
            **inpaint_video(
                src,
                Path(req.output_path),
                Rect(req.mask.x, req.mask.y, req.mask.w, req.mask.h),
                engine=req.engine,
                allow_cpu_fallback=req.allow_cpu_fallback,
            ),
            "outputPath": req.output_path,
        }
    except SidecarError as exc:
        raise _http_error(exc) from exc


@app.post("/inpaint/upload")
def inpaint_upload(
    file: UploadFile = File(...),
    mask: str = Form(...),
    engine: str | None = Form(default=None),
    allow_cpu_fallback: bool = Form(default=False, alias="allowCpuFallback"),
    x_api_key: str | None = Header(default=None),
) -> FileResponse:
    """Remote mode: upload the source, receive the inpainted MP4 as the response body."""
    _verify_key(x_api_key)
    try:
        rect_raw = MaskModel.model_validate_json(mask)
    except Exception as exc:
        raise HTTPException(status_code=422, detail={"code": "bad_mask", "message": str(exc)}) from exc
    work = Path(tempfile.mkdtemp(prefix="nozvi_inpaint_up_"))
    src = work / "input.mp4"
    with src.open("wb") as fh:
        shutil.copyfileobj(file.file, fh)
    out = work / "output.mp4"
    try:
        meta = inpaint_video(
            src,
            out,
            Rect(rect_raw.x, rect_raw.y, rect_raw.w, rect_raw.h),
            engine=engine,
            allow_cpu_fallback=allow_cpu_fallback,
        )
    except SidecarError as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise _http_error(exc) from exc
    return FileResponse(
        out,
        media_type="video/mp4",
        headers={"X-Inpaint-Engine": str(meta["engine"])},
        background=BackgroundTask(shutil.rmtree, work, ignore_errors=True),
    )
