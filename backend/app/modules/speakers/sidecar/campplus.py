"""Offline speaker embeddings from 3D-Speaker CAM++, with Silero speech detection."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import wave

import numpy as np
import sherpa_onnx
from faster_whisper.vad import get_speech_timestamps, VadOptions

MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
CHECKSUM = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/" + MODEL


def weights(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MODEL
    if path.exists():
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == CHECKSUM:
                return path
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        with urlopen(URL, timeout=60) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response, out)
        with tmp.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != CHECKSUM:
                raise ValueError("Unexpected CAM++ checksum")
        tmp.replace(path)
        return path
    finally:
        tmp.unlink(missing_ok=True)


def infer(wav, directory):
    num_threads = max(1, int(os.environ.get("NOZVI_DIARIZATION_THREADS", "2") or "2"))
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(weights(directory)), num_threads=num_threads))
    windows = []
    for base, audio in audio_batches(wav):
        spans = get_speech_timestamps(audio, VadOptions(
            min_speech_duration_ms=180, min_silence_duration_ms=250, speech_pad_ms=40))
        for span in spans:
            start, end = span["start"], span["end"]
            # Center an overlapping context window on each decision interval.
            cuts = np.linspace(start, end, max(1, round((end-start)/16000)) + 1, dtype=int)
            for a, b in zip(cuts[:-1], cuts[1:]):
                left = max(start, min((a+b)//2 - 16000, end-32000))
                samples = audio[left:min(end, left+32000)]
                if len(samples) < 4800:
                    continue
                s = extractor.create_stream()
                s.accept_waveform(16000, samples)
                s.input_finished()
                if extractor.is_ready(s):
                    v = np.asarray(extractor.compute(s), dtype="float32")
                    windows.append(((base + int(a))//16, (base + int(b))//16, v / max(np.linalg.norm(v), 1e-8)))
    # Seed with long intervals, then assign short turns against all known centroids.
    centers = []
    for a, b, vector in sorted(windows, key=lambda w: w[1]-w[0], reverse=True):
        sims = [float(vector @ c / np.linalg.norm(c)) for c in centers]
        if sims and max(sims) >= 0.48:
            centers[int(np.argmax(sims))] += vector
        else:
            centers.append(vector.copy())
    turns = []
    if centers:
        normalized = np.stack([c / np.linalg.norm(c) for c in centers])
        for a, b, vector in windows:
            label = str(int(np.argmax(normalized @ vector)))
            if turns and turns[-1][2] == label and a-turns[-1][1] <= 120:
                turns[-1][1] = b
            else:
                turns.append([a,b,label])
    return turns


def audio_batches(wav):
    with wave.open(str(wav), "rb") as stream:
        frames = 16000 * 300
        for base in range(0, stream.getnframes(), frames):
            yield base, np.frombuffer(stream.readframes(frames), dtype="<i2").astype("float32") / 32768


if __name__ == "__main__":
    turns = infer(Path(sys.argv[1]), Path(sys.argv[3]))
    Path(sys.argv[2]).write_text(json.dumps(turns), encoding="utf-8")
