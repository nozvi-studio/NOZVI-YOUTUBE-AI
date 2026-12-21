"""Chunk planning and crossfade joining for long-audio 3-stem separation.

The sidecar processes audio in overlapping chunks so memory stays bounded by the chunk size, not
the video length. Each stem's chunk outputs are streamed to disk through an `OverlapJoiner`,
which linearly crossfades the overlapping samples of consecutive chunks.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf


def plan_chunks(n_samples: int, sample_rate: int, chunk_sec: float, overlap_sec: float) -> list[tuple[int, int]]:
    """Return `(start, stop)` sample ranges covering `[0, n_samples)`.

    Consecutive ranges share exactly `overlap` samples. When fewer than `overlap` new samples
    would remain after a chunk, that chunk is extended to the end instead of adding a tiny chunk.
    """
    chunk = max(1, int(round(chunk_sec * sample_rate)))
    overlap = max(0, int(round(overlap_sec * sample_rate)))
    if overlap >= chunk:
        raise ValueError("overlap must be shorter than the chunk")
    if n_samples <= chunk:
        return [(0, max(0, n_samples))]
    chunks: list[tuple[int, int]] = []
    start = 0
    while True:
        stop = min(start + chunk, n_samples)
        if 0 < n_samples - stop < overlap:
            stop = n_samples
        chunks.append((start, stop))
        if stop >= n_samples:
            return chunks
        start = stop - overlap


class OverlapJoiner:
    """Stream consecutive overlapping chunk outputs to a PCM_16 WAV with a linear crossfade."""

    def __init__(self, path: Path, sample_rate: int, channels: int, overlap: int) -> None:
        self._overlap = max(0, int(overlap))
        self._file = sf.SoundFile(str(path), mode="w", samplerate=int(sample_rate), channels=int(channels), subtype="PCM_16")
        self._tail: np.ndarray | None = None

    def push(self, block: np.ndarray) -> None:
        block = np.asarray(block, dtype=np.float32)
        if self._tail is not None and len(self._tail):
            m = min(len(self._tail), len(block))
            w = ((np.arange(m, dtype=np.float32) + 0.5) / float(m))[:, None]
            mixed = self._tail[:m] * (1.0 - w) + block[:m] * w
            block = np.concatenate([mixed, block[m:]], axis=0)
        keep = min(self._overlap, len(block))
        if len(block) > keep:
            self._file.write(np.clip(block[: len(block) - keep], -1.0, 1.0))
        self._tail = block[len(block) - keep :].copy()

    def close(self) -> None:
        if self._tail is not None and len(self._tail):
            self._file.write(np.clip(self._tail, -1.0, 1.0))
        self._tail = None
        self._file.close()
