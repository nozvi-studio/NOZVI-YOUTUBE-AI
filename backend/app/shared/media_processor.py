import asyncio
from contextlib import suppress
import csv
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys
from typing import Any
from uuid import UUID

from backend.app.core import config as config_module
from backend.app.core.ffmpeg_bin import resolve_ffmpeg_bin, resolve_ffprobe_bin
from backend.app.shared import hardware_policy
from backend.app.shared import subprocess_compat


ALLOWED_FFMPEG_PROTOCOLS = "file,pipe"
ALLOWED_FFMPEG_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
DEFAULT_SEGMENT_TIME_SEC = 600
DEFAULT_AUDIO_BITRATE = "48k"
SEGMENTS_COMPLETE_SENTINEL = ".extracted"
SHARED_AUDIO_WAV_NAME = "audio.wav"
# SRT files translated without a video. No video folder can have this name: sanitized names
# never start with "_".
STANDALONE_SRT_FOLDER = "_SRT"

_UNSAFE_FILENAME_RE = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')
_WHITESPACE_RE = re.compile(r"\s+")
_ALLOWED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi", ".3gp"})
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


class MediaPipelineError(Exception):
    """Classified pipeline error with machine code and Vietnamese end-user message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MediaProbeResult:
    format_name: str
    duration_sec: float
    has_audio: bool


@dataclass(frozen=True)
class AudioSegmentSpec:
    chunk_index: int
    audio_path: Path
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class ChunkTranscript:
    chunk_index: int
    start_ms: int
    end_ms: int
    transcript_json: dict[str, Any]


def sanitize_output_basename(file_name: str) -> str:
    """Sanitize source video filename into safe subfolder and .srt basename."""
    raw_name = Path(file_name or "").name
    raw_stem = Path(raw_name).stem
    cleaned = _UNSAFE_FILENAME_RE.sub("_", raw_stem)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" ._-")
    if not cleaned:
        return "video_output"
    cleaned = cleaned[:120].rstrip(" ._-") or "video_output"
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"video_{cleaned}"
    return cleaned


def sanitize_video_extension(file_name: str) -> str:
    """Return a safe lowercase video file extension, defaulting to .mp4."""
    suffix = Path(file_name or "").suffix.lower()
    if suffix in _ALLOWED_VIDEO_EXTENSIONS:
        return suffix
    return ".mp4"


def resolve_video_data_dir(data_dir: Path, file_name: str, folder_name: str | None = None) -> Path:
    """Resolve and validate the per-video folder inside data_dir (prevents path traversal)."""
    base = data_dir.resolve()
    safe_folder = sanitize_output_basename(folder_name or file_name)
    target = (base / safe_folder).resolve()
    if not target.is_relative_to(base) or target == base:
        raise MediaPipelineError(
            "invalid_output_path",
            "Tên thư mục lưu trữ không hợp lệ.",
        )
    return target


def resolve_video_file_path(
    data_dir: Path,
    file_name: str,
    folder_name: str | None = None,
) -> Path:
    """Resolve the persistent video path inside data/<video-name>/<video-name><ext>."""
    video_dir = resolve_video_data_dir(data_dir, file_name, folder_name=folder_name)
    basename = sanitize_output_basename(file_name)
    ext = sanitize_video_extension(file_name)
    target = (video_dir / f"{basename}{ext}").resolve()
    if not target.is_relative_to(video_dir):
        raise MediaPipelineError(
            "invalid_output_path",
            "Đường dẫn file video lưu trữ không hợp lệ.",
        )
    return target


def resolve_srt_file_path(
    data_dir: Path,
    file_name: str,
    folder_name: str | None = None,
) -> Path:
    """Resolve the persistent SRT path inside data/<video-name>/<video-name>.srt."""
    video_dir = resolve_video_data_dir(data_dir, file_name, folder_name=folder_name)
    basename = sanitize_output_basename(file_name)
    target = (video_dir / f"{basename}.srt").resolve()
    if not target.is_relative_to(video_dir):
        raise MediaPipelineError(
            "invalid_output_path",
            "Đường dẫn file phụ đề SRT không hợp lệ.",
        )
    return target


def build_ffmpeg_extract_command(
    source_path: Path,
    output_dir: Path,
    segment_time_sec: int = DEFAULT_SEGMENT_TIME_SEC,
    threads: int | None = None,
    wav_output_path: Path | None = None,
) -> list[str]:
    """Build hardened FFmpeg 7.x argv list without shell interpolation."""
    resolved_src = str(source_path.resolve())
    resolved_out_dir = output_dir.resolve()
    manifest_path = str(resolved_out_dir / "manifest.csv")
    output_pattern = str(resolved_out_dir / "chunk_%03d.mp3")
    effective_threads = (
        hardware_policy.get_active_hardware_limits().ffmpeg_threads
        if threads is None
        else int(threads)
    )

    cmd = [
        resolve_ffmpeg_bin(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        ALLOWED_FFMPEG_PROTOCOLS,
        "-format_whitelist",
        ALLOWED_FFMPEG_FORMATS,
        "-i",
        resolved_src,
        "-vn",
        "-ar",
        "16000",
        "-ac",
        "1",
        "-b:a",
        DEFAULT_AUDIO_BITRATE,
        *hardware_policy.ffmpeg_thread_args(effective_threads),
        "-f",
        "segment",
        "-segment_time",
        str(max(1, int(segment_time_sec))),
        "-segment_list",
        manifest_path,
        "-segment_list_type",
        "csv",
        "-reset_timestamps",
        "1",
    ]
    if wav_output_path is None:
        cmd.extend(["--", output_pattern])
    else:
        resolved_wav = str(wav_output_path.resolve())
        cmd.extend(
            [
                output_pattern,
                "-vn",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                "--",
                resolved_wav,
            ]
        )
    return cmd


async def _terminate_subprocess(
    proc: asyncio.subprocess.Process,
    timeout: float = 3.0,
) -> None:
    """Terminate subprocess (and POSIX process group) cleanly, escalating to SIGKILL."""
    if proc.returncode is not None:
        return

    if sys.platform != "win32":
        pgid: int | None = None
        try:
            pgid = os.getpgid(proc.pid)
        except (ProcessLookupError, PermissionError, OSError):
            pgid = None

        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                with suppress(ProcessLookupError, OSError):
                    proc.terminate()
        else:
            with suppress(ProcessLookupError, OSError):
                proc.terminate()

        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
            return
        except asyncio.TimeoutError:
            pass

        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                with suppress(ProcessLookupError, OSError):
                    proc.kill()
        else:
            with suppress(ProcessLookupError, OSError):
                proc.kill()
        with suppress(Exception):
            await proc.wait()
        return

    with suppress(ProcessLookupError, OSError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout)
        return
    except asyncio.TimeoutError:
        pass
    with suppress(ProcessLookupError, OSError):
        proc.kill()
    with suppress(Exception):
        await proc.wait()


async def run_media_subprocess(
    cmd: list[str],
    *,
    timeout_sec: float,
    timeout_message: str,
) -> tuple[int, bytes, bytes]:
    """Execute hardened FFmpeg/FFprobe subprocess with timeout & cooperative termination."""
    spawn_kwargs: dict[str, Any] = {**hardware_policy.subprocess_priority_kwargs()}
    if sys.platform != "win32":
        spawn_kwargs["start_new_session"] = True

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **spawn_kwargs,
        )
    except NotImplementedError:
        # Event loop without subprocess support (e.g. Windows SelectorEventLoop under uvicorn --reload).
        try:
            return await subprocess_compat.run_process(cmd, timeout=timeout_sec, **spawn_kwargs)
        except asyncio.TimeoutError as err:
            raise MediaPipelineError("media_timeout", timeout_message) from err
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(),
            timeout=timeout_sec,
        )
    except asyncio.TimeoutError as err:
        await _terminate_subprocess(proc)
        raise MediaPipelineError("media_timeout", timeout_message) from err
    except asyncio.CancelledError:
        await _terminate_subprocess(proc)
        raise
    finally:
        if proc.returncode is None:
            await _terminate_subprocess(proc)

    return int(proc.returncode or 0), stdout_bytes, stderr_bytes


async def probe_media(
    source_path: Path,
    timeout_sec: float | None = None,
) -> MediaProbeResult:
    """Inspect source media container via ffprobe and verify audio track presence."""
    if not source_path.is_file():
        raise MediaPipelineError(
            "corrupt_media",
            "Không tìm thấy file video nguồn hoặc file bị hỏng.",
        )

    effective_timeout = max(
        0.01,
        float(
            timeout_sec
            if timeout_sec is not None
            else config_module.settings.FFPROBE_TIMEOUT_SEC
        ),
    )

    cmd = [
        resolve_ffprobe_bin(),
        "-v",
        "error",
        "-protocol_whitelist",
        ALLOWED_FFMPEG_PROTOCOLS,
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "--",
        str(source_path.resolve()),
    ]
    returncode, stdout_bytes, _stderr_bytes = await run_media_subprocess(
        cmd,
        timeout_sec=effective_timeout,
        timeout_message="Quá trình kiểm tra video nguồn vượt quá thời gian cho phép. Vui lòng thử lại.",
    )

    if returncode != 0:
        raise MediaPipelineError(
            "corrupt_media",
            "File video bị hỏng hoặc định dạng không được hỗ trợ.",
        )

    try:
        payload = json.loads(stdout_bytes.decode("utf-8", errors="replace"))
    except ValueError as err:
        raise MediaPipelineError(
            "corrupt_media",
            "Không thể đọc cấu trúc file video nguồn.",
        ) from err

    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}
    has_audio = any(
        isinstance(stream, dict) and stream.get("codec_type") == "audio"
        for stream in streams
    )
    if not has_audio:
        raise MediaPipelineError(
            "no_audio_track",
            "Video không có kênh âm thanh để tạo phụ đề SRT.",
        )

    raw_duration = fmt.get("duration")
    try:
        duration_sec = float(raw_duration) if raw_duration is not None else 0.0
    except (TypeError, ValueError):
        duration_sec = 0.0

    format_name = str(fmt.get("format_name") or "")
    return MediaProbeResult(
        format_name=format_name,
        duration_sec=max(0.0, duration_sec),
        has_audio=True,
    )


def _parse_manifest_segments(
    segments_dir: Path,
    *,
    strict: bool = False,
) -> list[AudioSegmentSpec]:
    """Parse FFmpeg manifest.csv into validated AudioSegmentSpec rows inside segments_dir."""
    manifest_path = segments_dir / "manifest.csv"
    if not manifest_path.is_file():
        return []

    resolved_dir = segments_dir.resolve()
    segments: list[AudioSegmentSpec] = []
    with manifest_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        for index, row in enumerate(reader):
            if not row or all(not cell.strip() for cell in row):
                continue
            if len(row) < 3:
                if strict:
                    return []
                continue
            seg_name = row[0].strip()
            try:
                start_ms = max(0, round(float(row[1].strip()) * 1000))
                end_ms = max(start_ms, round(float(row[2].strip()) * 1000))
            except ValueError:
                if strict:
                    return []
                continue
            seg_path = (resolved_dir / seg_name).resolve()
            if not seg_path.is_relative_to(resolved_dir) or not seg_path.is_file():
                if strict:
                    return []
                continue
            if strict and seg_path.stat().st_size <= 0:
                return []
            segments.append(
                AudioSegmentSpec(
                    chunk_index=index,
                    audio_path=seg_path,
                    start_ms=start_ms,
                    end_ms=end_ms,
                )
            )
    return segments


def mark_audio_segments_complete(segments_dir: Path) -> None:
    """Write sentinel marker confirming full FFmpeg segment extraction completed."""
    segments_dir.mkdir(parents=True, exist_ok=True)
    (segments_dir / SEGMENTS_COMPLETE_SENTINEL).write_text("ok\n", encoding="utf-8")


def load_reusable_audio_segments(segments_dir: Path) -> list[AudioSegmentSpec]:
    """Return validated segments only when extraction sentinel, manifest, and all chunks are intact."""
    sentinel_path = segments_dir / SEGMENTS_COMPLETE_SENTINEL
    if not sentinel_path.is_file():
        return []
    return _parse_manifest_segments(segments_dir, strict=True)


def has_reusable_audio_segments(workspace_dir: Path, task_id: UUID) -> bool:
    """Check whether intact extracted segments exist for task_id retry resumption."""
    segments_dir = workspace_dir.resolve() / "tasks" / str(task_id) / "segments"
    return len(load_reusable_audio_segments(segments_dir)) > 0


async def extract_audio_segments(
    source_path: Path,
    output_dir: Path,
    segment_time_sec: int = DEFAULT_SEGMENT_TIME_SEC,
    timeout_sec: float | None = None,
    wav_output_path: Path | None = None,
) -> list[AudioSegmentSpec]:
    """Extract 16kHz mono 48k MP3 audio segments (and optional shared 16kHz PCM WAV) in one FFmpeg pass."""
    output_dir.mkdir(parents=True, exist_ok=True)
    sentinel_path = output_dir / SEGMENTS_COMPLETE_SENTINEL
    sentinel_path.unlink(missing_ok=True)
    if wav_output_path is not None:
        wav_output_path.parent.mkdir(parents=True, exist_ok=True)
        wav_output_path.unlink(missing_ok=True)

    effective_timeout = max(
        0.01,
        float(
            timeout_sec
            if timeout_sec is not None
            else config_module.settings.FFMPEG_EXTRACT_TIMEOUT_SEC
        ),
    )

    cmd = build_ffmpeg_extract_command(
        source_path=source_path,
        output_dir=output_dir,
        segment_time_sec=segment_time_sec,
        wav_output_path=wav_output_path,
    )
    returncode, _stdout_bytes, _stderr_bytes = await run_media_subprocess(
        cmd,
        timeout_sec=effective_timeout,
        timeout_message="Quá trình xử lý âm thanh vượt quá thời gian cho phép. Vui lòng thử lại.",
    )

    if returncode != 0:
        raise MediaPipelineError(
            "corrupt_media",
            "Không thể tách âm thanh từ file video. Vui lòng kiểm tra lại file nguồn.",
        )

    manifest_path = output_dir / "manifest.csv"
    if not manifest_path.is_file():
        raise MediaPipelineError(
            "corrupt_media",
            "Không thể tạo danh sách phân đoạn âm thanh từ file video.",
        )

    segments = _parse_manifest_segments(output_dir, strict=False)
    if not segments:
        raise MediaPipelineError(
            "no_audio_track",
            "Không thu được phân đoạn âm thanh hợp lệ từ video.",
        )

    mark_audio_segments_complete(output_dir)
    return segments


def _format_srt_timestamp(total_ms: int) -> str:
    clamped = max(0, int(total_ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


_HALLUCINATION_RE = re.compile(
    r"(请不吝点赞|明镜与点点|优优独播剧场|YoYo\s+Television\s+Series|"
    r"Amara\.org|Subtitles\s+by|字幕由.{0,20}提供|感谢订阅|打赏支持)",
    re.IGNORECASE,
)
_REPEAT_LOOP_RE = re.compile(r"(.{2,16}?)(?:\s*\1){2,}")
_PUNCT_STRIP_RE = re.compile(r"[\s，,。\.？\?！!、；;：:\-—~\"'“”‘’]+")


def is_whisper_hallucination(text: str) -> bool:
    """Return True if cue text matches known Whisper silence/outro hallucination templates."""
    return bool(_HALLUCINATION_RE.search(text or ""))


def collapse_verbatim_phrase_loops(text: str) -> str:
    """Collapse 3+ immediate verbatim repetitions of the same phrase inside one cue."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    return _REPEAT_LOOP_RE.sub(r"\1", cleaned).strip()


