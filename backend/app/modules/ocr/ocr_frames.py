"""FFmpeg frame streaming/grabbing, subtitle-band geometry, and per-frame band OCR."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.shared import hardware_policy
from backend.app.modules.ocr import ocr_quality
from backend.app.modules.ocr.ocr_box_filter import filter_ocr_boxes_detailed
from backend.app.modules.ocr.ocr_defaults import DEFAULT_MAX_STATIC_MS
from backend.app.modules.ocr.ocr_engine import HardsubOcrCancelled, HardsubOcrError, _run_engine


def _frame_diff_score(prev_gray: np.ndarray | None, curr_gray: np.ndarray) -> float:
    if prev_gray is None or prev_gray.shape != curr_gray.shape:
        return 255.0
    return float(np.mean(np.abs(curr_gray.astype(np.int16) - prev_gray.astype(np.int16))))


def _to_small_gray(bgr_frame: np.ndarray) -> np.ndarray:
    """Fast 4x downsampled luma image for cheap frame-diff gating."""
    sub = bgr_frame[::4, ::4]
    return (
        0.114 * sub[:, :, 0] + 0.587 * sub[:, :, 1] + 0.299 * sub[:, :, 2]
    ).astype(np.uint8)


def _compute_roi_geometry(
    width: int,
    height: int,
    *,
    roi_bottom_pct: float,
    roi_margin_bottom_pct: float,
    max_width: int,
) -> tuple[int, int, int, int, int, int]:
    """Return (crop_w, crop_h, crop_x, crop_y, out_w, out_h) with even dimensions."""
    w = max(64, int(width))
    h = max(64, int(height))
    band_pct = max(0.08, min(0.50, float(roi_bottom_pct)))
    margin_pct = max(0.0, min(0.15, float(roi_margin_bottom_pct)))

    crop_h = max(32, int(round(h * band_pct)))
    crop_h = crop_h - (crop_h % 2)
    margin_px = int(round(h * margin_pct))
    crop_y = max(0, h - crop_h - margin_px)
    crop_w = w - (w % 2)
    crop_x = 0

    if crop_w > max_width:
        scale = float(max_width) / float(crop_w)
        out_w = max(64, int(round(crop_w * scale)))
        out_h = max(32, int(round(crop_h * scale)))
    else:
        out_w, out_h = crop_w, crop_h
    out_w = max(2, out_w - (out_w % 2))
    out_h = max(2, out_h - (out_h % 2))
    return crop_w, crop_h, crop_x, crop_y, out_w, out_h


def compute_band_layout(
    width: int,
    height: int,
    bands: tuple[ocr_quality.Band, ...],
    *,
    max_width: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int], list[tuple[int, int, int, int]]]:
    """Crop the union of all bands once, then slice each band out of the scaled strip.

    Returns `((crop_x, crop_y, crop_w, crop_h), (out_w, out_h), [band rects in out px])`.
    """
    w = max(64, int(width))
    h = max(64, int(height))
    rects = [ocr_quality.band_pixels(b, w, h) for b in bands]
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    crop_w = max(2, (x1 - x0) - ((x1 - x0) % 2))
    crop_h = max(2, (y1 - y0) - ((y1 - y0) % 2))
    scale = min(1.0, float(max_width) / float(crop_w)) if max_width > 0 else 1.0
    out_w = max(2, int(round(crop_w * scale)))
    out_h = max(2, int(round(crop_h * scale)))
    out_w -= out_w % 2
    out_h -= out_h % 2
    sx = out_w / float(crop_w)
    sy = out_h / float(crop_h)
    band_rects: list[tuple[int, int, int, int]] = []
    for rx, ry, rw, rh in rects:
        bx = max(0, min(out_w - 2, int(round((rx - x0) * sx))))
        by = max(0, min(out_h - 2, int(round((ry - y0) * sy))))
        bw = max(2, min(out_w - bx, int(round(rw * sx))))
        bh = max(2, min(out_h - by, int(round(rh * sy))))
        band_rects.append((bx, by, bw, bh))
    return (x0, y0, crop_w, crop_h), (out_w, out_h), band_rects


def _extract_observations_sync(
    video_path: Path,
    *,
    width: int,
    height: int,
    duration_sec: float,
    fps: float,
    roi_bottom_pct: float,
    roi_margin_bottom_pct: float,
    max_width: int,
    diff_threshold: float,
    min_confidence: float,
    engine: Any,
    cancel_event: asyncio.Event | None,
    on_progress_sync: Callable[[float, float], None] | None,
    bands: tuple[ocr_quality.Band, ...] = (),
    boxguard: bool = False,
    edgetrim: bool = False,
    max_static_ms: int = DEFAULT_MAX_STATIC_MS,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[list[tuple[int, str, float | None]], int, int]:
    """Stream frames once and OCR every band independently (multi-band ROI).

    Each band has its own frame-diff gate and (with 2+ bands) its own static-text guard:
    a band whose text never changes for `max_static_ms` is a sign/logo, not a subtitle.
    The frame text is the top-to-bottom join of band texts, so a 2-line subtitle split
    across bands or a subtitle that moves between bands still yields one observation.

    `checkpoint` runs before each OCR call and may block: FFmpeg then waits on its pipe, so
    a pause never skips or splits frames.
    """
    eff_bands = tuple(bands) or ocr_quality.default_bands(roi_bottom_pct, roi_margin_bottom_pct)
    (crop_x, crop_y, crop_w, crop_h), (out_w, out_h), band_rects = compute_band_layout(
        width, height, eff_bands, max_width=max_width
    )
    frame_bytes = out_w * out_h * 3
    vf = (
        f"fps={fps:.3f},"
        f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
        f"scale={out_w}:{out_h}:flags=fast_bilinear"
    )
    cmd = [
        resolve_ffmpeg_bin(),
        "-nostdin",
        "-v",
        "error",
        *hardware_policy.ffmpeg_thread_args(),
        "-i",
        str(video_path),
        "-an",
        "-sn",
        "-vf",
        vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **hardware_policy.subprocess_priority_kwargs(),
    )

    n_bands = len(band_rects)
    observations: list[tuple[int, str, float | None]] = []
    frame_idx = 0
    ocr_runs = 0
    prev_gray: list[np.ndarray | None] = [None] * n_bands
    last_text: list[str] = [""] * n_bands
    last_conf: list[float | None] = [None] * n_bands
    text_since: list[int] = [0] * n_bands
    static_texts: list[set[str]] = [set() for _ in range(n_bands)]
    last_progress_at = 0.0
    step_ms = max(50, int(round(1000.0 / max(0.5, fps))))

    try:
        assert proc.stdout is not None
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise HardsubOcrCancelled("Hardsub OCR cancelled")
            buf = proc.stdout.read(frame_bytes)
            if not buf or len(buf) < frame_bytes:
                break

            ts_ms = frame_idx * step_ms
            frame_idx += 1

            bgr = np.frombuffer(buf, dtype=np.uint8).reshape((out_h, out_w, 3))
            parts: list[str] = []
            confs: list[float] = []
            for bi, (bx, by, bw, bh) in enumerate(band_rects):
                sub = bgr[by : by + bh, bx : bx + bw] if n_bands > 1 else bgr
                curr_gray = _to_small_gray(sub)
                diff = _frame_diff_score(prev_gray[bi], curr_gray)
                if diff >= diff_threshold:
                    if checkpoint is not None:
                        checkpoint()
                    text, conf = filter_ocr_boxes_detailed(
                        _run_engine(engine, np.ascontiguousarray(sub)),
                        sub.shape[1],
                        sub.shape[0],
                        min_confidence=min_confidence,
                        boxguard=boxguard,
                        edgetrim=edgetrim,
                    )
                    prev_gray[bi] = curr_gray
                    ocr_runs += 1
                    if text != last_text[bi]:
                        text_since[bi] = ts_ms
                    last_text[bi], last_conf[bi] = text, conf
                band_text = last_text[bi]
                if band_text and n_bands > 1:
                    if band_text in static_texts[bi]:
                        band_text = ""
                    elif ts_ms - text_since[bi] > max_static_ms:
                        static_texts[bi].add(band_text)
                        band_text = ""
                if band_text:
                    parts.append(band_text)
                    if last_conf[bi] is not None:
                        confs.append(float(last_conf[bi]))

            observations.append((ts_ms, "\n".join(parts), min(confs) if confs else None))

            if on_progress_sync is not None and duration_sec > 0:
                now = time.monotonic()
                if now - last_progress_at >= 1.5:
                    last_progress_at = now
                    on_progress_sync(min(duration_sec, ts_ms / 1000.0), duration_sec)

        rc = proc.wait(timeout=30)
        if rc != 0 and frame_idx == 0:
            err_msg = (
                proc.stderr.read().decode("utf-8", errors="replace").strip()[:240]
                if proc.stderr is not None
                else ""
            )
            raise HardsubOcrError(f"FFmpeg đọc khung hình thất bại: {err_msg or rc}")
    finally:
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
            with suppress(Exception):
                proc.wait(timeout=5)
        if proc.stdout is not None:
            with suppress(OSError):
                proc.stdout.close()
        if proc.stderr is not None:
            with suppress(OSError):
                proc.stderr.close()

    return observations, frame_idx, ocr_runs


def grab_frame_png(video_path: Path, at_sec: float, *, max_width: int = 0) -> bytes | None:
    """Decode one frame at `at_sec` as PNG bytes (optionally downscaled to `max_width`)."""
    vf = "null"
    if max_width > 0:
        vf = f"scale='min({int(max_width)},iw)':-2:flags=area"
    proc = subprocess.run(
        [
            resolve_ffmpeg_bin(),
            "-nostdin",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, float(at_sec)):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-an",
            "-sn",
            "-vf",
            vf,
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "pipe:1",
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def grab_frame_jpeg(
    video_path: Path,
    at_sec: float,
    *,
    max_width: int = 0,
    quality: int = 3,
) -> bytes | None:
    """Decode one frame at `at_sec` as JPEG bytes (fast, small payload for UI scrubbing)."""
    vf = "null"
    if max_width > 0:
        vf = f"scale='min({int(max_width)},iw)':-2:flags=area"
    q = max(2, min(15, int(quality)))
    proc = subprocess.run(
        [
            resolve_ffmpeg_bin(),
            "-nostdin",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, float(at_sec)):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-an",
            "-sn",
            "-vf",
            vf,
            "-q:v",
            str(q),
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def grab_frame_bgr(video_path: Path, at_sec: float, *, max_width: int = 0) -> np.ndarray | None:
    import cv2

    png = grab_frame_png(video_path, at_sec, max_width=max_width)
    if png is None:
        return None
    return cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)


def ocr_frame_bands(
    frame_bgr: np.ndarray,
    bands: tuple[ocr_quality.Band, ...],
    *,
    engine: Any,
    min_confidence: float,
    boxguard: bool,
    edgetrim: bool,
    upscale_below_px: int = 144,
) -> list[dict[str, Any]]:
    """OCR each band of one full-resolution frame (recheck pass and ROI preview).

    Thin bands are upscaled 2x first; small glyphs are the main source of misreads.
    Box coordinates are returned in percent of the frame.
    """
    import cv2

    frame_h, frame_w = frame_bgr.shape[:2]
    out: list[dict[str, Any]] = []
    for band in bands:
        x, y, w, h = ocr_quality.band_pixels(band, frame_w, frame_h)
        sub = np.ascontiguousarray(frame_bgr[y : y + h, x : x + w])
        scale = 2.0 if h < upscale_below_px else 1.0
        if scale != 1.0:
            sub = cv2.resize(sub, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        raw = _run_engine(engine, sub) or []
        text, conf = filter_ocr_boxes_detailed(
            raw,
            sub.shape[1],
            sub.shape[0],
            min_confidence=min_confidence,
            boxguard=boxguard,
            edgetrim=edgetrim,
        )
        boxes = []
        for item in raw:
            try:
                xs = [float(pt[0]) / scale for pt in item[0]]
                ys = [float(pt[1]) / scale for pt in item[0]]
                boxes.append({
                    "x": round(100.0 * (x + min(xs)) / frame_w, 2),
                    "y": round(100.0 * (y + min(ys)) / frame_h, 2),
                    "w": round(100.0 * (max(xs) - min(xs)) / frame_w, 2),
                    "h": round(100.0 * (max(ys) - min(ys)) / frame_h, 2),
                    "text": str(item[1]),
                    "confidence": round(float(item[2]), 4),
                })
            except (TypeError, ValueError, IndexError):
                continue
        out.append({"band": band.to_dict(), "text": text, "confidence": conf, "boxes": boxes})
    return out


_VIDEO_META_CACHE: dict[tuple[str, int, int], tuple[int, int, float]] = {}
_VIDEO_META_CACHE_MAX = 128


async def _probe_video_meta(video_path: Path) -> tuple[int, int, float]:
    """Query video width, height, and duration via ffprobe (cached by path + mtime + size)."""
    from backend.app.core.ffmpeg_bin import resolve_ffprobe_bin

    cache_key: tuple[str, int, int] | None = None
    try:
        st = video_path.stat()
        cache_key = (str(video_path), int(st.st_mtime_ns), int(st.st_size))
        cached = _VIDEO_META_CACHE.get(cache_key)
        if cached is not None:
            return cached
    except OSError:
        cache_key = None

    def _run() -> tuple[int, int, float]:
        import json as _json

        proc = subprocess.run(
            [
                resolve_ffprobe_bin(),
                "-v",
                "error",
                "-print_format",
                "json",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        width, height, duration = 1080, 1920, 0.0
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                payload = _json.loads(proc.stdout)
                streams = payload.get("streams") or []
                if streams and isinstance(streams[0], dict):
                    w = int(streams[0].get("width") or 0)
                    h = int(streams[0].get("height") or 0)
                    if w > 0 and h > 0:
                        width, height = max(64, w), max(64, h)
                fmt = payload.get("format") or {}
                if isinstance(fmt, dict) and fmt.get("duration") is not None:
                    duration = max(0.0, float(fmt["duration"]))
            except (ValueError, TypeError):
                pass
        return width, height, duration

    meta = await asyncio.to_thread(_run)
    if cache_key is not None:
        if len(_VIDEO_META_CACHE) >= _VIDEO_META_CACHE_MAX:
            _VIDEO_META_CACHE.clear()
        _VIDEO_META_CACHE[cache_key] = meta
    return meta
