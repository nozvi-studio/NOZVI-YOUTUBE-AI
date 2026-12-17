import asyncio
from bisect import bisect_left
from collections import defaultdict
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from itertools import accumulate
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin
from backend.app.shared import hardware_policy
from backend.app.shared import media_processor
from backend.app.shared import subprocess_compat
from backend.app.modules.speakers import voice_roles
from backend.app.modules.speakers import climax_voice
from backend.app.modules.speakers import speaker_identity
from backend.app.shared.srt_utils import _ts_to_ms, parse_srt_cues, SrtCue, render_srt_cues


def folder(task):
    return Path(settings.MEDIA_DATA_DIR) / ".narration" / str(task.id)


def video(task):
    root = Path(settings.MEDIA_DATA_DIR)
    path = media_processor.resolve_video_file_path(root, task.file_name,
        getattr(task, "resolved_output_folder_id", None) or getattr(task, "target_output_folder_id", None))
    return path if path.is_file() else media_processor.resolve_video_file_path(root, task.file_name)


def source(task):
    root = Path(settings.MEDIA_DATA_DIR)
    path = media_processor.resolve_srt_file_path(root, task.file_name,
        getattr(task, "resolved_output_folder_id", None) or getattr(task, "target_output_folder_id", None))
    return path if path.is_file() else media_processor.resolve_srt_file_path(root, task.file_name)


def volume_id(*, create=False):
    path = Path(settings.MEDIA_DATA_DIR) / ".narration" / "volume-id"
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            marker = path.with_suffix("." + uuid4().hex)
            try:
                marker.write_text(uuid4().hex, encoding="ascii")
                try:
                    os.link(marker, path)
                except PermissionError:
                    if not path.exists():
                        marker.replace(path)
            except FileExistsError:
                pass
            finally:
                marker.unlink(missing_ok=True)
    return path.read_text(encoding="ascii").strip() if path.is_file() else None


REANALYZE_MARKER = "reanalyze.flag"
ROW_KNN_LIMIT = 600


def request_reanalysis(task):
    """Mark the task so the next analysis re-runs diarization, gender and KNN steps."""
    path = folder(task) / REANALYZE_MARKER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("1", encoding="ascii")


def reanalysis_requested(task):
    return (folder(task) / REANALYZE_MARKER).is_file()


def load_analysis(task):
    path = folder(task) / "speakers.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def overlap_ms(left, right):
    i = j = total = 0
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        total += max(0, min(b, d) - max(a, c))
        if b <= d:
            i += 1
        else:
            j += 1
    return total


def catalog(turns, previous):
    groups = defaultdict(list)
    for start, end, label in sorted(turns):
        spans = groups[label]
        if spans and spans[-1][1] >= start:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    items = []
    matches = defaultdict(list)
    for number, spans in enumerate(groups.values(), 1):
        duration = sum(b-a for a,b in spans)
        start, end = max(spans, key=lambda t: t[1]-t[0])
        item = dict(id=number, key=digest(json.dumps(spans)), spans=spans,
                    start=start, end=min(end,start+8000), duration=duration)
        items.append(item)
        for old in previous:
            shared = overlap_ms(spans, old["spans"])
            if shared and shared >= 0.85 * max(duration, old["duration"]):
                matches[old["key"]].append(item)
    # Reuse saved roles only for an unambiguous, mutual timeline match.
    for item in items:
        candidates = [key for key, group in matches.items() if item in group]
        if len(candidates) == 1 and len(matches[candidates[0]]) == 1:
            item["key"] = candidates[0]
    return items


def role_path(task, draft, number):
    for speaker in draft.get("speakers", []):
        if speaker["id"] == number:
            key = speaker["key"]
            break
    else:
        key = digest(f"manual:{draft.get('generation', 'legacy')}:{number}")
    return folder(task) / "voices" / (key + ".json")


def video_voices(task, draft):
    if draft.get("mode") == voice_roles.MODE:
        return voice_roles.VOICES.copy()
    voices = dict(draft.get("voices", {}))
    numbers = {s["id"] for s in draft.get("speakers", [])}
    numbers.update(line["speaker"] for line in draft.get("lines", []))
    for n in numbers - {0}:
        path = role_path(task, draft, n)
        if path.is_file():
            value = json.loads(path.read_text(encoding="utf-8"))
            if value:
                voices[str(n)] = value
            else:
                voices.pop(str(n), None)
    return voices


def write_voice(task, draft, number, choice):
    path = role_path(task, draft, number)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(choice), encoding="utf-8")
    tmp.replace(path)


