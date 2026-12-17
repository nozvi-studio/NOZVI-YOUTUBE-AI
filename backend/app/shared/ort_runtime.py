"""Check whether ONNX Runtime can really run on CUDA in this process.

`get_available_providers()` only says the package was built with CUDA. When the CUDA
libraries are missing or have another major version, sessions silently run on the CPU, so
callers that pick a GPU slot must ask `cuda_ready()` instead.
"""

from __future__ import annotations

from contextlib import redirect_stdout, suppress
from functools import lru_cache
import io
import logging
import threading

logger = logging.getLogger(__name__)

_probe_lock = threading.Lock()


def _field(number: int, value: bytes | int) -> bytes:
    """Encode one protobuf field (all values here are shorter than 128 bytes)."""
    if isinstance(value, int):
        return bytes([number << 3, value])
    return bytes([number << 3 | 2, len(value)]) + value


def _identity_model() -> bytes:
    """Serialize a one-node ONNX model (float[1] -> Identity -> float[1])."""

    def _value(name: bytes) -> bytes:
        shape = _field(2, _field(1, _field(1, 1)))
        return _field(1, name) + _field(2, _field(1, _field(1, 1) + shape))

    node = _field(1, b"x") + _field(2, b"y") + _field(4, b"Identity")
    graph = _field(1, node) + _field(2, b"g") + _field(11, _value(b"x")) + _field(12, _value(b"y"))
    return _field(1, 8) + _field(7, graph) + _field(8, _field(2, 13))


@lru_cache(maxsize=1)
def _probe_cuda() -> bool:
    try:
        import onnxruntime as ort

        if "CUDAExecutionProvider" not in ort.get_available_providers():
            return False
        # Use the CUDA libraries shipped with PyTorch when no CUDA Toolkit is installed.
        if hasattr(ort, "preload_dlls"):
            with suppress(Exception), redirect_stdout(io.StringIO()):
                ort.preload_dlls()
        session = ort.InferenceSession(
            _identity_model(), providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
        )
        active = "CUDAExecutionProvider" in session.get_providers()
    except Exception as exc:
        logger.warning("ONNX Runtime CUDA probe failed: %s", exc)
        return False
    if not active:
        logger.warning(
            "onnxruntime-gpu is installed but CUDA did not load; using the CPU. "
            "Check the CUDA version required by the package (see requirements-onnx-gpu.txt)."
        )
    return active


def cuda_ready() -> bool:
    """Return True when an ONNX session actually runs on CUDA (probed once per process)."""
    with _probe_lock:
        return _probe_cuda()
