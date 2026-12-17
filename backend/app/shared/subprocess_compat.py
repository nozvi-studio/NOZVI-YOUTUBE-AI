"""Run child processes from async code on any event loop.

On Windows, `uvicorn --reload` (and some embedders) run the API on a `SelectorEventLoop`, which
does not implement `asyncio.create_subprocess_exec` (raises NotImplementedError). The worker uses
the default Proactor loop and is unaffected. `run_process` tries the native asyncio path first
and falls back to `subprocess.Popen` driven from a worker thread, keeping timeout and
cancellation semantics (the child is killed on timeout or task cancellation).
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import subprocess
from typing import Any, Mapping, Sequence

_NATIVE_SUBPROCESS_UNSUPPORTED = False


def _mark_unsupported() -> None:
    global _NATIVE_SUBPROCESS_UNSUPPORTED
    _NATIVE_SUBPROCESS_UNSUPPORTED = True


async def _run_native(
    cmd: Sequence[str],
    *,
    timeout: float | None,
    capture_stdout: bool,
    capture_stderr: bool,
    env: Mapping[str, str] | None,
    popen_kwargs: dict[str, Any],
) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if capture_stdout else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE if capture_stderr else asyncio.subprocess.DEVNULL,
        env=dict(env) if env is not None else None,
        **popen_kwargs,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            with suppress(Exception):
                await proc.wait()
    return int(proc.returncode or 0), out or b"", err or b""


async def _run_threaded(
    cmd: Sequence[str],
    *,
    timeout: float | None,
    capture_stdout: bool,
    capture_stderr: bool,
    env: Mapping[str, str] | None,
    popen_kwargs: dict[str, Any],
) -> tuple[int, bytes, bytes]:
    proc = subprocess.Popen(
        list(cmd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture_stdout else subprocess.DEVNULL,
        stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
        env=dict(env) if env is not None else None,
        **popen_kwargs,
    )
    try:
        out, err = await asyncio.wait_for(asyncio.to_thread(proc.communicate), timeout=timeout)
    except BaseException:
        # Timeout or cancellation: kill the child so the communicate() thread can finish.
        with suppress(OSError):
            proc.kill()
        raise
    return int(proc.returncode or 0), out or b"", err or b""


async def run_process(
    cmd: Sequence[str],
    *,
    timeout: float | None = None,
    capture_stdout: bool = True,
    capture_stderr: bool = True,
    env: Mapping[str, str] | None = None,
    **popen_kwargs: Any,
) -> tuple[int, bytes, bytes]:
    """Run `cmd` to completion and return (returncode, stdout, stderr).

    Raises `asyncio.TimeoutError` (after killing the child) when `timeout` elapses.
    """
    args = [str(part) for part in cmd]
    kwargs = dict(
        timeout=timeout,
        capture_stdout=capture_stdout,
        capture_stderr=capture_stderr,
        env=env,
        popen_kwargs=popen_kwargs,
    )
    if not _NATIVE_SUBPROCESS_UNSUPPORTED:
        try:
            return await _run_native(args, **kwargs)
        except NotImplementedError:
            _mark_unsupported()
    return await _run_threaded(args, **kwargs)
