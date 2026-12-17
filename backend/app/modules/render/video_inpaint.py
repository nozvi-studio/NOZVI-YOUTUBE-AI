"""Hardsub removal by AI inpainting through the GPU sidecar (`scripts/inpaint_server.py`).

The clean video is cached once per (source video, mask rectangle) and shared by every market:
    data/<video_dir>/<video_stem>.inpaint.<key>.mp4

The sidecar keeps the original audio track, so the renderer can still derive the original
dialogue from input 0. When the sidecar is not configured, unreachable, or reports
`insufficient_vram`, `video_renderer` falls back to the configured blur/box mask.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlparse

import httpx

from backend.app.core.config import settings
from backend.app.shared import media_processor
from backend.app.shared import resource_lanes
from backend.app.core.config import ROOT_DIR

logger = logging.getLogger(__name__)

INPAINT_CACHE_INFIX = ".inpaint."
_MIN_OUTPUT_BYTES = 4096


class InpaintError(Exception):
    """Inpainting failed; `code` mirrors the sidecar error code when available."""

    def __init__(self, message: str, code: str = "inpaint_failed") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MaskRect:
    x: int
    y: int
    w: int
    h: int

    def to_json(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


def compute_mask_rect(
    source_width: int,
    source_height: int,
    *,
    margin_bottom_pct: float,
    mask_height_pct: float,
) -> MaskRect:
    """Full-width hardsub band in source pixels (same geometry as the blur/box mask)."""
    w = max(2, int(source_width) - (int(source_width) % 2))
    h_src = max(2, int(source_height))
    mask_h = max(16, min(h_src, int(round(h_src * float(mask_height_pct) / 100.0))))
    mask_h -= mask_h % 2
    margin_b = max(0, min(h_src - mask_h, int(round(h_src * float(margin_bottom_pct) / 100.0))))
    y = max(0, h_src - margin_b - mask_h)
    y -= y % 2
    return MaskRect(0, y, w, mask_h)


def _data_dir() -> Path:
    raw = getattr(settings, "MEDIA_DATA_DIR", None)
    return Path(raw) if raw else ROOT_DIR / "data"


def cache_key(rect: MaskRect) -> str:
    return hashlib.sha1(json.dumps(rect.to_json(), sort_keys=True).encode("utf-8")).hexdigest()[:10]


def resolve_inpaint_cache_path(
    file_name: str,
    folder_name: str | None,
    rect: MaskRect,
    *,
    data_dir: Path | None = None,
) -> Path:
    base = data_dir if data_dir is not None else _data_dir()
    video_dir = media_processor.resolve_video_data_dir(base, file_name, folder_name=folder_name)
    stem = media_processor.sanitize_output_basename(file_name)
    return (video_dir / f"{stem}{INPAINT_CACHE_INFIX}{cache_key(rect)}.mp4").resolve()


def has_cached_inpaint(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size >= _MIN_OUTPUT_BYTES
    except OSError:
        return False


def is_inpaint_configured() -> bool:
    return bool((getattr(settings, "INPAINT_API_URL", "") or "").strip())


def _api_url() -> str:
    return (getattr(settings, "INPAINT_API_URL", "") or "").strip().rstrip("/")


def _headers() -> dict[str, str]:
    key = (getattr(settings, "INPAINT_API_KEY", "") or "").strip()
    return {"X-API-Key": key} if key else {}


def _is_local_sidecar_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


async def probe_inpaint_health(*, timeout_sec: float = 3.0) -> dict | None:
    url = _api_url()
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout_sec) as client:
            resp = await client.get(f"{url}/health", headers=_headers())
            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("Inpaint sidecar health probe failed (%s): %s", url, exc)
    return None


def _error_from_response(resp: httpx.Response) -> InpaintError:
    code = "inpaint_failed"
    message = resp.text[:300]
    try:
        detail = resp.json().get("detail")
        if isinstance(detail, dict):
            code = str(detail.get("code") or code)
            message = str(detail.get("message") or message)
        elif isinstance(detail, str):
            message = detail
    except Exception:
        pass
    return InpaintError(f"Inpaint sidecar HTTP {resp.status_code}: {message}", code=code)


async def ensure_inpainted_video(
    video_path: Path,
    file_name: str,
    folder_name: str | None,
    rect: MaskRect,
    *,
    allow_cpu_fallback: bool = False,
    progress_cb: Callable[[int], None] | None = None,
) -> Path:
    """Return the cached hardsub-free video, creating it through the sidecar when missing."""
    target = resolve_inpaint_cache_path(file_name, folder_name, rect)
    if has_cached_inpaint(target):
        if progress_cb:
            progress_cb(100)
        return target

    url = _api_url()
    if not url:
        raise InpaintError("INPAINT_API_URL is not configured", code="not_configured")
    timeout_sec = max(60, int(getattr(settings, "INPAINT_TIMEOUT_SECONDS", 3600)))
    if progress_cb:
        progress_cb(5)

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if _is_local_sidecar_url(url):
            async with resource_lanes.lanes.gpu_compute.hold(
                priority=resource_lanes.PRIORITY_TTS,
                label=f"inpaint:{video_path.name}",
            ):
                async with httpx.AsyncClient(timeout=timeout_sec) as client:
                    resp = await client.post(
                        f"{url}/inpaint",
                        json={
                            "videoPath": str(video_path.resolve()),
                            "outputPath": str(target),
                            "mask": rect.to_json(),
                            "allowCpuFallback": allow_cpu_fallback,
                        },
                        headers=_headers(),
                    )
                    if resp.status_code != 200:
                        raise _error_from_response(resp)
        else:
            tmp = target.with_name(f"{target.stem}.{os.getpid()}.part")
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                with video_path.open("rb") as fh:
                    async with client.stream(
                        "POST",
                        f"{url}/inpaint/upload",
                        files={"file": (video_path.name, fh, "application/octet-stream")},
                        data={
                            "mask": json.dumps(rect.to_json()),
                            "allowCpuFallback": "true" if allow_cpu_fallback else "false",
                        },
                        headers=_headers(),
                    ) as resp:
                        if resp.status_code != 200:
                            await resp.aread()
                            raise _error_from_response(resp)
                        with tmp.open("wb") as out:
                            async for chunk in resp.aiter_bytes():
                                out.write(chunk)
            os.replace(tmp, target)
    except httpx.HTTPError as exc:
        raise InpaintError(f"Inpaint sidecar unreachable: {exc}", code="unreachable") from exc

    if not has_cached_inpaint(target):
        raise InpaintError("Inpaint sidecar finished without a valid output video", code="no_output")
    if progress_cb:
        progress_cb(100)
    return target
