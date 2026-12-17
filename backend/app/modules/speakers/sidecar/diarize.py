"""Run in a worker environment with pyannote.audio 4 and Community-1 access."""
import json
import os
from pathlib import Path
import sys
import wave

import numpy as np
import torch
from pyannote.audio import Pipeline


def main(wav, output):
    raw_threads = os.environ.get("NOZVI_DIARIZATION_THREADS")
    if raw_threads:
        try:
            torch.set_num_threads(max(1, int(raw_threads)))
        except (TypeError, ValueError):
            pass
    model = os.environ.get("DIARIZATION_MODEL") or "pyannote/speaker-diarization-community-1"
    pipeline = Pipeline.from_pretrained(model, token=os.environ.get("HF_TOKEN"))
    with wave.open(wav, "rb") as audio:
        waveform = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype("float32") / 32768
    result = pipeline({"waveform": torch.from_numpy(waveform).unsqueeze(0), "sample_rate": 16000})
    turns = [(round(turn.start * 1000), round(turn.end * 1000), label)
             for turn, label in result.speaker_diarization]
    Path(output).write_text(json.dumps(turns), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
