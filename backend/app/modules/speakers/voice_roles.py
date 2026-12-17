"""Suggest a dubbing role from voiced audio; 0 means manual review."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import wave

import numpy as np
import parselmouth

from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin

MODE = "two-roles-v1"
VOICES = {"1": "male", "2": "female"}
LABELS = {1: "Giọng nam", 2: "Giọng nữ"}
UNKNOWN = "Cần nghe lại để chọn giọng đọc"
UNCLEAR_SPEAKER = "Chưa xác định rõ người nói"


def sanitize_warnings(speaker, warnings):
    if speaker in (1, 2):
        return [w for w in warnings if w not in (UNKNOWN, UNCLEAR_SPEAKER)]
    return list(warnings)


def classify(samples, rate):
    if len(samples) < rate * 0.25:
        return 0
    pitch = parselmouth.Sound(samples, sampling_frequency=rate).to_pitch_ac(
        time_step=0.02, pitch_floor=65, pitch_ceiling=450)
    frequencies = pitch.selected_array["frequency"]
    voiced = frequencies[frequencies > 0]
    if len(voiced) < 10 or len(voiced) < 0.15 * len(frequencies):
        return 0
    # Conservative dubbing defaults. Leave the overlap region for review.
    low, high = np.percentile(voiced, [25, 75])
    if high <= 165:
        return 1
    if low >= 185:
        return 2
    return 0


def measure(path, people):
    result = {}
    with wave.open(str(path), "rb") as audio:
        rate = audio.getframerate()
        for person in people:
            samples = []
            # Use several separate turns if available to avoid relying on a single vowel.
            spans = sorted(person["spans"], key=lambda span: span[1] - span[0], reverse=True)
            for start, end in spans[:3]:
                offset = min(audio.getnframes(), start * rate // 1000)
                audio.setpos(offset)
                raw = audio.readframes(min(end-start, 4000) * rate // 1000)
                signal = np.frombuffer(raw, dtype="<i2").astype(float) / 32768
                role = classify(signal, rate)
                if role:
                    samples.append(role)
            result[person["id"]] = samples[0] if samples and len(set(samples)) == 1 else 0
    return result


async def infer(video, people, command, *, wav_path=None):
    if not people:
        return {}
    try:
        if wav_path and Path(wav_path).is_file():
            return await asyncio.to_thread(measure, Path(wav_path), people)
        with TemporaryDirectory() as tmp:
            wav = Path(tmp) / "speech.wav"
            await command(resolve_ffmpeg_bin(), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                          "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
                          "-i", video, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav, timeout=900)
            return await asyncio.to_thread(measure, wav, people)
    except (OSError, RuntimeError, TimeoutError, wave.Error):
        return {}


def convert_line(line, mapping):
    role = mapping.get(line["speaker"], 0)
    roles = sorted({mapping.get(n, 0) for n in line.get("speakers", [])} - {0})
    warnings = sanitize_warnings(role, line["warnings"])
    if not role and UNKNOWN not in warnings:
        warnings.append(UNKNOWN)
    return {**line, "speaker": role, "speakers": roles or ([role] if role else []), "warnings": warnings}


async def resolve_remaining(video, rows, command, *, wav_path=None):
    candidates = [
        {"id": i, "spans": [[row["start"], row["end"]]]}
        for i, row in enumerate(rows)
        if not row["speaker"] and row["end"] - row["start"] >= 250
        and "Nhiều người nói trong đoạn này" not in row["warnings"]
    ]
    if not candidates:
        return
    if wav_path is not None:
        roles = await infer(video, candidates, command, wav_path=wav_path)
    else:
        roles = await infer(video, candidates, command)
    for candidate in candidates:
        i = candidate["id"]
        role = roles.get(i)
        if role:
            rows[i] = {**rows[i], "speaker": role, "speakers": [role],
                       "warnings": sanitize_warnings(role, rows[i]["warnings"])}
