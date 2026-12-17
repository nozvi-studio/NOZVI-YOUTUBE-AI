"""H.264 video encoder selection: aliases, labels, FFmpeg args, hardware auto-probe."""

from __future__ import annotations

import logging
import os
import subprocess

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin

logger = logging.getLogger(__name__)


_cached_video_encoder: str | None = None
VIDEO_ENCODER_CANDIDATES: tuple[str, ...] = (
    "h264_nvenc",
    "h264_qsv",
    "h264_amf",
    "libx264",
)
VIDEO_ENCODER_LABELS: dict[str, str] = {
    "h264_nvenc": "NVIDIA NVENC",
    "h264_qsv": "Intel Quick Sync",
    "h264_amf": "AMD AMF",
    "libx264": "CPU (x264)",
}
_ENCODER_ALIAS_MAP: dict[str, str] = {
    "nvenc": "h264_nvenc",
    "h264_nvenc": "h264_nvenc",
    "qsv": "h264_qsv",
    "h264_qsv": "h264_qsv",
    "amf": "h264_amf",
    "h264_amf": "h264_amf",
    "libx264": "libx264",
}


def normalize_video_encoder(encoder: str | None) -> str | None:
    if not encoder:
        return None
    cleaned = encoder.strip().lower()
    if cleaned == "auto":
        return None
    return _ENCODER_ALIAS_MAP.get(cleaned)


def video_encoder_label(encoder: str) -> str:
    resolved = _ENCODER_ALIAS_MAP.get((encoder or "").strip().lower(), "libx264")
    return VIDEO_ENCODER_LABELS.get(resolved, resolved)


def video_encoder_summary(encoder: str) -> str:
    resolved = _ENCODER_ALIAS_MAP.get((encoder or "").strip().lower(), "libx264")
    return f"1080p · H.264 ({video_encoder_label(resolved)}) · 24 fps"


def _hwaccel_decode_args(encoder: str) -> list[str]:
    resolved = _ENCODER_ALIAS_MAP.get((encoder or "").strip().lower(), "libx264")
    if resolved == "h264_nvenc":
        return ["-hwaccel", "cuda"]
    if resolved == "h264_qsv":
        return ["-hwaccel", "qsv"]
    if resolved == "h264_amf" and os.name == "nt":
        return ["-hwaccel", "d3d11va"]
    return []


def _video_encoder_args(encoder: str) -> list[str]:
    resolved = _ENCODER_ALIAS_MAP.get((encoder or "").strip().lower(), "libx264")
    if resolved == "h264_nvenc":
        preset = (getattr(settings, "RENDER_NVENC_PRESET", "p3") or "p3").strip().lower()
        if preset not in {"p1", "p2", "p3", "p4", "p5", "p6", "p7"}:
            preset = "p3"
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            preset,
            "-rc",
            "vbr",
            "-cq",
            "22",
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    if resolved == "h264_qsv":
        return [
            "-c:v",
            "h264_qsv",
            "-preset",
            "veryfast",
            "-global_quality",
            "22",
            "-pix_fmt",
            "nv12",
        ]
    if resolved == "h264_amf":
        return [
            "-c:v",
            "h264_amf",
            "-quality",
            "balanced",
            "-rc",
            "qvbr",
            "-qvbr_quality_level",
            "22",
            "-pix_fmt",
            "yuv420p",
        ]
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]


def _probe_video_encoder(encoder: str) -> bool:
    cmd = [
        resolve_ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x256:d=0.1",
        *_video_encoder_args(encoder),
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=10, check=False)
        return res.returncode == 0
    except Exception:
        return False


def detect_video_encoder(preferred_encoder: str | None = None) -> str:
    """Resolve H.264 encoder: env override -> machine preference -> auto-probe -> libx264."""
    global _cached_video_encoder
    env_pref = normalize_video_encoder(getattr(settings, "RENDER_VIDEO_ENCODER", "auto"))
    if env_pref is not None:
        return env_pref
    machine_pref = normalize_video_encoder(preferred_encoder)
    if machine_pref is not None:
        return machine_pref
    if _cached_video_encoder is not None:
        return _cached_video_encoder
    for candidate in ("h264_nvenc", "h264_qsv", "h264_amf"):
        if _probe_video_encoder(candidate):
            _cached_video_encoder = candidate
            logger.info("Detected hardware H.264 encoder for subtitle burn-in: %s", candidate)
            return candidate
    _cached_video_encoder = "libx264"
    return _cached_video_encoder
