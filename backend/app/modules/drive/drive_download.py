"""Google Drive video download: parallel HTTP Range streams with single-stream resumable fallback."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
import os
from pathlib import Path
import random
import threading
from urllib.parse import quote, urljoin, urlparse

import httpx

from backend.app.core import config as config_module
from backend.app.modules.drive.drive_common import (
    GOOGLE_DRIVE_API_BASE,
    DriveAccessTokenExpiredError,
    DriveQuotaExceededError,
    DriveTokenRevokedError,
    _is_quota_error,
    validate_drive_outbound_url,
)


_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECT_HOPS = 5
_DOWNLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MiB
_PROGRESS_EMIT_BYTES = 2 * 1024 * 1024  # 2 MiB
_MAX_DOWNLOAD_RETRIES = 5
_PARALLEL_DOWNLOAD_MIN_BYTES = 50 * 1024 * 1024  # 50 MiB


class _ParallelRangeFallbackError(Exception):
    """Internal signal to fall back to single-stream download when server ignores Range."""


def _should_forward_bearer(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return host == "googleapis.com" or host.endswith(".googleapis.com")


def _parse_content_range_total(header_value: str | None) -> int | None:
    if not header_value or "/" not in header_value:
        return None
    total_part = header_value.rsplit("/", 1)[1].strip()
    if total_part.isdigit():
        return int(total_part)
    return None


async def _download_drive_file_parallel_ranges(
    *,
    access_token: str,
    base_url: str,
    dest_path: Path,
    total_size: int,
    num_streams: int,
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
    refresh_access_token: Callable[[], Awaitable[str]] | None = None,
) -> Path:
    """Download a large Google Drive file concurrently via bounded HTTP Range streams."""
    part_path = dest_path.with_name(f"{dest_path.name}.part")
    timeout = httpx.Timeout(connect=30.0, read=120.0, write=30.0, pool=30.0)
    limits = httpx.Limits(
        max_connections=num_streams + 2,
        max_keepalive_connections=num_streams + 2,
    )

    chunk_span = total_size // num_streams
    ranges: list[tuple[int, int]] = []
    for idx in range(num_streams):
        start = idx * chunk_span
        end = (total_size - 1) if idx == num_streams - 1 else ((idx + 1) * chunk_span - 1)
        if start <= end:
            ranges.append((start, end))

    def _init_part_file() -> None:
        with part_path.open("wb") as handle:
            handle.truncate(total_size)

    await asyncio.to_thread(_init_part_file)

    token_state = {"token": access_token, "refreshed": False}
    token_lock = asyncio.Lock()
    progress_lock = asyncio.Lock()
    file_lock = threading.Lock()
    progress_state = {"done": 0, "since_emit": 0, "emit_in_flight": False}

    try:
        with part_path.open("r+b") as handle:

            def _write_at(offset: int, payload: bytes) -> None:
                with file_lock:
                    handle.seek(offset)
                    handle.write(payload)

            async def _report_bytes(delta: int) -> None:
                if delta <= 0:
                    return
                async with progress_lock:
                    progress_state["done"] += delta
                    progress_state["since_emit"] += delta
                    should_emit = (
                        on_progress is not None
                        and not progress_state["emit_in_flight"]
                        and progress_state["since_emit"] >= _PROGRESS_EMIT_BYTES
                    )
                    done_snapshot = progress_state["done"]
                    if should_emit:
                        progress_state["since_emit"] = 0
                        progress_state["emit_in_flight"] = True
                if should_emit and on_progress is not None:
                    try:
                        await on_progress(done_snapshot, total_size)
                    finally:
                        async with progress_lock:
                            progress_state["emit_in_flight"] = False

            async with httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                limits=limits,
            ) as client:

                async def _download_range(start: int, end: int) -> None:
                    cursor = start
                    attempt = 0
                    while cursor <= end:
                        current_url = base_url
                        retry_after_refresh = False
                        try:
                            for _hop in range(_MAX_REDIRECT_HOPS + 1):
                                validate_drive_outbound_url(current_url)
                                headers: dict[str, str] = {
                                    "Range": f"bytes={cursor}-{end}",
                                }
                                if _should_forward_bearer(current_url):
                                    headers["Authorization"] = f"Bearer {token_state['token']}"

                                async with client.stream("GET", current_url, headers=headers) as resp:
                                    if resp.status_code in _REDIRECT_STATUSES:
                                        location = resp.headers.get("location")
                                        if not location:
                                            raise RuntimeError(
                                                "Google Drive trả về chuyển hướng không có đích đến hợp lệ."
                                            )
                                        current_url = validate_drive_outbound_url(
                                            urljoin(current_url, location)
                                        )
                                        continue

                                    if resp.status_code == 401:
                                        async with token_lock:
                                            if refresh_access_token is not None and not token_state["refreshed"]:
                                                token_state["token"] = await refresh_access_token()
                                                token_state["refreshed"] = True
                                                retry_after_refresh = True
                                                break
                                        raise DriveAccessTokenExpiredError(
                                            "Mã truy cập tạm thời Google Drive đã hết hạn khi tải file."
                                        )

                                    if resp.status_code == 404:
                                        raise FileNotFoundError(
                                            "Không tìm thấy file video trên Google Drive hoặc đã bị xóa."
                                        )
                                    if resp.status_code == 200:
                                        raise _ParallelRangeFallbackError(
                                            "Server ignored Range header"
                                        )
                                    if resp.status_code == 429 or resp.status_code >= 500:
                                        await resp.aread()
                                        raise httpx.HTTPStatusError(
                                            f"Transient Drive HTTP {resp.status_code}",
                                            request=resp.request,
                                            response=resp,
                                        )
                                    if _is_quota_error(resp):
                                        await resp.aread()
                                        raise DriveQuotaExceededError(
                                            "Google Drive đã hết hạn mức tải xuống cho file này. Vui lòng thử lại sau."
                                        )
                                    if resp.status_code != 206:
                                        raise httpx.HTTPStatusError(
                                            f"Drive parallel range failed with HTTP {resp.status_code}",
                                            request=resp.request,
                                            response=resp,
                                        )

                                    buf = bytearray()
                                    write_offset = cursor
                                    remaining = (end - cursor) + 1

                                    async for chunk in resp.aiter_bytes():
                                        if not chunk or remaining <= 0:
                                            continue
                                        if len(chunk) > remaining:
                                            chunk = chunk[:remaining]
                                        buf.extend(chunk)
                                        remaining -= len(chunk)
                                        if len(buf) >= _DOWNLOAD_CHUNK_BYTES:
                                            payload = bytes(buf)
                                            buf.clear()
                                            await asyncio.to_thread(_write_at, write_offset, payload)
                                            write_offset += len(payload)
                                            cursor = write_offset
                                            await _report_bytes(len(payload))
                                    if buf:
                                        payload = bytes(buf)
                                        buf.clear()
                                        await asyncio.to_thread(_write_at, write_offset, payload)
                                        write_offset += len(payload)
                                        cursor = write_offset
                                        await _report_bytes(len(payload))
                                    break
                            else:
                                raise RuntimeError(
                                    "Quá số lần chuyển hướng tối đa khi tải file từ Google Drive."
                                )

                            if retry_after_refresh:
                                continue
                            if cursor > end:
                                return
                            raise httpx.ReadError(
                                f"Incomplete range read: cursor={cursor} end={end}"
                            )
                        except (
                            DriveAccessTokenExpiredError,
                            DriveQuotaExceededError,
                            FileNotFoundError,
                            _ParallelRangeFallbackError,
                            ValueError,
                        ):
                            raise
                        except (httpx.HTTPError, OSError):
                            attempt += 1
                            if attempt >= _MAX_DOWNLOAD_RETRIES:
                                raise
                            backoff = min(2 ** (attempt - 1), 16) + random.uniform(0.1, 0.5)
                            await asyncio.sleep(backoff)

                await asyncio.gather(*(_download_range(s, e) for s, e in ranges))

            handle.flush()

        await asyncio.to_thread(os.replace, str(part_path), str(dest_path))
        if on_progress is not None:
            await on_progress(total_size, total_size)
        return dest_path
    except Exception:
        with suppress(OSError):
            part_path.unlink(missing_ok=True)
        raise


async def download_drive_file_resumable(
    access_token: str,
    file_id: str,
    dest_path: Path,
    expected_size: int,
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
    refresh_access_token: Callable[[], Awaitable[str]] | None = None,
) -> Path:
    """Download video file from Google Drive using parallel Range streams or single-stream resume."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    safe_file_id = quote(file_id, safe="")
    base_url = (
        f"{GOOGLE_DRIVE_API_BASE}/files/{safe_file_id}"
        "?alt=media&supportsAllDrives=true"
    )
    validate_drive_outbound_url(base_url)

    max_allowed_bytes = config_module.settings.MAX_UPLOAD_FILE_SIZE_GB * (1024**3)
    if expected_size > max_allowed_bytes:
        raise ValueError(
            f"Dung lượng file vượt quá giới hạn cho phép ({config_module.settings.MAX_UPLOAD_FILE_SIZE_GB} GB)."
        )

    downloaded = dest_path.stat().st_size if dest_path.exists() else 0
    if expected_size > 0 and downloaded > expected_size:
        dest_path.unlink(missing_ok=True)
        downloaded = 0

    parallel_streams = max(
        1, min(8, int(getattr(config_module.settings, "DRIVE_DOWNLOAD_PARALLEL_STREAMS", 1)))
    )
    if (
        parallel_streams > 1
        and expected_size >= _PARALLEL_DOWNLOAD_MIN_BYTES
        and downloaded == 0
    ):
        try:
            return await _download_drive_file_parallel_ranges(
                access_token=access_token,
                base_url=base_url,
                dest_path=dest_path,
                total_size=expected_size,
                num_streams=parallel_streams,
                on_progress=on_progress,
                refresh_access_token=refresh_access_token,
            )
        except _ParallelRangeFallbackError:
            pass

    total_size = expected_size if expected_size > 0 else 0
    current_token = access_token
    refreshed_at_current_offset = False
    last_error: Exception | None = None
    timeout = httpx.Timeout(connect=30.0, read=120.0, write=30.0, pool=30.0)

    async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as client:
        attempt = 0
        while attempt < _MAX_DOWNLOAD_RETRIES:
            current_url = base_url
            retry_with_refreshed_token = False
            try:
                for _hop in range(_MAX_REDIRECT_HOPS + 1):
                    validate_drive_outbound_url(current_url)
                    headers: dict[str, str] = {}
                    if _should_forward_bearer(current_url):
                        headers["Authorization"] = f"Bearer {current_token}"
                    if downloaded > 0:
                        headers["Range"] = f"bytes={downloaded}-"

                    async with client.stream("GET", current_url, headers=headers) as resp:
                        if resp.status_code in _REDIRECT_STATUSES:
                            location = resp.headers.get("location")
                            if not location:
                                raise RuntimeError(
                                    "Google Drive trả về chuyển hướng không có đích đến hợp lệ."
                                )
                            current_url = validate_drive_outbound_url(
                                urljoin(current_url, location)
                            )
                            continue

                        if resp.status_code == 401:
                            if refresh_access_token is not None and not refreshed_at_current_offset:
                                current_token = await refresh_access_token()
                                refreshed_at_current_offset = True
                                retry_with_refreshed_token = True
                                break
                            raise DriveAccessTokenExpiredError(
                                "Mã truy cập tạm thời Google Drive đã hết hạn khi tải file."
                            )
                        if _is_quota_error(resp):
                            await resp.aread()
                            raise DriveQuotaExceededError(
                                "Google Drive đã hết hạn mức tải xuống cho file này. Vui lòng thử lại sau."
                            )
                        if resp.status_code == 416 and total_size > 0 and downloaded >= total_size:
                            if on_progress:
                                await on_progress(downloaded, total_size)
                            return dest_path
                        if resp.status_code == 404:
                            raise FileNotFoundError(
                                "Không tìm thấy file video trên Google Drive hoặc đã bị xóa."
                            )
                        if resp.status_code not in (200, 206):
                            raise httpx.HTTPStatusError(
                                f"Drive download failed with HTTP {resp.status_code}",
                                request=resp.request,
                                response=resp,
                            )

                        # Reset local file if server ignored Range and returned full 200 stream
                        mode = "ab" if (resp.status_code == 206 and downloaded > 0) else "wb"
                        if mode == "wb":
                            downloaded = 0

                        content_len_hdr = resp.headers.get("content-length")
                        if resp.status_code == 206 and total_size == 0:
                            range_total = _parse_content_range_total(
                                resp.headers.get("content-range")
                            )
                            if range_total is not None and range_total > 0:
                                total_size = range_total

                        if content_len_hdr and content_len_hdr.isdigit():
                            stream_len = int(content_len_hdr)
                            if resp.status_code == 200:
                                total_size = stream_len
                            elif total_size == 0:
                                total_size = downloaded + stream_len

                        if total_size > max_allowed_bytes:
                            raise ValueError(
                                f"Dung lượng file vượt quá giới hạn cho phép ({config_module.settings.MAX_UPLOAD_FILE_SIZE_GB} GB)."
                            )

                        since_last_emit = 0
                        buf = bytearray()
                        with dest_path.open(mode) as handle:
                            async def _flush_buf() -> None:
                                nonlocal downloaded, refreshed_at_current_offset, since_last_emit
                                if not buf:
                                    return
                                payload = bytes(buf)
                                buf.clear()
                                if downloaded + len(payload) > max_allowed_bytes:
                                    raise ValueError(
                                        f"Dung lượng file vượt quá giới hạn cho phép ({config_module.settings.MAX_UPLOAD_FILE_SIZE_GB} GB)."
                                    )
                                write_task = asyncio.ensure_future(
                                    asyncio.to_thread(handle.write, payload)
                                )
                                try:
                                    await write_task
                                except asyncio.CancelledError:
                                    with suppress(Exception):
                                        await write_task
                                    raise
                                downloaded += len(payload)
                                refreshed_at_current_offset = False
                                since_last_emit += len(payload)
                                if on_progress and since_last_emit >= _PROGRESS_EMIT_BYTES:
                                    since_last_emit = 0
                                    await on_progress(downloaded, max(total_size, downloaded))

                            try:
                                async for chunk in resp.aiter_bytes():
                                    if not chunk:
                                        continue
                                    buf.extend(chunk)
                                    if len(buf) >= _DOWNLOAD_CHUNK_BYTES:
                                        await _flush_buf()
                                await _flush_buf()
                            except httpx.HTTPError:
                                with suppress(ValueError):
                                    await _flush_buf()
                                raise

                        if on_progress:
                            await on_progress(downloaded, max(total_size, downloaded))
                        return dest_path

                if retry_with_refreshed_token:
                    continue
                raise RuntimeError("Quá nhiều lượt chuyển hướng khi tải file từ Google Drive.")
            except (
                DriveTokenRevokedError,
                DriveAccessTokenExpiredError,
                DriveQuotaExceededError,
                FileNotFoundError,
                ValueError,
            ):
                raise
            except (httpx.HTTPError, OSError) as err:
                last_error = err
                attempt += 1
                if attempt >= _MAX_DOWNLOAD_RETRIES:
                    break
                await asyncio.sleep(min(2 ** (attempt - 1), 16))

    raise RuntimeError(
        "Không thể tải file video từ Google Drive sau nhiều lần thử lại."
    ) from last_error
