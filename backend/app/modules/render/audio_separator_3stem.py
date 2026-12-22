"""Phase 3: 3-Stem Audio Separation client (Dialogue / Music / SFX) with GPU sidecar + 2-stem fallback.

Caches shared stems once per source video:
    data/<video_stem>/<video_stem>.music.m4a
    data/<video_stem>/<video_stem>.sfx.m4a
    data/<video_stem>/<video_stem>.dialogue.m4a   (optional original dialogue stem)
    data/<video_stem>/<video_stem>.sep3.json      (engine + deep clean metadata)

All target markets (KR, PH, EN, VI, ...) reuse the same cached stems.
When the GPU 3-stem sidecar (`AUDIO_SEP3_API_URL`) is not configured or unreachable,
`video_renderer.py` seamlessly falls back to `fast_2stem` (`UVR-MDX-NET-Inst_HQ_3.onnx`).
"""

from __future__ import annotations

import asyncio
import contextlib
import base64
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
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


class AudioSep3Error(Exception):
    """Raised when the 3-stem GPU separation sidecar fails."""


class AudioSep3Cancelled(AudioSep3Error):
    """The caller asked to stop (render cancelled); the sidecar job was cancelled too."""


@dataclass(frozen=True)
class ThreeStemPaths:
    music_path: Path
    sfx_path: Path
    dialogue_path: Path | None = None
    meta_path: Path | None = None


def _valid_stem(path: Path | None) -> bool:
    try:
        return path is not None and path.is_file() and path.stat().st_size > 1024
    except OSError:
        return False


def read_3stem_meta(paths: ThreeStemPaths) -> dict:
    if paths.meta_path is None:
        return {}
    try:
        data = json.loads(paths.meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def has_dialogue_stem(paths: ThreeStemPaths) -> bool:
    return _valid_stem(paths.dialogue_path)


def _data_dir() -> Path:
    raw = getattr(settings, "MEDIA_DATA_DIR", None)
    if raw:
        return Path(raw)
    return ROOT_DIR / "data"


def resolve_3stem_paths(
    file_name: str,
    folder_name: str | None = None,
    *,
    data_dir: Path | None = None,
) -> ThreeStemPaths:
    """Resolve deterministic per-video cache paths for 3-stem music + SFX outputs."""
    base = data_dir if data_dir is not None else _data_dir()
    video_dir = media_processor.resolve_video_data_dir(
        base,
        file_name,
        folder_name=folder_name,
    )
    stem = media_processor.sanitize_output_basename(file_name)
    return ThreeStemPaths(
        music_path=(video_dir / f"{stem}.music.m4a").resolve(),
        sfx_path=(video_dir / f"{stem}.sfx.m4a").resolve(),
        dialogue_path=(video_dir / f"{stem}.dialogue.m4a").resolve(),
        meta_path=(video_dir / f"{stem}.sep3.json").resolve(),
    )


def _cache_satisfies(paths: ThreeStemPaths, *, deep_clean: bool) -> bool:
    if not (_valid_stem(paths.music_path) and _valid_stem(paths.sfx_path)):
        return False
    # Compare against what was *requested*: a sidecar without the optional packages cannot do
    # better on a re-run, so retrying would only loop the separation forever.
    if deep_clean and not bool(read_3stem_meta(paths).get("deepCleanRequested")):
        return False
    return True


def has_cached_3stem(
    file_name: str,
    folder_name: str | None = None,
    *,
    data_dir: Path | None = None,
    deep_clean: bool = False,
) -> bool:
    """True when cached music + SFX exist (and were deep-cleaned, when `deep_clean` is asked)."""
    paths = resolve_3stem_paths(file_name, folder_name, data_dir=data_dir)
    return _cache_satisfies(paths, deep_clean=deep_clean)


def is_sep3_configured() -> bool:
    return bool((getattr(settings, "AUDIO_SEP3_API_URL", "") or "").strip())


def _is_local_sidecar_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


async def probe_sep3_health(
    api_url: str | None = None,
    api_key: str | None = None,
    *,
    timeout_sec: float = 3.0,
) -> dict | None:
    """Return health JSON if the 3-stem GPU sidecar is reachable, else None."""
    url = (api_url or getattr(settings, "AUDIO_SEP3_API_URL", "") or "").strip().rstrip("/")
    if not url:
        return None
    key = (api_key if api_key is not None else getattr(settings, "AUDIO_SEP3_API_KEY", "") or "").strip()
    headers = {"X-API-Key": key} if key else {}
    try:
        async with httpx.AsyncClient(timeout=timeout_sec) as client:
            resp = await client.get(f"{url}/health", headers=headers)
            if resp.status_code == 200:
                return resp.json()
    except Exception as exc:
        logger.debug("3-stem audio sidecar health probe failed (%s): %s", url, exc)
    return None


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.stem}.{os.getpid()}.tmp{target.suffix}")
    tmp.write_bytes(payload)
    os.replace(tmp, target)


