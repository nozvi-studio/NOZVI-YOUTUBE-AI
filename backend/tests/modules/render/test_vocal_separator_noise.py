"""The background track must not gain noise, clicks or level dips from the separation itself."""

from pathlib import Path
import subprocess

import numpy as np
import pytest

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.modules.render import vocal_separator as vs


class _Runner:
    """Model stand-in: a gain per chunk, plus optional noise that ignores the input sign."""

    device_name = "fake"

    def __init__(self, gains=(1.0,), noise: float = 0.0, max_batch_size: int = 1) -> None:
        self.gains = gains
        self.noise = noise
        self.max_batch_size = max_batch_size
        self._chunks: list[float] = []
        self._buffer = None

    def run_spec(self, spec_in):
        # The gain follows the chunk, not the call count: x and -x are the same chunk.
        key = float(np.abs(spec_in).sum(dtype=np.float64))
        if not self._chunks or not np.isclose(key, self._chunks[-1], rtol=1e-9):
            self._chunks.append(key)
        gain = self.gains[(len(self._chunks) - 1) % len(self.gains)] / vs.COMPENSATE
        noise = np.random.default_rng(1).normal(0, self.noise, spec_in.shape) if self.noise else 0.0
        # Like OpenVINO, every call returns the same output buffer.
        if self._buffer is None or self._buffer.shape != spec_in.shape:
            self._buffer = np.empty_like(spec_in)
        self._buffer[...] = spec_in * gain + noise
        return self._buffer


def _tone(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * vs.SAMPLE_RATE)) / vs.SAMPLE_RATE
    return np.tile(0.3 * np.sin(2 * np.pi * 440 * t), (2, 1)).astype(np.float32)


@pytest.mark.parametrize("batch", [1, 4])
def test_model_noise_that_ignores_the_signal_sign_is_cancelled(batch):
    chunk = _tone(6)[:, : vs.CHUNK_SAMPLES]
    outs = vs.separate_chunks_batch(_Runner(noise=20.0, max_batch_size=batch), [chunk, chunk * 0.5])
    inner = slice(vs.CHUNK_MARGIN, -vs.CHUNK_MARGIN)
    assert np.allclose(outs[0][:, inner], chunk[:, inner], atol=1e-3)
    assert np.allclose(outs[1][:, inner], chunk[:, inner] * 0.5, atol=1e-3)


def _separate(tmp_path: Path, monkeypatch, runner, srt: str | None) -> np.ndarray:
    ffmpeg = resolve_ffmpeg_bin()
    raw = ["-f", "f32le", "-ac", "2", "-ar", str(vs.SAMPLE_RATE)]
    src, out, srt_path = tmp_path / "in.wav", tmp_path / "out.m4a", None
    subprocess.run([ffmpeg, "-v", "error", *raw, "-i", "pipe:0", "-c:a", "pcm_f32le", str(src)],
                   input=_tone(18).T.astype("<f4").tobytes(), check=True)
    if srt:
        srt_path = tmp_path / "in.srt"
        srt_path.write_text(srt, encoding="utf-8")
    monkeypatch.setattr(vs, "ensure_model_downloaded", lambda: tmp_path / "model.onnx")
    monkeypatch.setattr(vs, "_get_ort_session", lambda *_: runner)
    vs._separate_video_audio_sync(src, out, duration_sec=18, srt_path=srt_path)
    pcm = subprocess.run([ffmpeg, "-v", "error", "-i", str(out), *raw, "pipe:1"], capture_output=True, check=True)
    return np.frombuffer(pcm.stdout, dtype="<f4").reshape(-1, 2)[:, 0]


def _level(audio: np.ndarray, start: int, ms: float) -> float:
    n = int(ms * vs.SAMPLE_RATE / 1000)
    return float(np.sqrt(np.mean(audio[start : start + n] ** 2)))


def test_level_does_not_dip_where_separation_stops_and_starts(tmp_path, monkeypatch):
    # Speech in the first and third chunk only, so the second one keeps the original sound.
    srt = "1\n00:00:01,000 --> 00:00:02,000\na\n\n2\n00:00:12,000 --> 00:00:13,000\nb\n"
    audio = _separate(tmp_path, monkeypatch, _Runner(), srt)
    assert audio.size == pytest.approx(18 * vs.SAMPLE_RATE, abs=2048)
    for boundary in (vs.CHUNK_STEP, 2 * vs.CHUNK_STEP):
        levels = [_level(audio, boundary + d, 5) for d in range(-882, 1764, 220)]
        assert min(levels) > 0.9 * 0.3 / np.sqrt(2)


def test_neighbouring_separated_chunks_are_blended_not_butt_joined(tmp_path, monkeypatch):
    # The model answers differently for each chunk; the level must glide, not jump.
    audio = _separate(tmp_path, monkeypatch, _Runner(gains=(1.0, 0.4)), None)
    b = vs.CHUNK_STEP
    before, middle, after = (_level(audio, b + int(ms * 44.1), 5) for ms in (-30, 7.5, 40))
    assert before == pytest.approx(0.3 / np.sqrt(2), rel=0.1)
    assert after == pytest.approx(0.12 / np.sqrt(2), rel=0.1)
    assert after * 1.3 < middle < before * 0.9