def labeled_srt(task, original):
    path = folder(task) / "speakers.json"
    analysis = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if analysis.get("source") != digest(original):
        raise ValueError("Hãy phân tích người nói trước khi tải phụ đề có nhãn.")
    rows = {r["index"]: r for r in analysis["rows"] if r["index"]}
    cues = []
    for cue in parse_srt_cues(original):
        row = rows.get(cue.index, {})
        ids = row.get("speakers") or ([row["speaker"]] if row.get("speaker") else [])
        label = " / ".join(voice_roles.LABELS[n] for n in ids if n in voice_roles.LABELS) if analysis.get("mode") == voice_roles.MODE else ""
        label = label or "Cần nghe lại"
        cues.append(SrtCue(cue.index, cue.start, cue.end, f"[{label}] {cue.text}"))
    return render_srt_cues(cues)


async def command(*args, timeout=180, capture=False):
    hw_limits = hardware_policy.get_active_hardware_limits()
    child_env = os.environ.copy()
    child_env["NOZVI_DIARIZATION_THREADS"] = str(hw_limits.diarization_threads)
    returncode, output, _ = await subprocess_compat.run_process(
        [str(a) for a in args],
        timeout=timeout,
        capture_stdout=capture,
        capture_stderr=False,
        env=child_env,
        **hardware_policy.subprocess_priority_kwargs(hw_limits.process_priority),
    )
    if returncode:
        raise RuntimeError("Không thể xử lý âm thanh.")
    return output if capture else None


async def extract_wav(video_path, wav_path):
    await command(resolve_ffmpeg_bin(), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                  "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
                  "-i", video_path, "-vn", "-ar", "16000",
                  "-ac", "1", "-c:a", "pcm_s16le", *hardware_policy.ffmpeg_thread_args(), wav_path, timeout=900)


async def turns_for(video_path, *, wav_path=None):
    python = os.getenv("DIARIZATION_PYTHON")
    isolated = Path(sys.prefix) / "diarization" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python and isolated.is_file():
        python = str(isolated)
    hf_home = Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface")
    cache = Path(os.getenv("HF_HUB_CACHE") or hf_home / "hub")
    token_file = Path(os.getenv("HF_TOKEN_PATH") or hf_home / "token")
    community = (python or importlib.util.find_spec("pyannote")) and (
        os.getenv("DIARIZATION_MODEL") or os.getenv("HF_TOKEN") or token_file.is_file() or
        (cache / "models--pyannote--speaker-diarization-community-1" / "snapshots").is_dir())
    try:
        with TemporaryDirectory() as tmp:
            result = Path(tmp) / "turns.json"
            if wav_path and Path(wav_path).is_file():
                wav = Path(wav_path)
            else:
                wav = Path(tmp) / "audio.wav"
                await extract_wav(video_path, wav)
            scripts = Path(__file__).resolve().parent / "sidecar"
            if community:
                try:
                    await command(python or sys.executable, scripts / "diarize.py", wav, result, timeout=7200)
                    return json.loads(result.read_text(encoding="utf-8")), None
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    pass
            await command(sys.executable, scripts / "campplus.py", wav, result,
                          Path(settings.MEDIA_DATA_DIR) / ".models" / "3dspeaker", timeout=7200)
            return json.loads(result.read_text(encoding="utf-8")), None
    except (OSError, RuntimeError, TimeoutError, ValueError):
        return [], "Chưa phân biệt được người nói. Hãy nghe lại hoặc thử phân tích lại."


def align(srt, turns, uncertain):
    rows = []
    ordered = sorted(turns)
    labels = {label: i for i, label in enumerate(dict.fromkeys(t[2] for t in ordered), 1)}
    uncertain = sorted(uncertain)
    starts = [start for start, _ in uncertain]
    latest_end = list(accumulate((end for _, end in uncertain), max))
    cues = parse_srt_cues(srt)
    # Sweep speech turns against final, proofread timestamps.
    active, cursor = [], 0
    for cue in sorted(cues, key=lambda c: _ts_to_ms(c.start)):
        start, end = _ts_to_ms(cue.start), _ts_to_ms(cue.end)
        while cursor < len(ordered) and ordered[cursor][0] < end:
            active.append(ordered[cursor])
            cursor += 1
        active = [turn for turn in active if turn[1] > start]
        hits = defaultdict(int)
        for a, b, label in active:
            overlap = min(end, b) - max(start, a)
            if overlap > 0:
                hits[labels[label]] += overlap
        warnings = []
        speaker = max(hits, key=hits.get) if hits else 0
        if not speaker:
            warnings.append(voice_roles.UNCLEAR_SPEAKER)
        if sum(ms >= min(120, (end-start)*0.2) for ms in hits.values()) > 1:
            warnings.append("Nhiều người nói trong đoạn này")
        before_end = bisect_left(starts, end)
        if before_end and latest_end[before_end-1] > start:
            warnings.append("Lời thoại cần nghe lại")
        rows.append(dict(index=cue.index, start=start, end=end, original=cue.text, speakers=sorted(hits),
                         speaker=speaker, warnings=warnings))
    return sorted(rows, key=lambda r: (r["start"], r["end"]))


