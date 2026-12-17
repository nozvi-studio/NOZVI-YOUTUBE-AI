"""Live runtime environment status probe for Admin Settings (Phase 1.3)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import platform
import shutil
import sys
from typing import Any

import httpx

from backend.app.core import ffmpeg_bin
from backend.app.core.config import settings
from backend.app.modules.render import audio_separator_3stem
from backend.app.shared import hardware_policy
from backend.app.modules.ocr import ocr_hardsub
from backend.app.modules.render import render_fonts
from backend.app.core.config import ROOT_DIR

_PROJECT_ROOT = ROOT_DIR
_DEFAULT_MANIFEST_PATH = _PROJECT_ROOT / "setup" / "bootstrap-manifest.json"


def _normalize_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def read_bootstrap_manifest(manifest_path: Path | None = None) -> dict[str, Any]:
    """Read setup/bootstrap-manifest.json defensively (handles PS 5.1 UTF-8 BOM & scalar arrays)."""
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    if not path.is_file():
        return {
            "present": False,
            "generatedAt": None,
            "pythonVersion": None,
            "extras": [],
            "requirementsCount": 0,
            "hashCheckedAll": False,
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Manifest root is not a JSON object")
    except Exception:
        return {
            "present": False,
            "generatedAt": None,
            "pythonVersion": None,
            "extras": [],
            "requirementsCount": 0,
            "hashCheckedAll": False,
        }

    py_info = raw.get("python") if isinstance(raw.get("python"), dict) else {}
    reqs = [r for r in _normalize_list(raw.get("requirements")) if isinstance(r, dict)]
    extras = [str(x).strip() for x in _normalize_list(raw.get("extras")) if str(x).strip()]
    return {
        "present": True,
        "generatedAt": str(raw.get("generatedAt") or "") or None,
        "pythonVersion": str(py_info.get("version") or "") or None,
        "extras": extras,
        "requirementsCount": len(reqs),
        "hashCheckedAll": bool(reqs) and all(bool(r.get("hashChecked")) for r in reqs),
    }


def _check_binary(bin_path: str, source: str) -> dict[str, Any]:
    candidate = Path(bin_path)
    if candidate.is_file():
        return {"available": True, "source": source, "path": str(candidate)}
    resolved = shutil.which(bin_path)
    return {
        "available": bool(resolved),
        "source": source,
        "path": resolved or bin_path,
    }


async def _probe_omnivoice_fast(timeout_sec: float = 2.5) -> dict[str, Any]:
    api_url = (getattr(settings, "OMNIVOICE_API_URL", "") or "").strip().rstrip("/")
    api_key = (getattr(settings, "OMNIVOICE_API_KEY", "") or "").strip()
    if api_url:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                resp = await client.get(f"{api_url}/health", headers=headers)
            if resp.status_code == 200:
                data = resp.json() if resp.content else {}
                return {
                    "configured": True,
                    "available": True,
                    "mode": "remote",
                    "device": data.get("device") if isinstance(data, dict) else None,
                }
        except Exception:
            pass
        return {
            "configured": True,
            "available": False,
            "mode": "remote",
            "device": None,
        }

    installed = importlib.util.find_spec("omnivoice") is not None
    return {
        "configured": installed,
        "available": installed,
        "mode": "local" if installed else "unconfigured",
        "device": None,
    }


async def _probe_sep3_fast(timeout_sec: float = 2.5) -> dict[str, Any]:
    configured = audio_separator_3stem.is_sep3_configured()
    if not configured:
        return {"configured": False, "available": False, "cuda": False}
    health = await audio_separator_3stem.probe_sep3_health(timeout_sec=timeout_sec)
    return {
        "configured": True,
        "available": health is not None,
        "cuda": bool(health.get("cuda")) if isinstance(health, dict) else False,
    }


async def collect_runtime_status(
    *,
    force_refresh: bool = False,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Collect a non-blocking snapshot of the local server runtime environment."""
    cpu_cores, ram_gib = await asyncio.to_thread(hardware_policy.get_host_hardware_info)
    gpu_caps = await asyncio.to_thread(
        hardware_policy.probe_gpu_capabilities, force_refresh=force_refresh
    )
    font_coverage = await asyncio.to_thread(render_fonts.describe_font_coverage)
    manifest = await asyncio.to_thread(read_bootstrap_manifest, manifest_path)

    ffmpeg_info = _check_binary(
        ffmpeg_bin.resolve_ffmpeg_bin(), ffmpeg_bin.get_ffmpeg_source()
    )
    ffprobe_info = _check_binary(
        ffmpeg_bin.resolve_ffprobe_bin(), ffmpeg_bin.get_ffprobe_source()
    )

    ocr_installed = ocr_hardsub.is_ocr_available()
    ocr_gpu = ocr_hardsub.uses_gpu_compute() if ocr_installed else False

    sep3_info, omnivoice_info = await asyncio.gather(
        _probe_sep3_fast(timeout_sec=2.5),
        _probe_omnivoice_fast(timeout_sec=2.5),
    )

    installed_fonts = sum(1 for item in font_coverage if item.get("installed"))
    missing_fonts = [
        str(item.get("family"))
        for item in font_coverage
        if not item.get("installed") and item.get("family")
    ]

    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)

    return {
        "checkedAt": datetime.now(timezone.utc).isoformat(),
        "os": f"{platform.system()} {platform.release()}",
        "python": {
            "version": platform.python_version(),
            "inVenv": in_venv,
            "executable": sys.executable,
        },
        "bootstrap": manifest,
        "hardware": {
            "cpuCores": int(cpu_cores),
            "ramGiB": round(float(ram_gib), 1),
            **gpu_caps.to_dict(),
        },
        "binaries": {
            "ffmpeg": ffmpeg_info,
            "ffprobe": ffprobe_info,
        },
        "services": {
            "ocr": {
                "available": ocr_installed,
                "gpu": ocr_gpu,
            },
            "sep3": sep3_info,
            "omnivoice": omnivoice_info,
        },
        "fonts": {
            "installed": installed_fonts,
            "total": len(font_coverage),
            "missingFamilies": missing_fonts,
        },
    }
