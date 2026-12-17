"""RapidOCR ONNX engine availability, process-wide cached engine, and OCR error types."""

from __future__ import annotations

import importlib.util
import logging
import threading
from typing import Any

import numpy as np

from backend.app.shared import hardware_policy, ort_runtime

logger = logging.getLogger(__name__)


_ocr_engine_lock = threading.Lock()
_ocr_engine_cache: tuple[int, Any] | None = None


class HardsubOcrError(RuntimeError):
    """Raised when Hardsub OCR extraction cannot start or fails."""


class HardsubOcrCancelled(Exception):
    """Raised cooperatively when OCR extraction is cancelled mid-video."""


# ONNX Runtime slows down past ~8 threads on these small inputs (measured on 24 cores:
# 18 threads took 49s where 6-8 threads took 17s for the same clip).
MAX_OCR_CPU_THREADS = 8
# RapidOCR upscales the shorter side to 736 px by default, which blows up thin subtitle
# strips: 320 px reads the same text 3-4x faster on 1080x1920 dramas.
DET_LIMIT_SIDE_LEN = 320


def is_ocr_available() -> bool:
    """Return True when `rapidocr_onnxruntime` is installed in the active Python env."""
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def uses_gpu_compute() -> bool:
    """Return True when OCR runs on CUDA (verified) or DirectML."""
    if ort_runtime.cuda_ready():
        return True
    try:
        import onnxruntime as ort

        return "DmlExecutionProvider" in ort.get_available_providers()
    except Exception:
        return False


def _get_rapidocr_engine(cpu_threads: int | None = None):
    """Return a cached process-wide RapidOCR ONNX engine."""
    global _ocr_engine_cache
    threads = max(
        1,
        int(
            cpu_threads
            if cpu_threads is not None
            else min(
                MAX_OCR_CPU_THREADS,
                hardware_policy.get_active_hardware_limits().whisper_cpu_threads,
            )
        ),
    )
    with _ocr_engine_lock:
        if _ocr_engine_cache is not None and _ocr_engine_cache[0] == threads:
            return _ocr_engine_cache[1]
        if not is_ocr_available():
            raise HardsubOcrError(
                "Chưa cài đặt thư viện đọc phụ đề trên video (rapidocr-onnxruntime)."
            )
        from rapidocr_onnxruntime import RapidOCR

        use_cuda = False
        use_dml = False
        try:
            import onnxruntime as ort

            providers = set(ort.get_available_providers())
            use_cuda = ort_runtime.cuda_ready()
            use_dml = (not use_cuda) and ("DmlExecutionProvider" in providers)
        except Exception:
            pass

        kwargs: dict[str, Any] = {
            "intra_op_num_threads": threads,
            "inter_op_num_threads": 1,
            "det_limit_side_len": DET_LIMIT_SIDE_LEN,
        }
        if use_cuda:
            kwargs["det_use_cuda"] = True
            kwargs["rec_use_cuda"] = True
            kwargs["cls_use_cuda"] = False
        elif use_dml:
            kwargs["det_use_dml"] = True
            kwargs["rec_use_dml"] = True
            kwargs["cls_use_dml"] = False

        try:
            engine = RapidOCR(**kwargs)
        except TypeError:
            engine = RapidOCR()
        _ocr_engine_cache = (threads, engine)
        logger.info(
            "Initialized RapidOCR engine (cuda=%s dml=%s cpu_threads=%d)",
            use_cuda,
            use_dml,
            threads,
        )
        return engine


def _run_engine(engine: Any, image: np.ndarray) -> Any:
    raw_out = engine(image)
    return raw_out[0] if isinstance(raw_out, tuple) else raw_out