async def analyze(task, srt, chunks=(), *, retry=False, audio_wav=None, force=False):
    path = folder(task) / "speakers.json"
    key = digest(srt)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    same_source = previous.get("source") == key
    force = bool(force or reanalysis_requested(task))
    if (not force and same_source and previous.get("mode") == voice_roles.MODE and previous.get("cuePitch")
            and previous.get("identityVersion") == speaker_identity.IDENTITY_VERSION
            and not (retry and previous.get("notice"))):
        return previous
    uncertain = []
    for chunk in chunks:
        for seg in chunk.transcript_json.get("segments", []):
            score = seg.get("avg_logprob")
            if isinstance(score, (float, int)) and score < -1:
                uncertain.append([chunk.start_ms + round(seg["start"]*1000), chunk.start_ms + round(seg["end"]*1000)])
    if not chunks and previous.get("source") == key:
        uncertain = previous.get("uncertain", [])
    video_path = video(task)
    with TemporaryDirectory() as tmp:
        shared_wav = Path(audio_wav) if audio_wav and Path(audio_wav).is_file() else None
        if shared_wav is None and video_path.is_file():
            candidate_wav = Path(tmp) / "audio.wav"
            try:
                await extract_wav(video_path, candidate_wav)
                if candidate_wav.is_file():
                    shared_wav = candidate_wav
            except (OSError, RuntimeError, TimeoutError):
                shared_wav = None
        if same_source and previous.get("catalog") and not previous.get("mode") and not force:
            people, rows, notice = previous["catalog"], previous["rows"], previous.get("notice")
        else:
            if shared_wav is not None:
                turns, notice = await turns_for(video_path, wav_path=shared_wav)
            else:
                turns, notice = await turns_for(video_path)
            people, rows = catalog(turns, []), align(srt, turns, uncertain)
        # Keep the diarized character id on every row; `speaker` becomes the voice role below.
        rows = [{**row, "character": row.get("character", row["speaker"])} for row in rows]
        if shared_wav is not None:
            mapping = await voice_roles.infer(video_path, people, command, wav_path=shared_wav)
        else:
            mapping = await voice_roles.infer(video_path, people, command)
        choices = video_voices(task, {"speakers": people})
        manual = {int(number): (1 if choice == "male" else 2) for number, choice in choices.items()}
        characters, gender_engine = [], speaker_identity.METHOD_F0
        try:
            mapping, characters, gender_engine = await speaker_identity.identify(
                people, rows, wav=shared_wav, f0_mapping=mapping, manual=manual)
        except Exception:  # identity is best effort; F0 mapping stays valid
            mapping = {**mapping, **manual}
        converted = [voice_roles.convert_line(row, mapping) for row in rows]
        if shared_wav is not None:
            await voice_roles.resolve_remaining(video_path, converted, command, wav_path=shared_wav)
        else:
            await voice_roles.resolve_remaining(video_path, converted, command)
        if shared_wav is not None and any(not r["speaker"] for r in converted):
            candidates = [i for i, r in enumerate(converted) if r["end"] - r["start"] >= 700][:ROW_KNN_LIMIT]
            try:
                embeddings = await asyncio.to_thread(
                    speaker_identity.row_embeddings, shared_wav, converted, candidates)
                speaker_identity.resolve_rows_by_knn(converted, embeddings)
            except Exception:
                pass
        converted = climax_voice.annotate_rows(converted, shared_wav)
    result = dict(source=key, rows=converted, notice=notice, uncertain=uncertain,
                  mode=voice_roles.MODE, cuePitch=True, legacyRoles=mapping, catalog=[],
                  speakerCount=len({r["speaker"] for r in converted} - {0}),
                  characters=characters, genderEngine=gender_engine,
                  identityVersion=speaker_identity.IDENTITY_VERSION)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    (folder(task) / REANALYZE_MARKER).unlink(missing_ok=True)
    return result