def _normalize_dedupe_key(text: str) -> str:
    return _PUNCT_STRIP_RE.sub("", text).lower()


def render_srt_from_chunks(chunks: list[ChunkTranscript]) -> str:
    """Merge chunk transcripts with exact manifest millisecond offsets, filtering hallucinations & near duplicates."""
    ordered = sorted(chunks, key=lambda item: item.chunk_index)
    raw_cues: list[tuple[int, int, str]] = []

    for chunk in ordered:
        payload = chunk.transcript_json or {}
        raw_segments = payload.get("segments") or []
        for seg in raw_segments:
            if not isinstance(seg, dict):
                continue
            text = collapse_verbatim_phrase_loops(str(seg.get("text") or "").strip())
            if not text or is_whisper_hallucination(text):
                continue
            try:
                rel_start_ms = round(float(seg.get("start", 0.0)) * 1000)
                rel_end_ms = round(float(seg.get("end", 0.0)) * 1000)
            except (TypeError, ValueError):
                continue

            abs_start_ms = max(0, chunk.start_ms + rel_start_ms)
            abs_end_ms = max(abs_start_ms + 100, chunk.start_ms + rel_end_ms)
            raw_cues.append((abs_start_ms, abs_end_ms, text))

    deduped: list[tuple[int, int, str]] = []
    for abs_start_ms, abs_end_ms, text in raw_cues:
        if deduped:
            prev_start, prev_end, prev_text = deduped[-1]
            if (
                _normalize_dedupe_key(text) == _normalize_dedupe_key(prev_text)
                and (abs_start_ms - prev_end) <= 1200
            ):
                continue
            if abs_start_ms < prev_end:
                abs_start_ms = prev_end
                abs_end_ms = max(abs_start_ms + 100, abs_end_ms)
        deduped.append((abs_start_ms, abs_end_ms, text))

    blocks: list[str] = []
    for cue_index, (abs_start_ms, abs_end_ms, text) in enumerate(deduped, start=1):
        blocks.append(
            f"{cue_index}\n"
            f"{_format_srt_timestamp(abs_start_ms)} --> {_format_srt_timestamp(abs_end_ms)}\n"
            f"{text}\n"
        )

    if not blocks:
        return ""
    return "\n".join(blocks)


