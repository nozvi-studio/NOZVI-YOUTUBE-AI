"""Pure ONNX Runtime vocal separation service (UVR MDX-Net Inst_HQ_3).

Extracts the background/instrumental audio track (music + SFX without original
vocals) once per source video and caches it at:
    data/<video_stem>/<video_stem>.instrumental.m4a

Runs with pure `onnxruntime` + `numpy` + FFmpeg pipes:
- Zero PyTorch dependency
- Streaming chunked STFT/iSTFT (< 150 MB RAM even for 2-hour videos)
- Thread caps and OS priority synchronized with `hardware_policy`
- Real-time progress callbacks and cooperative cancellation
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
import logging
import os
from pathlib import Path
import re
import subprocess
import threading
from typing import Any

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
import urllib.request
from uuid import UUID, uuid4

import numpy as np
import onnxruntime as ort

from backend.app.core.config import settings
from backend.app.core.file_lock import process_file_lock
from backend.app.shared import hardware_policy
from backend.app.shared import media_processor
from backend.app.shared import ort_runtime
from backend.app.core.config import ROOT_DIR

logger = logging.getLogger(__name__)

# UVR-MDX-NET-Inst_HQ_3.onnx hyperparameters
MODEL_FILENAME = "UVR-MDX-NET-Inst_HQ_3.onnx"
MODEL_DOWNLOAD_URLS: tuple[str, ...] = (
    "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Inst_HQ_3.onnx",
    "https://huggingface.co/seanghay/uvr_models/resolve/main/UVR-MDX-NET-Inst_HQ_3.onnx",
)
SAMPLE_RATE = 44100
CHANNELS = 2
N_FFT = 6144
HOP_LENGTH = 1024
DIM_F = 3072
DIM_T = 256
COMPENSATE = 1.022

# Number of samples represented by a single DIM_T-frame STFT chunk
CHUNK_SAMPLES = (DIM_T - 1) * HOP_LENGTH  # 261,120 samples (~5.92s at 44.1kHz)
CHUNK_MARGIN = 11025  # 0.25s overlap trimmed from each side (cuts overlap waste from 20.3% -> 9.2%)
CHUNK_STEP = CHUNK_SAMPLES - 2 * CHUNK_MARGIN  # 239,070 samples (~5.42s)
BOUNDARY_XFADE_SAMPLES = 882  # 20ms linear crossfade where two chunks meet
SILENCE_RMS_THRESHOLD = 0.0018  # ~ -55 dBFS
SRT_PAD_SEC = 0.40  # Safety margin around each SRT cue

_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)

_HANN_WINDOW = np.hanning(N_FFT + 1)[:-1].astype(np.float32)

_session_lock = threading.Lock()
_cached_runner: tuple[int, Any] | None = None
_model_download_lock = threading.Lock()
_task_locks: dict[str, asyncio.Lock] = {}


class _OpenVinoRunner:
    """Native OpenVINO inference runner (zero ORT bridge overhead; ~0.45s/chunk on Intel Iris Xe GPU)."""

    def __init__(self, compiled_model: Any, device_name: str) -> None:
        self._compiled = compiled_model
        self._request = compiled_model.create_infer_request()
        self.device_name = device_name
        self.max_batch_size = 1

    def run_spec(self, spec_in: np.ndarray) -> np.ndarray:
        self._request.infer({0: spec_in})
        return np.asarray(self._request.get_output_tensor(0).data, dtype=np.float32)


class _OrtRunner:
    """Fallback ONNX Runtime inference runner (CUDA or CPU)."""

    def __init__(self, session: ort.InferenceSession, device_name: str) -> None:
        self._session = session
        self._input_name = session.get_inputs()[0].name
        self.device_name = device_name
        # Batching does not speed this model up but costs VRAM: on an RTX 5060 Ti, batch 4
        # took 9.2 GB and batch 1 took 2.8 GB for the same run time.
        self.max_batch_size = 1

    def run_spec(self, spec_in: np.ndarray) -> np.ndarray:
        return self._session.run(None, {self._input_name: spec_in})[0]


class VocalSeparationError(Exception):
    """Raised when vocal separation fails or cannot download/load the model."""


class VocalSeparationCancelled(Exception):
    """Raised when vocal separation is cooperatively cancelled."""


def uses_gpu_compute() -> bool:
    """Return True when MDX separation really runs on CUDA."""
    return ort_runtime.cuda_ready()


def _data_dir() -> Path:
    raw = getattr(settings, "MEDIA_DATA_DIR", None)
    if raw:
        return Path(raw)
    return ROOT_DIR / "data"


def resolve_model_path() -> Path:
    return _data_dir() / ".models" / "mdx" / MODEL_FILENAME


def resolve_instrumental_path(
    file_name: str,
    folder_name: str | None = None,
    *,
    data_dir: Path | None = None,
) -> Path:
    """Resolve cached instrumental track path: data/<video_stem>/<video_stem>.instrumental.m4a."""
    base = data_dir if data_dir is not None else _data_dir()
    video_dir = media_processor.resolve_video_data_dir(base, file_name, folder_name=folder_name)
    stem = media_processor.sanitize_output_basename(file_name)
    return (video_dir / f"{stem}.instrumental.m4a").resolve()


def has_cached_instrumental(
    file_name: str,
    folder_name: str | None = None,
    *,
    data_dir: Path | None = None,
) -> bool:
    path = resolve_instrumental_path(file_name, folder_name, data_dir=data_dir)
    return path.is_file() and path.stat().st_size > 4096


def ensure_model_downloaded(model_path: Path | None = None) -> Path:
    """Download UVR-MDX-NET-Inst_HQ_3.onnx once if missing (cross-process safe)."""
    target = model_path or resolve_model_path()
    if target.is_file() and target.stat().st_size > 10_000_000:
        return target

    lock_file = target.parent / ".model_download.lock"
    with _model_download_lock, process_file_lock(lock_file):
        if target.is_file() and target.stat().st_size > 10_000_000:
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp")
        last_err: Exception | None = None
        for url in MODEL_DOWNLOAD_URLS:
            try:
                logger.info("Downloading vocal separation model from %s ...", url)
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "NOZVI-Studio/1.0"},
                )
                with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
                    while True:
                        buf = resp.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)
                if tmp.stat().st_size < 10_000_000:
                    raise VocalSeparationError("Tệp mô hình tách giọng tải về không đầy đủ.")
                os.replace(tmp, target)
                logger.info("Saved vocal separation model to %s (%d bytes)", target, target.stat().st_size)
                return target
            except Exception as exc:
                last_err = exc
                with suppress(OSError):
                    tmp.unlink(missing_ok=True)
                logger.warning("Model download failed from %s: %s", url, exc)

        raise VocalSeparationError(
            f"Không thể tải mô hình tách giọng nói gốc. Kiểm tra kết nối mạng và thử lại. ({last_err})"
        )


def _get_ort_session(model_path: Path, threads: int) -> Any:
    """Return a cached inference runner (Native OpenVINO GPU -> OpenVINO CPU -> ORT CUDA/CPU)."""
    global _cached_runner
    desired_threads = max(1, int(threads))
    with _session_lock:
        if _cached_runner is not None and _cached_runner[0] == desired_threads:
            return _cached_runner[1]

        ov_cache = model_path.parent / "ov_cache"
        ov_cache.mkdir(parents=True, exist_ok=True)

        # 1. Prefer CUDA if an NVIDIA GPU is present
        if ort_runtime.cuda_ready():
            try:
                opts = ort.SessionOptions()
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                cuda_options = {
                    "arena_extend_strategy": "kSameAsRequested",
                    "cudnn_conv_algo_search": "HEURISTIC",
                    "cudnn_conv_use_max_workspace": "0",
                    "do_copy_in_default_stream": True,
                }
                session = ort.InferenceSession(
                    str(model_path),
                    sess_options=opts,
                    providers=[("CUDAExecutionProvider", cuda_options), "CPUExecutionProvider"],
                )
                if "CUDAExecutionProvider" in session.get_providers():
                    runner: Any = _OrtRunner(session, "CUDA")
                    logger.info(
                        "Vocal separator initialized with CUDAExecutionProvider (max_batch=%d)",
                        runner.max_batch_size,
                    )
                    _cached_runner = (desired_threads, runner)
                    return runner
            except Exception as exc:
                logger.warning("CUDAExecutionProvider init failed: %s", exc)

        # 2. Prefer Native OpenVINO (Intel Iris Xe / Arc GPU FP16 -> Intel CPU)
        try:
            import openvino as ov  # type: ignore[import-not-found]

            core = ov.Core()
            core.set_property({"CACHE_DIR": str(ov_cache)})
            ov_devices = list(core.available_devices)
            model = core.read_model(str(model_path))
            model.reshape([1, 4, DIM_F, DIM_T])

            for dev in ("GPU", "CPU"):
                if dev not in ov_devices:
                    continue
                try:
                    props: dict[str, Any] = {"PERFORMANCE_HINT": "LATENCY"}
                    if dev == "CPU":
                        props["INFERENCE_NUM_THREADS"] = desired_threads
                    compiled = core.compile_model(model, dev, props)
                    runner = _OpenVinoRunner(compiled, f"OpenVINO-{dev}")
                    logger.info(
                        "Vocal separator initialized with native OpenVINO (device=%s)",
                        dev,
                    )
                    _cached_runner = (desired_threads, runner)
                    return runner
                except Exception as exc:
                    logger.warning("Native OpenVINO %s init failed: %s", dev, exc)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Native OpenVINO unavailable, falling back to ORT CPU: %s", exc)

        # 3. Fallback: ONNX Runtime CPU
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = desired_threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        runner = _OrtRunner(session, "ORT-CPU")
        logger.info(
            "Vocal separator initialized with CPUExecutionProvider (threads=%d)",
            desired_threads,
        )
        _cached_runner = (desired_threads, runner)
        return runner


def parse_srt_speech_intervals(
    srt_path: Path | None,
    *,
    pad_sec: float = SRT_PAD_SEC,
) -> list[tuple[float, float]] | None:
    """Parse an SRT file into sorted, merged (start_sec, end_sec) speech intervals."""
    if srt_path is None or not srt_path.is_file():
        return None
    try:
        text = srt_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    raw: list[tuple[float, float]] = []
    for m in _SRT_TIME_RE.finditer(text):
        sh, sm, ss, sms, eh, em, es, ems = m.groups()
        start = int(sh) * 3600 + int(sm) * 60 + int(ss) + int(sms.ljust(3, "0")[:3]) / 1000.0
        end = int(eh) * 3600 + int(em) * 60 + int(es) + int(ems.ljust(3, "0")[:3]) / 1000.0
        if end > start:
            raw.append((max(0.0, start - pad_sec), end + pad_sec))
    if not raw:
        return None
    raw.sort()
    merged: list[tuple[float, float]] = [raw[0]]
    for s, e in raw[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _interval_has_speech(
    intervals: list[tuple[float, float]] | None,
    start_sec: float,
    end_sec: float,
) -> bool:
    """Return True if [start_sec, end_sec] overlaps any speech interval (or if intervals is None)."""
    if intervals is None:
        return True
    lo, hi = 0, len(intervals) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        s, e = intervals[mid]
        if e < start_sec:
            lo = mid + 1
        elif s > end_sec:
            hi = mid - 1
        else:
            return True
    return False


def stft_mdx(stereo_chunk: np.ndarray) -> np.ndarray:
    """Compute MDX-Net 4-channel complex STFT tensor of shape (1, 4, DIM_F, DIM_T).

    Parameters
    ----------
    stereo_chunk:
        Float32 array of shape (2, CHUNK_SAMPLES).
    """
    pad = N_FFT // 2
    padded = np.pad(stereo_chunk, ((0, 0), (pad, pad)), mode="reflect")
    # Frame indices: 0, HOP_LENGTH, ..., (DIM_T - 1) * HOP_LENGTH
    stride_s = padded.strides[1]
    frames = np.lib.stride_tricks.as_strided(
        padded,
        shape=(CHANNELS, DIM_T, N_FFT),
        strides=(padded.strides[0], HOP_LENGTH * stride_s, stride_s),
    )
    windowed = frames * _HANN_WINDOW[None, None, :]
    spec = np.fft.rfft(windowed, n=N_FFT, axis=-1)  # (2, DIM_T, N_FFT//2 + 1)
    # Keep first DIM_F bins and transpose to (2, DIM_F, DIM_T)
    spec = np.transpose(spec[:, :, :DIM_F], (0, 2, 1))
    out = np.empty((1, 4, DIM_F, DIM_T), dtype=np.float32)
    out[0, 0] = spec[0].real
    out[0, 1] = spec[0].imag
    out[0, 2] = spec[1].real
    out[0, 3] = spec[1].imag
    return out


_ISTFT_PAD = N_FFT // 2
_ISTFT_TOTAL_LEN = CHUNK_SAMPLES + 2 * _ISTFT_PAD
_ISTFT_OFFSETS = (
    np.arange(DIM_T, dtype=np.int32)[:, None] * HOP_LENGTH
    + np.arange(N_FFT, dtype=np.int32)[None, :]
).ravel()
_ISTFT_WIN_SQ_TILE = np.tile(_HANN_WINDOW * _HANN_WINDOW, DIM_T).astype(np.float64)
_ISTFT_NORM = np.bincount(
    _ISTFT_OFFSETS,
    weights=_ISTFT_WIN_SQ_TILE,
    minlength=_ISTFT_TOTAL_LEN,
).astype(np.float32)
np.maximum(_ISTFT_NORM, 1e-8, out=_ISTFT_NORM)
_ISTFT_NORM_INV = (1.0 / _ISTFT_NORM).astype(np.float32)


def istft_mdx(spec_4ch: np.ndarray) -> np.ndarray:
    """Invert MDX-Net 4-channel complex STFT (1, 4, DIM_F, DIM_T) -> (2, CHUNK_SAMPLES)."""
    n_bins = N_FFT // 2 + 1
    full_spec = np.zeros((CHANNELS, n_bins, DIM_T), dtype=np.complex64)
    full_spec[0, :DIM_F, :] = spec_4ch[0, 0] + 1j * spec_4ch[0, 1]
    full_spec[1, :DIM_F, :] = spec_4ch[0, 2] + 1j * spec_4ch[0, 3]
    # Transpose to (2, DIM_T, n_bins) and inverse FFT
    time_frames = np.fft.irfft(np.transpose(full_spec, (0, 2, 1)), n=N_FFT, axis=-1).astype(np.float32)
    time_frames *= _HANN_WINDOW[None, None, :]

    flat_frames = time_frames.reshape(CHANNELS, -1)
    ch0 = np.bincount(_ISTFT_OFFSETS, weights=flat_frames[0], minlength=_ISTFT_TOTAL_LEN).astype(np.float32)
    ch1 = np.bincount(_ISTFT_OFFSETS, weights=flat_frames[1], minlength=_ISTFT_TOTAL_LEN).astype(np.float32)
    out = np.stack((ch0, ch1), axis=0)
    out *= _ISTFT_NORM_INV[None, :]
    return out[:, _ISTFT_PAD : _ISTFT_PAD + CHUNK_SAMPLES]


def _run_model(session: Any, spec_in: np.ndarray) -> np.ndarray:
    if hasattr(session, "run_spec"):
        return session.run_spec(spec_in)
    input_name = session.get_inputs()[0].name
    return session.run(None, {input_name: spec_in})[0]


def _run_model_denoised(session: Any, spec_in: np.ndarray) -> np.ndarray:
    """Run the model on the spectrum and on its negative, and keep only what follows the sign.

    MDX-Net adds a faint hiss of its own that stays the same when the input is negated, so
    subtracting the two passes removes it. This doubles the model time.
    """
    # The product is a new array: a runner may reuse its output buffer for the second pass.
    positive = _run_model(session, spec_in) * 0.5
    return positive - _run_model(session, -spec_in) * 0.5


def separate_chunk(session: Any, stereo_chunk: np.ndarray) -> np.ndarray:
    """Run one CHUNK_SAMPLES stereo block through MDX-Net and return instrumental."""
    inst = istft_mdx(_run_model_denoised(session, stft_mdx(stereo_chunk)))
    inst *= COMPENSATE
    np.clip(inst, -1.0, 1.0, out=inst)
    return inst


def separate_chunks_batch(session: Any, stereo_chunks: list[np.ndarray]) -> list[np.ndarray]:
    """Run a batch of CHUNK_SAMPLES stereo blocks when the runner supports dynamic GPU batching."""
    if not stereo_chunks:
        return []
    max_batch = int(getattr(session, "max_batch_size", 1) or 1)
    if len(stereo_chunks) == 1 or max_batch <= 1:
        return [separate_chunk(session, c) for c in stereo_chunks]
    try:
        batch_spec = np.concatenate([stft_mdx(c) for c in stereo_chunks], axis=0)
        spec_out = _run_model_denoised(session, batch_spec)
        results: list[np.ndarray] = []
        for idx in range(len(stereo_chunks)):
            inst = istft_mdx(spec_out[idx : idx + 1])
            inst *= COMPENSATE
            np.clip(inst, -1.0, 1.0, out=inst)
            results.append(inst)
        return results
    except Exception as exc:
        logger.warning(
            "Batched vocal separation failed (batch=%d, %s); falling back to batch=1",
            len(stereo_chunks),
            exc,
        )
        if hasattr(session, "max_batch_size"):
            session.max_batch_size = 1
        return [separate_chunk(session, c) for c in stereo_chunks]


def _separate_video_audio_sync(
    video_path: Path,
    output_path: Path,
    *,
    duration_sec: float | None = None,
    srt_path: Path | None = None,
    progress_cb: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> Path:
    """Stream stereo audio from video -> MDX-Net ONNX -> AAC M4A instrumental track.

    `checkpoint` runs before each chunk and may block to lend the GPU to other work.
    """
    if not video_path.is_file():
        raise VocalSeparationError("Không tìm thấy tệp video gốc để tách âm thanh.")

    model_path = ensure_model_downloaded()
    limits = hardware_policy.get_active_hardware_limits()
    ort_threads = max(2, getattr(limits, "mdx_cpu_threads", limits.whisper_cpu_threads))
    ffmpeg_threads = max(1, limits.ffmpeg_threads or 2)
    session = _get_ort_session(model_path, ort_threads)
    speech_intervals = parse_srt_speech_intervals(srt_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_name(
        f"{output_path.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp.m4a"
    )

    priority_kwargs = hardware_policy.subprocess_priority_kwargs(limits.process_priority)
    ffmpeg_bin = resolve_ffmpeg_bin()

    dec_cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        str(min(2, ffmpeg_threads)),
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        str(CHANNELS),
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "f32le",
        "pipe:1",
    ]
    enc_cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-threads",
        str(min(2, ffmpeg_threads)),
        "-f",
        "f32le",
        "-ac",
        str(CHANNELS),
        "-ar",
        str(SAMPLE_RATE),
        "-i",
        "pipe:0",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(tmp_out),
    ]

    est_total_samples = max(1, int((duration_sec or 0.0) * SAMPLE_RATE))
    dec_proc = subprocess.Popen(
        dec_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **priority_kwargs,
    )
    enc_proc = subprocess.Popen(
        enc_cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **priority_kwargs,
    )

    assert dec_proc.stdout is not None
    assert enc_proc.stdin is not None

    bytes_per_frame = CHANNELS * 4  # float32 stereo = 8 bytes/frame
    # Maintain a sliding stereo buffer starting with CHUNK_MARGIN leading zeros
    buf = np.zeros((CHANNELS, CHUNK_MARGIN), dtype=np.float32)
    processed_samples = 0
    last_reported_pct = -1
    eof = False
    # The previous chunk's own version of the samples right after its end.
    prev_tail: np.ndarray | None = None
    skipped_chunks = 0
    total_chunks = 0

    def _read_exact_frames(n_frames: int) -> np.ndarray:
        nonlocal eof
        target_bytes = n_frames * bytes_per_frame
        chunks: list[bytes] = []
        remaining = target_bytes
        while remaining > 0:
            data = dec_proc.stdout.read(remaining)  # type: ignore[union-attr]
            if not data:
                eof = True
                break
            chunks.append(data)
            remaining -= len(data)
        raw = b"".join(chunks)
        usable = (len(raw) // bytes_per_frame) * bytes_per_frame
        if usable == 0:
            return np.zeros((CHANNELS, 0), dtype=np.float32)
        arr = np.frombuffer(raw[:usable], dtype="<f4").reshape(-1, CHANNELS).T
        return arr.copy()

    try:
        max_batch = max(1, int(getattr(session, "max_batch_size", 1) or 1))
        pending_batch: list[tuple[np.ndarray, int, bool]] = []

        def _flush_pending_batch() -> None:
            nonlocal prev_tail, processed_samples, last_reported_pct
            if not pending_batch:
                return
            sep_indices = [idx for idx, item in enumerate(pending_batch) if item[2]]
            sep_outputs: dict[int, np.ndarray] = {}
            if sep_indices:
                sep_chunks = [pending_batch[idx][0] for idx in sep_indices]
                for idx, inst_chunk in zip(sep_indices, separate_chunks_batch(session, sep_chunks)):
                    sep_outputs[idx] = inst_chunk

            for idx, (chunk, emit_count, needs_sep) in enumerate(pending_batch):
                rendered = sep_outputs[idx] if needs_sep else chunk
                end = CHUNK_MARGIN + emit_count
                valid = rendered[:, CHUNK_MARGIN:end].copy()

                if prev_tail is not None:
                    xf = min(prev_tail.shape[1], emit_count)
                    fade = np.linspace(0.0, 1.0, xf, dtype=np.float32)[None, :]
                    valid[:, :xf] = prev_tail[:, :xf] * (1.0 - fade) + valid[:, :xf] * fade
                prev_tail = rendered[:, end : end + BOUNDARY_XFADE_SAMPLES].copy()

                interleaved = np.ascontiguousarray(valid.T, dtype="<f4")
                enc_proc.stdin.write(interleaved.tobytes())

                processed_samples += emit_count
                if progress_cb and duration_sec and duration_sec > 0:
                    pct = min(99, int((processed_samples / est_total_samples) * 100))
                    if pct != last_reported_pct:
                        last_reported_pct = pct
                        progress_cb(pct)
            pending_batch.clear()

        scheduled_samples = 0
        while True:
            if should_cancel and should_cancel():
                raise VocalSeparationCancelled("Tác vụ tách giọng gốc đã được tạm dừng.")
            if checkpoint is not None:
                checkpoint()

            # Refill buffer up to CHUNK_SAMPLES
            needed = CHUNK_SAMPLES - buf.shape[1]
            if needed > 0 and not eof:
                fresh = _read_exact_frames(needed)
                if fresh.shape[1] > 0:
                    buf = np.concatenate([buf, fresh], axis=1)

            available_real = buf.shape[1] - CHUNK_MARGIN
            if available_real <= 0:
                break

            if buf.shape[1] < CHUNK_SAMPLES:
                pad_right = CHUNK_SAMPLES - buf.shape[1]
                chunk = np.pad(buf, ((0, 0), (0, pad_right)), mode="constant")
                emit_count = min(CHUNK_STEP, available_real)
            else:
                chunk = buf[:, :CHUNK_SAMPLES].copy()
                emit_count = CHUNK_STEP

            valid_orig = chunk[:, CHUNK_MARGIN : CHUNK_MARGIN + emit_count]
            chunk_start_sec = scheduled_samples / SAMPLE_RATE
            chunk_end_sec = (scheduled_samples + emit_count) / SAMPLE_RATE
            scheduled_samples += emit_count

            rms = float(np.sqrt(np.mean(valid_orig * valid_orig))) if emit_count > 0 else 0.0
            needs_separation = rms >= SILENCE_RMS_THRESHOLD and _interval_has_speech(
                speech_intervals, chunk_start_sec, chunk_end_sec
            )
            total_chunks += 1
            if not needs_separation:
                skipped_chunks += 1

            pending_batch.append((chunk, emit_count, needs_separation))
            speech_in_batch = sum(1 for item in pending_batch if item[2])
            if speech_in_batch >= max_batch or len(pending_batch) >= max_batch * 2:
                _flush_pending_batch()

            if eof and available_real <= emit_count:
                break

            buf = buf[:, emit_count:]

        _flush_pending_batch()

        enc_proc.stdin.close()
        enc_stderr = enc_proc.stderr.read().decode("utf-8", errors="replace") if enc_proc.stderr else ""
        dec_stderr = dec_proc.stderr.read().decode("utf-8", errors="replace") if dec_proc.stderr else ""
        dec_rc = dec_proc.wait()
        enc_rc = enc_proc.wait()

        if dec_rc != 0:
            raise VocalSeparationError(f"Lỗi giải mã âm thanh video gốc: {dec_stderr.strip()[:240]}")
        if enc_rc != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 1024:
            raise VocalSeparationError(f"Lỗi lưu tệp nhạc nền sau tách giọng: {enc_stderr.strip()[:240]}")

        os.replace(tmp_out, output_path)
        logger.info(
            "Vocal separation finished: %s (%d/%d chunks bypassed via SRT/silence)",
            output_path.name,
            skipped_chunks,
            total_chunks,
        )
        if progress_cb:
            progress_cb(100)
        return output_path
    except Exception:
        with suppress(Exception):
            dec_proc.kill()
            dec_proc.wait(timeout=3)
        with suppress(Exception):
            enc_proc.kill()
            enc_proc.wait(timeout=3)
        with suppress(OSError):
            tmp_out.unlink(missing_ok=True)
        raise


def _separate_with_cross_process_lock(
    video_path: Path,
    out_path: Path,
    *,
    duration_sec: float | None = None,
    srt_path: Path | None = None,
    progress_cb: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    checkpoint: Callable[[], None] | None = None,
    force: bool = False,
) -> Path:
    """Serialize heavy GPU/CPU vocal separation across processes with double-checked cache."""
    gpu_lock = resolve_model_path().parent / ".gpu_separation.lock"
    with process_file_lock(gpu_lock):
        if not force and out_path.is_file() and out_path.stat().st_size > 4096:
            if progress_cb:
                progress_cb(100)
            return out_path
        return _separate_video_audio_sync(
            video_path,
            out_path,
            duration_sec=duration_sec,
            srt_path=srt_path,
            progress_cb=progress_cb,
            should_cancel=should_cancel,
            checkpoint=checkpoint,
        )


async def ensure_instrumental_track(
    task_id: UUID,
    video_path: Path,
    file_name: str,
    folder_name: str | None = None,
    *,
    duration_sec: float | None = None,
    srt_path: Path | None = None,
    progress_cb: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    checkpoint: Callable[[], None] | None = None,
    force: bool = False,
) -> Path:
    """Ensure cached instrumental track exists for a video, deduplicating across markets and processes."""
    key = str(task_id)
    lock = _task_locks.setdefault(key, asyncio.Lock())
    async with lock:
        out_path = resolve_instrumental_path(file_name, folder_name)
        if not force and out_path.is_file() and out_path.stat().st_size > 4096:
            if progress_cb:
                progress_cb(100)
            return out_path

        return await asyncio.to_thread(
            _separate_with_cross_process_lock,
            video_path,
            out_path,
            duration_sec=duration_sec,
            srt_path=srt_path,
            progress_cb=progress_cb,
            should_cancel=should_cancel,
            checkpoint=checkpoint,
            force=force,
        )
