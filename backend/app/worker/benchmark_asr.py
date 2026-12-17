"""Isolated local inference process for a single benchmark level."""
import asyncio
import json
from pathlib import Path
import sys
import time

from backend.app.modules.asr.asr_provider import build_asr_provider
from backend.app.shared.media_processor import ChunkTranscript, render_srt_from_chunks


async def measure(folder: Path, count: int):
    source = Path(__file__).with_name("benchmark_sample.mp4")
    provider = build_asr_provider(provider="faster_whisper", semaphore=asyncio.Semaphore(count))
    # Each concurrent inference needs an execution slot in the shared CTranslate2 model.
    provider.num_workers = count

    async def transcribe(index):
        transcript = await provider.transcribe_chunk(source, "en")
        subtitles = render_srt_from_chunks([ChunkTranscript(0, 0, 7320, transcript)])
        if not subtitles.strip():
            raise ValueError("Empty transcript")
        (folder / f"speech-{index}.srt").write_text(subtitles, encoding="utf-8")

    await transcribe(0)
    timings = []
    for _ in range(2):
        started = time.monotonic()
        await asyncio.gather(*(transcribe(i) for i in range(count)))
        timings.append(time.monotonic() - started)
    return max(timings)


if __name__ == "__main__":
    print(json.dumps(asyncio.run(measure(Path(sys.argv[1]), int(sys.argv[2])))))