def cleanup_source_only(workspace_dir: Path, task_id: UUID) -> None:
    """Delete source.mp4 and temporary SRT files while keeping extracted segments for retry."""
    ws_root = workspace_dir.resolve()
    task_dir = (ws_root / "tasks" / str(task_id)).resolve()
    if not task_dir.is_relative_to(ws_root) or not task_dir.is_dir():
        return

    source_file = (task_dir / "source.mp4").resolve()
    if source_file.is_relative_to(task_dir) and source_file.is_file():
        source_file.unlink(missing_ok=True)

    for srt_file in task_dir.glob("*.srt"):
        resolved_srt = srt_file.resolve()
        if resolved_srt.is_relative_to(task_dir) and resolved_srt.is_file():
            resolved_srt.unlink(missing_ok=True)


def cleanup_task_scratch(workspace_dir: Path, task_id: UUID) -> None:
    """Delete all temporary source/audio/SRT files for task_id (Zero Media Retention)."""
    ws_root = workspace_dir.resolve()
    task_dir = (ws_root / "tasks" / str(task_id)).resolve()
    if task_dir.is_relative_to(ws_root) and task_dir.exists():
        shutil.rmtree(task_dir, ignore_errors=True)

    upload_file = (ws_root / "uploads" / f"{task_id}.mp4").resolve()
    if upload_file.is_relative_to(ws_root) and upload_file.is_file():
        upload_file.unlink(missing_ok=True)
