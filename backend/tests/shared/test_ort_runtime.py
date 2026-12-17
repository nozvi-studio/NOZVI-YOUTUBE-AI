"""`cuda_ready()` must report the device ONNX sessions really use."""

import sys
from types import SimpleNamespace

import onnxruntime
import pytest

from backend.app.modules.ocr import ocr_engine
from backend.app.modules.render import vocal_separator
from backend.app.shared import ort_runtime

CUDA, CPU = "CUDAExecutionProvider", "CPUExecutionProvider"


@pytest.fixture(autouse=True)
def _fresh_probe():
    ort_runtime._probe_cuda.cache_clear()
    yield
    ort_runtime._probe_cuda.cache_clear()


@pytest.mark.parametrize(
    ("listed", "active", "expected"),
    [([CPU], [CPU], False), ([CUDA, CPU], [CPU], False), ([CUDA, CPU], [CUDA, CPU], True)],
)
def test_device_follows_the_active_provider(monkeypatch, listed, active, expected):
    fake = SimpleNamespace(
        get_available_providers=lambda: listed,
        InferenceSession=lambda *_a, **_k: SimpleNamespace(get_providers=lambda: active),
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    assert ort_runtime.cuda_ready() is expected
    assert vocal_separator.uses_gpu_compute() is expected
    assert ocr_engine.uses_gpu_compute() is expected


def test_probe_error_means_cpu(monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("no CUDA")

    fake = SimpleNamespace(get_available_providers=lambda: [CUDA], InferenceSession=_boom)
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    assert ort_runtime.cuda_ready() is False


def test_probe_model_is_a_valid_onnx_model():
    session = onnxruntime.InferenceSession(
        ort_runtime._identity_model(), providers=["CPUExecutionProvider"]
    )
    import numpy as np

    assert session.run(None, {"x": np.array([3.0], dtype=np.float32)})[0].tolist() == [3.0]