def _raise_for_sidecar_status(resp: httpx.Response, *, ok: tuple[int, ...]) -> None:
    if resp.status_code in ok:
        return
    if resp.status_code == 503:
        with contextlib.suppress(ValueError, AttributeError):
            detail = resp.json().get("detail")
            if isinstance(detail, dict) and detail.get("code") == "ai_unavailable":
                raise AudioSep3Error(f"3-stem AI unavailable: {detail.get('reason') or 'unknown'}")
    raise AudioSep3Error(f"3-stem sidecar HTTP {resp.status_code}: {resp.text[:300]}")


async def _poll_job(
    client: httpx.AsyncClient,
    url: str,
    job_id: str,
    headers: dict[str, str],
    stall_sec: float,
    poll_interval_sec: float,
    progress_cb: Callable[[int], None] | None,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> dict:
    """Poll a sidecar job until it finishes; cancel it when it stalls, when `should_stop()` turns
    true, or when this task is cancelled.

    Progress is any change of state, phase or finished chunks. Time spent queued behind another
    sidecar job never counts as a stall.
    """
    job_url = f"{url}/jobs/{job_id}"

    async def _cancel() -> None:
        with contextlib.suppress(Exception):
            await client.delete(job_url, headers=headers)

    loop = asyncio.get_running_loop()
    last_marker: tuple | None = None
    last_change = loop.time()
    try:
        while True:
            await asyncio.sleep(poll_interval_sec)
            try:
                resp = await client.get(job_url, headers=headers)
            except httpx.HTTPError as exc:
                logger.debug("3-stem job poll failed (%s): %s", job_id, exc)
                resp = None
            if resp is not None:
                if resp.status_code == 404:
                    raise AudioSep3Error("3-stem sidecar lost the job (sidecar restarted?)")
                if resp.status_code == 200:
                    job = resp.json()
                    state = job.get("state")
                    if state == "done":
                        return job.get("result") or {}
                    if state in ("failed", "cancelled"):
                        raise AudioSep3Error(f"3-stem job {state}: {job.get('error') or ''}".strip())
                    marker = (state, job.get("phase"), int(job.get("chunksDone") or 0))
                    if marker != last_marker or state == "queued":
                        last_marker = marker
                        last_change = loop.time()
                        if progress_cb:
                            progress_cb(5 + int(job.get("progress") or 0) * 85 // 100)
            if should_stop is not None and await should_stop():
                await _cancel()
                raise AudioSep3Cancelled("render cancelled; 3-stem job cancelled")
            if loop.time() - last_change > stall_sec:
                await _cancel()
                raise AudioSep3Error(f"3-stem sidecar made no progress for {int(stall_sec)} s")
    except asyncio.CancelledError:
        await _cancel()
        raise


async def separate_3stem(
    video_path: Path,
    file_name: str,
    folder_name: str | None = None,
    *,
    api_url: str | None = None,
    api_key: str | None = None,
    data_dir: Path | None = None,
    progress_cb: Callable[[int], None] | None = None,
    deep_clean: bool = False,
    poll_interval_sec: float = 3.0,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> ThreeStemPaths:
    """Separate a video's audio into cached music / SFX (+ dialogue) stems via the GPU sidecar.

    A sidecar on this machine runs the separation as a background job that this function polls;
    it gives up only when the job makes no progress for `AUDIO_SEP3_TIMEOUT_SECONDS`.
    A cache produced without deep clean is rebuilt when `deep_clean=True` is requested.
    """
    paths = resolve_3stem_paths(file_name, folder_name, data_dir=data_dir)
    if _cache_satisfies(paths, deep_clean=deep_clean):
        if progress_cb:
            progress_cb(100)
        return paths

    url = (api_url or getattr(settings, "AUDIO_SEP3_API_URL", "") or "").strip().rstrip("/")
    if not url:
        raise AudioSep3Error("AUDIO_SEP3_API_URL is not configured")

    key = (api_key if api_key is not None else getattr(settings, "AUDIO_SEP3_API_KEY", "") or "").strip()
    stall_sec = float(getattr(settings, "AUDIO_SEP3_TIMEOUT_SECONDS", 900))
    headers = {"X-API-Key": key} if key else {}
    is_local = _is_local_sidecar_url(url)

    if progress_cb:
        progress_cb(5)

    async def _invoke_remote() -> dict:
        async with httpx.AsyncClient(timeout=max(60.0, stall_sec)) as client:
            with video_path.open("rb") as fh:
                resp = await client.post(
                    f"{url}/separate-3stem/upload",
                    files={"file": (video_path.name, fh, "application/octet-stream")},
                    data={"deepClean": "true" if deep_clean else "false", "wantDialogue": "true"},
                    headers=headers,
                )
            _raise_for_sidecar_status(resp, ok=(200,))
            return resp.json()

    async def _invoke_local_job() -> dict:
        job_body = {
            "videoPath": str(video_path.resolve()),
            "musicOutputPath": str(paths.music_path),
            "sfxOutputPath": str(paths.sfx_path),
            "dialogueOutputPath": str(paths.dialogue_path) if paths.dialogue_path else None,
            "deepClean": deep_clean,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{url}/jobs", json=job_body, headers=headers)
            _raise_for_sidecar_status(resp, ok=(200, 202))
            job_id = str(resp.json()["jobId"])
            return await _poll_job(
                client, url, job_id, headers, stall_sec, poll_interval_sec, progress_cb, should_stop
            )

    if is_local:
        async with resource_lanes.lanes.gpu_compute.hold(
            priority=resource_lanes.PRIORITY_TTS,
            label=f"sep3:{video_path.name}",
        ):
            payload = await _invoke_local_job()
    else:
        payload = await _invoke_remote()

    if progress_cb:
        progress_cb(90)

    # Sidecar may either write directly to shared local paths or return base64 payloads.
    music_b64 = payload.get("musicBase64")
    sfx_b64 = payload.get("sfxBase64")
    if isinstance(music_b64, str) and music_b64:
        await asyncio.to_thread(_atomic_write_bytes, paths.music_path, base64.b64decode(music_b64))
    if isinstance(sfx_b64, str) and sfx_b64:
        await asyncio.to_thread(_atomic_write_bytes, paths.sfx_path, base64.b64decode(sfx_b64))
    dialogue_b64 = payload.get("dialogueBase64")
    if isinstance(dialogue_b64, str) and dialogue_b64 and paths.dialogue_path is not None:
        await asyncio.to_thread(_atomic_write_bytes, paths.dialogue_path, base64.b64decode(dialogue_b64))
    elif paths.dialogue_path is not None and not payload.get("dialoguePath"):
        # A stale dialogue stem from an older run must not be mixed with new music/SFX.
        with contextlib.suppress(OSError):
            paths.dialogue_path.unlink(missing_ok=True)

    if not (
        paths.music_path.is_file()
        and paths.music_path.stat().st_size > 1024
        and paths.sfx_path.is_file()
        and paths.sfx_path.stat().st_size > 1024
    ):
        raise AudioSep3Error("3-stem sidecar completed without producing valid music.m4a and sfx.m4a")

    cleanup = payload.get("cleanup") if isinstance(payload.get("cleanup"), dict) else {}
    meta = {
        "engine": payload.get("engine"),
        "deepClean": bool(deep_clean and (cleanup.get("deepFilter") or cleanup.get("speechGate"))),
        "deepCleanRequested": deep_clean,
        "cleanup": cleanup,
        "dialogue": has_dialogue_stem(paths),
        "chunks": payload.get("chunks"),
    }
    if paths.meta_path is not None:
        await asyncio.to_thread(
            _atomic_write_bytes,
            paths.meta_path,
            json.dumps(meta, ensure_ascii=False).encode("utf-8"),
        )

    if progress_cb:
        progress_cb(100)
    return paths
