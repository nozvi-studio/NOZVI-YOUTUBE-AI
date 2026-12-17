"""In-process (local GPU/CPU) OmniVoice runner."""

from __future__ import annotations

import inspect
import logging
import threading
from pathlib import Path
from typing import Any

import numpy as np

from backend.app.core.config import settings
from backend.app.modules.tts.tts_common import TtsEngineError

logger = logging.getLogger(__name__)


def _waveform_to_pcm16(audio: Any) -> bytes:
    if isinstance(audio, (list, tuple)):
        if not audio:
            raise TtsEngineError("OmniVoice không trả về dữ liệu âm thanh.")
        audio = audio[0]
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().float().numpy()
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if arr.size == 0:
        raise TtsEngineError("OmniVoice không trả về dữ liệu âm thanh.")
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * 32767.0).astype("<i2").tobytes()


class _LocalOmniVoiceRunner:
    """Lazy-loaded local k2-fsa/OmniVoice engine with per-reference voice prompt caching."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None
        self._model_id: str | None = None
        self._prompt_cache: dict[tuple[str, int, str], Any] = {}

    def _ensure_model(self) -> Any:
        model_id = settings.OMNIVOICE_MODEL_ID
        if self._model is not None and self._model_id == model_id:
            return self._model
        try:
            import torch
            from omnivoice import OmniVoice
        except ImportError as exc:
            raise TtsEngineError(
                "Máy hiện tại chưa cài gói OmniVoice cục bộ. Vui lòng cấu hình URL máy chủ OmniVoice (GPU) trong mục Thị trường."
            ) from exc

        requested_device = (settings.OMNIVOICE_DEVICE or "auto").strip().lower()
        if requested_device == "auto":
            if torch.cuda.is_available():
                device_map = "cuda:0"
                dtype = torch.float16
            elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                device_map = "mps"
                dtype = torch.float16
            else:
                device_map = "cpu"
                dtype = torch.float32
        elif requested_device.startswith("cuda"):
            device_map = requested_device
            dtype = torch.float16
        else:
            device_map = requested_device
            dtype = torch.float32

        logger.info("Loading local OmniVoice model %s on %s", model_id, device_map)
        self._model = OmniVoice.from_pretrained(model_id, device_map=device_map, dtype=dtype)
        self._model_id = model_id
        self._prompt_cache.clear()
        return self._model

    def _get_prompt(self, model: Any, ref_audio_path: Path, ref_text: str) -> Any:
        mtime_ns = ref_audio_path.stat().st_mtime_ns
        key = (str(ref_audio_path), mtime_ns, ref_text)
        cached = self._prompt_cache.get(key)
        if cached is not None:
            return cached
        if hasattr(model, "create_voice_clone_prompt"):
            kwargs: dict[str, Any] = {"ref_audio": str(ref_audio_path)}
            if ref_text:
                kwargs["ref_text"] = ref_text
            prompt = model.create_voice_clone_prompt(**kwargs)
            if len(self._prompt_cache) >= 16:
                self._prompt_cache.pop(next(iter(self._prompt_cache)))
            self._prompt_cache[key] = prompt
            return prompt
        return None

    def synthesize_pcm(
        self,
        *,
        text: str,
        ref_audio_path: Path | None,
        ref_text: str,
        instruct: str = "",
        speed: float,
        duration: float | None = None,
        seed: int | None = None,
        num_step: int | None = None,
    ) -> bytes:
        with self._lock:
            model = self._ensure_model()
            if seed is not None:
                try:
                    import torch

                    torch.manual_seed(int(seed))
                    if torch.cuda.is_available():
                        torch.cuda.manual_seed_all(int(seed))
                except Exception:
                    pass
            prompt = (
                self._get_prompt(model, ref_audio_path, ref_text)
                if ref_audio_path is not None
                else None
            )
            gen_fn = getattr(model, "generate", None) or getattr(model, "synthesize", None)
            if gen_fn is None:
                raise TtsEngineError("Phiên bản thư viện OmniVoice không tương thích.")
            sig = inspect.signature(gen_fn)
            params = sig.parameters
            accepts_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            kwargs: dict[str, Any] = {"text": text}
            step_val = int(num_step or settings.OMNIVOICE_NUM_STEP)
            if "num_step" in params or accepts_kwargs:
                kwargs["num_step"] = step_val
            if prompt is not None and ("voice_clone_prompt" in params or accepts_kwargs):
                kwargs["voice_clone_prompt"] = prompt
            elif ref_audio_path is not None:
                if "ref_audio" in params or accepts_kwargs:
                    kwargs["ref_audio"] = str(ref_audio_path)
                elif "reference_audio" in params:
                    kwargs["reference_audio"] = str(ref_audio_path)
                if ref_text:
                    if "ref_text" in params or accepts_kwargs:
                        kwargs["ref_text"] = ref_text
                    elif "reference_text" in params:
                        kwargs["reference_text"] = ref_text
            elif instruct and ("instruct" in params or accepts_kwargs):
                kwargs["instruct"] = instruct
            if duration is not None and ("duration" in params or accepts_kwargs):
                kwargs["duration"] = round(float(duration), 3)
            elif "speed" in params or accepts_kwargs:
                kwargs["speed"] = round(float(speed), 3)

            audio = gen_fn(**kwargs)
            return _waveform_to_pcm16(audio)


_LOCAL_OMNIVOICE = _LocalOmniVoiceRunner()
