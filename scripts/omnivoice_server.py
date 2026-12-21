"""Standalone OmniVoice GPU HTTP server for NOZVI Studio remote TTS dubbing.

Run on any CUDA GPU machine, RunPod, or Google Colab:
    pip install -r backend/requirements-omnivoice.txt
    python scripts/omnivoice_server.py --host 0.0.0.0 --port 8880 --preload

Optional environment variables:
    OMNIVOICE_MODEL_ID=k2-fsa/OmniVoice
    OMNIVOICE_DEVICE=auto
    OMNIVOICE_NUM_STEP=16
    OMNIVOICE_API_KEY=<optional-shared-bearer-token>
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import inspect
import io
import logging
import os
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np
import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("omnivoice-server")

REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env", override=False)


HUB_MODEL_ID = "k2-fsa/OmniVoice"


class ModelNotFound(RuntimeError):
    """OMNIVOICE_MODEL_ID names a local folder that does not exist."""


def _looks_like_local_path(raw: str) -> bool:
    return (
        Path(raw).is_absolute()
        or raw.startswith((".", "/", "\\"))
        or "\\" in raw
        or raw.replace("\\", "/").startswith("models/")
    )


def resolve_model_id(raw: str, repo_root: Path) -> str:
    """Map OMNIVOICE_MODEL_ID to a local model folder or a HuggingFace repo id.

    A value that looks like a local path must exist: passing a missing path on would make
    from_pretrained treat it as a repo id and fail with an unrelated validation error.
    """
    raw = (raw or "").strip()
    local_default = repo_root / "models" / "omnivoice"
    if not raw or raw == HUB_MODEL_ID:
        if (local_default / "config.json").is_file():
            return str(local_default.resolve())
        return HUB_MODEL_ID
    if _looks_like_local_path(raw):
        candidate = Path(raw.replace("\\", "/"))
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        if candidate.is_dir():
            return str(candidate.resolve())
        raise ModelNotFound(
            f"Khong tim thay thu muc model OmniVoice: {candidate.resolve()}. "
            "Chay setup-nozvi.bat de tai model, hoac xoa dong OMNIVOICE_MODEL_ID trong .env."
        )
    return raw


SAMPLE_RATE = 24000
MODEL_ERROR: ModelNotFound | None = None
try:
    MODEL_ID = resolve_model_id(os.getenv("OMNIVOICE_MODEL_ID", ""), REPO_ROOT)
except ModelNotFound as _exc:
    MODEL_ID = ""
    MODEL_ERROR = _exc
DEVICE_PREF = os.getenv("OMNIVOICE_DEVICE", "auto").strip().lower() or "auto"
DEFAULT_NUM_STEP = max(4, min(64, int(os.getenv("OMNIVOICE_NUM_STEP", "16"))))
API_KEY = os.getenv("OMNIVOICE_API_KEY", "").strip()

app = FastAPI(title="NOZVI OmniVoice GPU Server")

_model: Any = None
_device_label: str = "uninitialized"
_infer_lock = asyncio.Lock()
_prompt_cache: dict[str, dict[str, Any]] = {}


def _verify_auth(authorization: str | None = Header(default=None)) -> None:
    if not API_KEY:
        return
    expected = f"Bearer {API_KEY}"
    if (authorization or "").strip() != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


def _load_model() -> Any:
    global _model, _device_label
    if _model is not None:
        return _model
    if MODEL_ERROR is not None:
        raise MODEL_ERROR

    # Hub kernels (liger-kernels/activation) need triton, which Windows lacks; disable globally
    # so both the main model and the audio tokenizer skip kernelize().
    os.environ.setdefault("USE_HUB_KERNELS", "0")
    is_local_dir = Path(MODEL_ID).is_dir()
    if is_local_dir:
        # Prevent HuggingFace Hub / transformers from fetching remote assets
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    import torch
    from omnivoice import OmniVoice

    def _best_cuda_dtype() -> Any:
        if hasattr(torch.backends, "cuda") and hasattr(torch.backends.cuda, "matmul"):
            torch.backends.cuda.matmul.allow_tf32 = True
        if hasattr(torch.backends, "cudnn"):
            torch.backends.cudnn.allow_tf32 = True
        if hasattr(torch.cuda, "is_bf16_supported") and torch.cuda.is_bf16_supported():
            return torch.bfloat16
        return torch.float16

    if DEVICE_PREF == "auto":
        if torch.cuda.is_available():
            device_map = "cuda:0"
            dtype = _best_cuda_dtype()
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            device_map = "mps"
            dtype = torch.float16
        else:
            device_map = "cpu"
            dtype = torch.float32
    elif DEVICE_PREF.startswith("cuda"):
        device_map = DEVICE_PREF
        dtype = _best_cuda_dtype()
    else:
        device_map = DEVICE_PREF
        dtype = torch.float32

    is_local_dir = Path(MODEL_ID).is_dir()
    logger.info(
        "Loading OmniVoice model %s on %s (%s, local_dir=%s)...",
        MODEL_ID,
        device_map,
        dtype,
        is_local_dir,
    )
    load_kwargs: dict[str, Any] = {
        "device_map": device_map,
        "dtype": dtype,
        # Hub kernels (liger-kernels) require triton, which is unavailable on Windows.
        "use_kernels": False,
    }
    if is_local_dir:
        load_kwargs["local_files_only"] = True
    try:
        _model = OmniVoice.from_pretrained(MODEL_ID, **load_kwargs)
    except TypeError:
        load_kwargs.pop("local_files_only", None)
        load_kwargs.pop("use_kernels", None)
        _model = OmniVoice.from_pretrained(MODEL_ID, **load_kwargs)
    _device_label = device_map
    logger.info("OmniVoice model ready on %s (default num_step=%d)", _device_label, DEFAULT_NUM_STEP)
    return _model


def _single_waveform_to_pcm16(audio: Any) -> bytes:
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().float().numpy()
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    return (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def _pcm16_to_wav_bytes(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return buf.getvalue()


def _register_voice_sync(ref_bytes: bytes, ref_text: str) -> str:
    model = _load_model()
    voice_id = hashlib.sha256(ref_bytes + b"\0" + ref_text.encode("utf-8")).hexdigest()[:24]
    if voice_id in _prompt_cache:
        return voice_id

    prompt = None
    if hasattr(model, "create_voice_clone_prompt"):
        with tempfile.TemporaryDirectory(prefix="omnivoice-reg-") as tmp_dir:
            ref_path = Path(tmp_dir) / "ref.wav"
            ref_path.write_bytes(ref_bytes)
            prompt_kwargs: dict[str, Any] = {"ref_audio": str(ref_path)}
            if ref_text:
                prompt_kwargs["ref_text"] = ref_text
            prompt = model.create_voice_clone_prompt(**prompt_kwargs)

    if len(_prompt_cache) >= 24:
        _prompt_cache.pop(next(iter(_prompt_cache)))
    _prompt_cache[voice_id] = {
        "prompt": prompt,
        "ref_bytes": ref_bytes,
        "ref_text": ref_text,
    }
    return voice_id


def _build_gen_kwargs(
    model: Any,
    *,
    text: Any,
    voice_entry: dict[str, Any] | None,
    ref_path: Path | None,
    ref_text: str,
    instruct: str,
    speed: float,
    duration: float | None,
    num_step: int,
) -> tuple[Any, dict[str, Any]]:
    gen_fn = getattr(model, "generate", None) or getattr(model, "synthesize", None)
    if gen_fn is None:
        raise RuntimeError("Installed omnivoice package does not expose generate() or synthesize().")
    params = inspect.signature(gen_fn).parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())

    kwargs: dict[str, Any] = {"text": text}
    if "num_step" in params or accepts_kwargs:
        kwargs["num_step"] = int(num_step)
    if duration is not None and ("duration" in params or accepts_kwargs):
        kwargs["duration"] = round(float(duration), 3)
    elif "speed" in params or accepts_kwargs:
        kwargs["speed"] = round(float(speed), 3)

    prompt = voice_entry.get("prompt") if voice_entry else None
    if prompt is not None and ("voice_clone_prompt" in params or accepts_kwargs):
        kwargs["voice_clone_prompt"] = prompt
    elif ref_path is not None:
        if "ref_audio" in params or accepts_kwargs:
            kwargs["ref_audio"] = str(ref_path)
        elif "reference_audio" in params:
            kwargs["reference_audio"] = str(ref_path)
        if ref_text:
            if "ref_text" in params or accepts_kwargs:
                kwargs["ref_text"] = ref_text
            elif "reference_text" in params:
                kwargs["reference_text"] = ref_text
    elif instruct and ("instruct" in params or accepts_kwargs):
        kwargs["instruct"] = instruct

    return gen_fn, kwargs


def _apply_seed(seed: int | None) -> None:
    if seed is None:
        return
    try:
        import torch

        torch.manual_seed(int(seed))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(int(seed))
    except Exception:
        pass


def _synthesize_single_sync(
    *,
    text: str,
    voice_id: str,
    ref_bytes: bytes | None,
    ref_text: str,
    instruct: str,
    speed: float,
    duration: float | None,
    num_step: int,
    seed: int | None = None,
) -> bytes:
    model = _load_model()
    _apply_seed(seed)
    voice_entry = _prompt_cache.get(voice_id) if voice_id else None
    if voice_entry is None and ref_bytes:
        vid = _register_voice_sync(ref_bytes, ref_text)
        voice_entry = _prompt_cache.get(vid)

    if voice_entry is not None and voice_entry.get("prompt") is None:
        with tempfile.TemporaryDirectory(prefix="omnivoice-ref-") as tmp_dir:
            ref_path = Path(tmp_dir) / "ref.wav"
            ref_path.write_bytes(voice_entry["ref_bytes"])
            gen_fn, kwargs = _build_gen_kwargs(
                model,
                text=text,
                voice_entry=voice_entry,
                ref_path=ref_path,
                ref_text=voice_entry.get("ref_text", ""),
                instruct=instruct,
                speed=speed,
                duration=duration,
                num_step=num_step,
            )
            audio = gen_fn(**kwargs)
    else:
        gen_fn, kwargs = _build_gen_kwargs(
            model,
            text=text,
            voice_entry=voice_entry,
            ref_path=None,
            ref_text=ref_text,
            instruct=instruct,
            speed=speed,
            duration=duration,
            num_step=num_step,
        )
        audio = gen_fn(**kwargs)

    if isinstance(audio, (list, tuple)):
        audio = audio[0]
    return _pcm16_to_wav_bytes(_single_waveform_to_pcm16(audio))


def _synthesize_batch_sync(
    *,
    texts: list[str],
    voice_id: str,
    instruct: str,
    speed: float,
    num_step: int,
    seed: int | None = None,
) -> list[bytes]:
    model = _load_model()
    voice_entry = _prompt_cache.get(voice_id) if voice_id else None
    if voice_id and voice_entry is None:
        raise KeyError("voice_id not found on server")

    # Try native GPU batched generation first (much faster on CUDA)
    if len(texts) > 1 and (voice_entry is None or voice_entry.get("prompt") is not None):
        try:
            _apply_seed(seed)
            gen_fn, kwargs = _build_gen_kwargs(
                model,
                text=texts,
                voice_entry=voice_entry,
                ref_path=None,
                ref_text="",
                instruct=instruct,
                speed=speed,
                duration=None,
                num_step=num_step,
            )
            outputs = gen_fn(**kwargs)
            if isinstance(outputs, (list, tuple)) and len(outputs) == len(texts):
                return [_single_waveform_to_pcm16(item) for item in outputs]
        except Exception as err:
            logger.warning("Batched OmniVoice call fell back to sequential: %s", err)

    results: list[bytes] = []
    for item_text in texts:
        wav_bytes = _synthesize_single_sync(
            text=item_text,
            voice_id=voice_id,
            ref_bytes=None,
            ref_text="",
            instruct=instruct,
            speed=speed,
            duration=None,
            num_step=num_step,
            seed=seed,
        )
        # Strip 44-byte WAV header for raw PCM
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            results.append(wf.readframes(wf.getnframes()))
    return results


class BatchCloneRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=32)
    voice_id: str = ""
    instruct: str = ""
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    num_step: int | None = Field(default=None, ge=4, le=64)
    seed: int | None = Field(default=None, ge=0, le=2147483647)


@app.get("/health", dependencies=[Depends(_verify_auth)])
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "model": MODEL_ID,
        "device": _device_label,
        "default_num_step": DEFAULT_NUM_STEP,
        "batch_supported": True,
        "cached_voices": len(_prompt_cache),
    }


@app.post("/v1/voices/register", dependencies=[Depends(_verify_auth)])
async def register_voice(
    ref_audio: UploadFile = File(...),
    ref_text: str = Form(""),
) -> dict[str, str]:
    ref_bytes = await ref_audio.read()
    if not ref_bytes:
        raise HTTPException(status_code=422, detail="ref_audio must not be empty")
    async with _infer_lock:
        try:
            voice_id = await asyncio.to_thread(
                _register_voice_sync,
                ref_bytes,
                (ref_text or "").strip(),
            )
        except Exception as exc:
            logger.exception("Voice registration failed")
            raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"voice_id": voice_id}


@app.post("/v1/audio/speech/clone", dependencies=[Depends(_verify_auth)])
async def clone_speech(
    text: str = Form(...),
    ref_audio: UploadFile | None = File(default=None),
    voice_id: str = Form(""),
    ref_text: str = Form(""),
    instruct: str = Form(""),
    speed: float = Form(1.0),
    duration: float | None = Form(None),
    num_step: int | None = Form(None),
    seed: int | None = Form(None),
) -> Response:
    clean_text = (text or "").strip()
    if not clean_text:
        raise HTTPException(status_code=422, detail="text must not be empty")
    ref_bytes = await ref_audio.read() if ref_audio is not None else None
    if ref_bytes is not None and len(ref_bytes) == 0:
        ref_bytes = None
    step_count = max(4, min(64, int(num_step or DEFAULT_NUM_STEP)))

    async with _infer_lock:
        try:
            wav_bytes = await asyncio.to_thread(
                _synthesize_single_sync,
                text=clean_text,
                voice_id=(voice_id or "").strip(),
                ref_bytes=ref_bytes,
                ref_text=(ref_text or "").strip(),
                instruct=(instruct or "").strip(),
                speed=max(0.5, min(2.0, float(speed))),
                duration=duration,
                num_step=step_count,
                seed=seed,
            )
        except Exception as exc:
            logger.exception("OmniVoice synthesis failed")
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return Response(content=wav_bytes, media_type="audio/wav")


@app.post("/v1/audio/speech/clone-batch", dependencies=[Depends(_verify_auth)])
async def clone_speech_batch(payload: BatchCloneRequest) -> dict[str, Any]:
    clean_texts = [(t or "").strip() for t in payload.texts]
    if any(not t for t in clean_texts):
        raise HTTPException(status_code=422, detail="all texts must be non-empty")
    step_count = max(4, min(64, int(payload.num_step or DEFAULT_NUM_STEP)))

    async with _infer_lock:
        try:
            pcm_list = await asyncio.to_thread(
                _synthesize_batch_sync,
                texts=clean_texts,
                voice_id=(payload.voice_id or "").strip(),
                instruct=(payload.instruct or "").strip(),
                speed=max(0.5, min(2.0, float(payload.speed))),
                num_step=step_count,
                seed=payload.seed,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="voice_id not found") from None
        except Exception as exc:
            logger.exception("OmniVoice batch synthesis failed")
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "sample_rate": SAMPLE_RATE,
        "clips_b64": [base64.b64encode(pcm).decode("ascii") for pcm in pcm_list],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NOZVI OmniVoice GPU HTTP server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8880)
    parser.add_argument("--preload", action="store_true", help="Load model at startup")
    args = parser.parse_args()
    if args.preload:
        try:
            _load_model()
        except ModelNotFound as exc:
            logger.error("%s", exc)
            sys.exit(1)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
