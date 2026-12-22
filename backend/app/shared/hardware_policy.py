"""Centralized 3-mode hardware resource policy (max, balanced, light).

Controls worker concurrency, FFmpeg/Whisper/diarization thread caps, and OS
process scheduling priority so users can choose between full throughput when
away from the machine, balanced multitasking, or light background rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import subprocess
import sys
from typing import Any, Literal

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is installed in runtime env
    psutil = None  # type: ignore[assignment]

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

HardwareMode = Literal["max", "balanced", "light"]
ProcessPriority = Literal["normal", "below_normal", "idle"]

VALID_HARDWARE_MODES: tuple[HardwareMode, ...] = ("max", "balanced", "light")
DEFAULT_HARDWARE_MODE: HardwareMode = "balanced"
# Light mode reads at most this many cues per OmniVoice batch (shorter GPU bursts).
LIGHT_OMNIVOICE_BATCH_SIZE = 6


@dataclass(frozen=True)
class HardwareLimits:
    mode: HardwareMode
    cpu_cores: int
    ram_gib: float
    max_concurrent_media_jobs: int
    ffmpeg_threads: int  # 0 means FFmpeg auto (use all available cores)
    whisper_cpu_threads: int
    asr_chunk_concurrency: int
    diarization_threads: int
    process_priority: ProcessPriority
    max_concurrent_render_jobs: int = 2
    worker_processes: int = 1
    gpu_compute_slots: int = 1
    cpu_heavy_slots: int = 1
    nvenc_render_slots: int = 2
    network_slots: int = 4
    mdx_cpu_threads: int = 4
    # GPU share: after each GPU lane turn of t seconds the lane stays idle t * ratio seconds.
    gpu_rest_ratio: float = 0.0
    omnivoice_batch_size: int = 8
    gpu_batches_in_flight: int = 1


_active_mode: HardwareMode = DEFAULT_HARDWARE_MODE
_applied_priority: ProcessPriority | None = None


def normalize_hardware_mode(raw: str | None) -> HardwareMode:
    value = (raw or "").strip().lower()
    if value in VALID_HARDWARE_MODES:
        return value  # type: ignore[return-value]
    return DEFAULT_HARDWARE_MODE


def get_host_hardware_info() -> tuple[int, float]:
    cpu_cores = max(1, int(os.cpu_count() or 4))
    ram_gib = 0.0
    if psutil is not None:
        try:
            ram_gib = round(psutil.virtual_memory().total / (1024 ** 3), 1)
        except Exception:
            ram_gib = 0.0
    return cpu_cores, ram_gib


def resolve_hardware_limits(
    mode: str | None,
    *,
    cpu_cores: int | None = None,
    ram_gib: float | None = None,
    base_max_jobs: int | None = None,
    base_max_render_jobs: int | None = None,
    worker_processes: int | None = None,
) -> HardwareLimits:
    normalized = normalize_hardware_mode(mode)
    detected_cores, detected_ram = get_host_hardware_info()
    cores = max(1, int(cpu_cores if cpu_cores is not None else detected_cores))
    total_ram = float(ram_gib if ram_gib is not None else detected_ram)
    workers = max(
        1,
        int(
            worker_processes
            if worker_processes is not None
            else getattr(settings, "WORKER_PROCESSES", 1)
        ),
    )
    configured_jobs = max(
        1,
        int(
            base_max_jobs
            if base_max_jobs is not None
            else getattr(settings, "MAX_CONCURRENT_MEDIA_JOBS", 2)
        ),
    )
    configured_render = max(
        1,
        int(
            base_max_render_jobs
            if base_max_render_jobs is not None
            else getattr(settings, "MAX_CONCURRENT_RENDER_JOBS", 2)
        ),
    )
    per_worker_cores = max(2, cores // workers) if workers > 1 else cores
    configured_batch = max(1, int(getattr(settings, "OMNIVOICE_BATCH_SIZE", 8)))

    if normalized == "max":
        max_jobs = max(
            configured_jobs,
            configured_render,
            min(4, max(2, cores // 3)),
        )
        max_render_jobs = min(configured_render, max_jobs)
        gpu_compute_slots = 1
        cpu_heavy_slots = 1
        nvenc_render_slots = min(2, max(1, configured_render))
        network_slots = 4
        mdx_cpu_threads = max(2, int(round(per_worker_cores * 0.75)))
        ffmpeg_threads = max(2, per_worker_cores // 3)
        whisper_threads = (
            max(4, int(round(cores * 0.75))) if workers == 1 else max(2, per_worker_cores)
        )
        asr_chunks = (
            min(3, max(2, cores // 4))
            if workers == 1
            else min(3, max(1, per_worker_cores // 2))
        )
        diarization_threads = (
            max(2, int(round(cores * 0.65)))
            if workers == 1
            else max(1, per_worker_cores // 2)
        )
        priority: ProcessPriority = "normal"
        gpu_rest_ratio = 0.0
        omnivoice_batch_size = configured_batch
        gpu_batches_in_flight = 3
    elif normalized == "light":
        max_jobs = 1
        max_render_jobs = 1
        gpu_compute_slots = 1
        cpu_heavy_slots = 1
        nvenc_render_slots = 1
        network_slots = 2
        mdx_cpu_threads = max(1, min(3, per_worker_cores // 4))
        ffmpeg_threads = max(1, min(2, per_worker_cores // 4))
        whisper_threads = max(1, min(3, per_worker_cores // 4))
        asr_chunks = 1
        diarization_threads = 1
        priority = "idle"
        gpu_rest_ratio = 1.0
        omnivoice_batch_size = min(configured_batch, LIGHT_OMNIVOICE_BATCH_SIZE)
        gpu_batches_in_flight = 1
    else:  # balanced
        max_jobs = min(2, max(configured_jobs, min(2, configured_render)))
        max_render_jobs = min(configured_render, max_jobs)
        gpu_compute_slots = 1
        cpu_heavy_slots = 1
        nvenc_render_slots = 1
        network_slots = 3
        mdx_cpu_threads = max(2, per_worker_cores // 2)
        ffmpeg_threads = max(2, per_worker_cores // 4)
        whisper_threads = max(2, min(6, per_worker_cores // 2))
        asr_chunks = 2 if workers <= 2 else 1
        diarization_threads = max(2, min(4, per_worker_cores // 3))
        priority = "below_normal"
        gpu_rest_ratio = 0.25
        omnivoice_batch_size = configured_batch
        gpu_batches_in_flight = 1

    return HardwareLimits(
        mode=normalized,
        cpu_cores=cores,
        ram_gib=total_ram,
        max_concurrent_media_jobs=max_jobs,
        ffmpeg_threads=ffmpeg_threads,
        whisper_cpu_threads=whisper_threads,
        asr_chunk_concurrency=asr_chunks,
        diarization_threads=diarization_threads,
        process_priority=priority,
        max_concurrent_render_jobs=max_render_jobs,
        worker_processes=workers,
        gpu_compute_slots=gpu_compute_slots,
        cpu_heavy_slots=cpu_heavy_slots,
        nvenc_render_slots=nvenc_render_slots,
        network_slots=network_slots,
        mdx_cpu_threads=mdx_cpu_threads,
        gpu_rest_ratio=gpu_rest_ratio,
        omnivoice_batch_size=omnivoice_batch_size,
        gpu_batches_in_flight=gpu_batches_in_flight,
    )


def get_active_hardware_mode() -> HardwareMode:
    return _active_mode


def get_active_hardware_limits() -> HardwareLimits:
    return resolve_hardware_limits(_active_mode)


def set_active_hardware_mode(
    mode: str | None,
    *,
    apply_priority: bool = True,
) -> HardwareLimits:
    global _active_mode
    normalized = normalize_hardware_mode(mode)
    changed = normalized != _active_mode
    _active_mode = normalized
    limits = resolve_hardware_limits(normalized)
    if apply_priority:
        apply_process_priority(limits.process_priority)
    if changed:
        logger.info(
            "Hardware limit mode updated: mode=%s workers=%d max_jobs=%d max_render=%d ffmpeg_threads=%d whisper_threads=%d asr_chunks=%d priority=%s",
            limits.mode,
            limits.worker_processes,
            limits.max_concurrent_media_jobs,
            limits.max_concurrent_render_jobs,
            limits.ffmpeg_threads,
            limits.whisper_cpu_threads,
            limits.asr_chunk_concurrency,
            limits.process_priority,
        )
    return limits


def apply_process_priority(priority: ProcessPriority) -> bool:
    """Adjust current OS process priority using psutil (Windows & POSIX)."""
    global _applied_priority
    if _applied_priority == priority:
        return True
    if psutil is None:
        return False
    try:
        proc = psutil.Process()
        if sys.platform == "win32":
            win_map = {
                "normal": getattr(psutil, "NORMAL_PRIORITY_CLASS", 0x00000020),
                "below_normal": getattr(
                    psutil, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000
                ),
                "idle": getattr(psutil, "IDLE_PRIORITY_CLASS", 0x00000040),
            }
            proc.nice(win_map[priority])
        else:
            posix_map = {
                "normal": 0,
                "below_normal": 10,
                "idle": 19,
            }
            proc.nice(posix_map[priority])
        _applied_priority = priority
        return True
    except Exception as exc:
        logger.debug("Could not adjust process priority to %s: %s", priority, exc)
        return False


def subprocess_priority_kwargs(
    priority: ProcessPriority | None = None,
) -> dict[str, Any]:
    """Return kwargs for subprocess/asyncio.create_subprocess_exec to set priority."""
    target = priority or get_active_hardware_limits().process_priority
    if sys.platform == "win32":
        flag_map = {
            "normal": getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0x00000020),
            "below_normal": getattr(
                subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000
            ),
            "idle": getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x00000040),
        }
        return {"creationflags": flag_map[target]}
    return {}


def ffmpeg_thread_args(threads: int | None = None) -> list[str]:
    """Return ['-threads', '<N>'] when a positive thread cap is active, else []."""
    count = (
        get_active_hardware_limits().ffmpeg_threads
        if threads is None
        else int(threads)
    )
    if count > 0:
        return ["-threads", str(count)]
    return []


@dataclass(frozen=True)
class GpuCapabilities:
    has_nvidia_gpu: bool
    gpu_name: str | None
    vram_gib: float
    cuda_available: bool
    ort_providers: tuple[str, ...]
    tensorrt_available: bool
    supports_gpu_inpaint: bool
    supports_gpu_3stem: bool
    supports_gpu_ocr: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "hasNvidiaGpu": self.has_nvidia_gpu,
            "gpuName": self.gpu_name,
            "vramGiB": self.vram_gib,
            "cudaAvailable": self.cuda_available,
            "ortProviders": list(self.ort_providers),
            "tensorrtAvailable": self.tensorrt_available,
            "supportsGpuInpaint": self.supports_gpu_inpaint,
            "supportsGpu3Stem": self.supports_gpu_3stem,
            "supportsGpuOcr": self.supports_gpu_ocr,
        }


_cached_gpu_caps: GpuCapabilities | None = None


def probe_gpu_capabilities(*, force_refresh: bool = False) -> GpuCapabilities:
    """Detect local NVIDIA VRAM, CUDA/DirectML/TensorRT providers, and GPU feature readiness."""
    global _cached_gpu_caps
    if _cached_gpu_caps is not None and not force_refresh:
        return _cached_gpu_caps

    gpu_name: str | None = None
    vram_gib = 0.0
    has_nvidia = False
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first_line = proc.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if parts and parts[0]:
                gpu_name = parts[0]
                has_nvidia = True
            if len(parts) >= 2:
                try:
                    vram_mib = float(parts[1])
                    vram_gib = round(vram_mib / 1024.0, 1)
                except ValueError:
                    vram_gib = 0.0
    except Exception:
        pass

    ort_providers: tuple[str, ...] = ()
    try:
        import onnxruntime as ort

        ort_providers = tuple(str(p) for p in ort.get_available_providers())
    except Exception:
        ort_providers = ()

    cuda_available = "CUDAExecutionProvider" in ort_providers
    if not cuda_available and has_nvidia:
        try:
            import ctranslate2

            cuda_available = int(ctranslate2.get_cuda_device_count()) > 0
        except Exception:
            pass
    if not cuda_available and has_nvidia:
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            pass

    tensorrt_available = "TensorrtExecutionProvider" in ort_providers
    if not tensorrt_available:
        try:
            import importlib.util

            tensorrt_available = importlib.util.find_spec("tensorrt") is not None
        except Exception:
            tensorrt_available = False

    heavy_gpu_ready = bool(has_nvidia and cuda_available and vram_gib >= 7.5)
    supports_gpu_ocr = bool(
        cuda_available
        or "CUDAExecutionProvider" in ort_providers
        or "DmlExecutionProvider" in ort_providers
    )

    _cached_gpu_caps = GpuCapabilities(
        has_nvidia_gpu=has_nvidia,
        gpu_name=gpu_name,
        vram_gib=vram_gib,
        cuda_available=cuda_available,
        ort_providers=ort_providers,
        tensorrt_available=tensorrt_available,
        supports_gpu_inpaint=heavy_gpu_ready,
        supports_gpu_3stem=heavy_gpu_ready,
        supports_gpu_ocr=supports_gpu_ocr,
    )
    return _cached_gpu_caps
