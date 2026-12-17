"""Male/Female probability + speaker embedding per character (ECAPA-TDNN gender model).

Model: JaesungHuh/voice-gender-classifier (MIT, see ecapa_gender.py). Run with an
interpreter that has torch, torchaudio, huggingface_hub and safetensors:

    python gender_id.py <audio.wav 16k mono> <spans.json> <out.json> <cache_dir>

spans.json: [{"id": 1, "spans": [[start_ms, end_ms], ...]}, ...]
out.json:   {"engine": "ecapa_gender", "model": ..., "device": "cuda"|"cpu",
             "people": {"1": {"probMale": 0.97, "segments": 4}}}

Each character uses up to 6 of its longest spans (0.6-8 s each); `probMale` is the
duration-weighted mean of the per-span softmax. Only the probability is returned: the
network's inner features are trained to separate genders, not individual voices, so the
backend clusters characters with CAM++ speaker embeddings instead.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import wave

# Run as a script, Python puts this folder first on sys.path; its worker modules
# (`state.py`, `machine.py`, ...) could shadow third-party imports, so drop it.
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if p and Path(p).resolve() != _HERE]

import numpy as np  # noqa: E402
import torch  # noqa: E402

_spec = importlib.util.spec_from_file_location("nozvi_ecapa_gender", _HERE / "ecapa_gender.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
ECAPA_gender = _module.ECAPA_gender

DEFAULT_MODEL = "JaesungHuh/voice-gender-classifier"
MIN_SPAN_SEC = 0.6
MAX_SPAN_SEC = 8.0
MAX_SPANS = 6


def _load_audio(path):
    with wave.open(str(path), "rb") as audio:
        rate = audio.getframerate()
        channels = audio.getnchannels()
        data = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype("float32") / 32768
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        import torchaudio.functional as AF

        data = AF.resample(torch.from_numpy(data), rate, 16000).numpy()
    return data


def _device():
    choice = (os.environ.get("GENDER_DEVICE") or "auto").strip().lower()
    if choice == "cpu" or not torch.cuda.is_available():
        return torch.device("cpu")
    return torch.device("cuda")


def main(wav, spans_file, output, cache_dir):
    threads = os.environ.get("NOZVI_DIARIZATION_THREADS")
    if threads:
        try:
            torch.set_num_threads(max(1, int(threads)))
        except (TypeError, ValueError):
            pass
    source = (os.environ.get("GENDER_MODEL") or DEFAULT_MODEL).strip()
    device = _device()
    model = ECAPA_gender.from_pretrained(source, cache_dir=str(cache_dir))
    model.eval().to(device)

    audio = _load_audio(wav)
    people = json.loads(Path(spans_file).read_text(encoding="utf-8"))
    result = {}
    for person in people:
        spans = sorted(person["spans"], key=lambda s: s[1] - s[0], reverse=True)[:MAX_SPANS]
        probs, weights = [], []
        for start, end in spans:
            a = int(start) * 16
            b = min(len(audio), a + int(min(int(end) - int(start), MAX_SPAN_SEC * 1000)) * 16)
            if b - a < MIN_SPAN_SEC * 16000:
                continue
            x = torch.from_numpy(np.ascontiguousarray(audio[a:b])).unsqueeze(0).to(device)
            with torch.no_grad():
                logits = model(x)
            p = torch.softmax(logits, dim=1)[0].detach().cpu().numpy()
            probs.append(float(p[0]))  # index 0 = male
            weights.append(b - a)
        if not probs:
            continue
        w = np.asarray(weights, dtype=np.float64)
        result[str(person["id"])] = {
            "probMale": round(float(np.dot(probs, w) / w.sum()), 4),
            "segments": len(probs),
        }
    Path(output).write_text(
        json.dumps({"engine": "ecapa_gender", "model": source, "device": device.type, "people": result}),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(*sys.argv[1:5])
