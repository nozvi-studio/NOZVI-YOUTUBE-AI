import asyncio
from collections.abc import Callable
import inspect
import io
import logging
import math
from pathlib import Path
import random
import re
import threading
import time
from typing import Any, Protocol

import httpx

from backend.app.core import config as config_module
from backend.app.shared.media_processor import MediaPipelineError


logger = logging.getLogger(__name__)

GROQ_WHISPER_MODEL = "whisper-large-v3-turbo"
GROQ_AUDIO_TRANSCRIPTIONS_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
_MAX_GROQ_RETRIES = 5

# Complete OpenAI Whisper ISO-639-1 language table (code -> canonical English name)
WHISPER_ISO_639_1_LANGUAGES: dict[str, str] = {
    "af": "afrikaans",
    "am": "amharic",
    "ar": "arabic",
    "as": "assamese",
    "az": "azerbaijani",
    "ba": "bashkir",
    "be": "belarusian",
    "bg": "bulgarian",
    "bn": "bengali",
    "bo": "tibetan",
    "br": "breton",
    "bs": "bosnian",
    "ca": "catalan",
    "cs": "czech",
    "cy": "welsh",
    "da": "danish",
    "de": "german",
    "el": "greek",
    "en": "english",
    "es": "spanish",
    "et": "estonian",
    "eu": "basque",
    "fa": "persian",
    "fi": "finnish",
    "fo": "faroese",
    "fr": "french",
    "gl": "galician",
    "gu": "gujarati",
    "ha": "hausa",
    "he": "hebrew",
    "hi": "hindi",
    "hr": "croatian",
    "ht": "haitian creole",
    "hu": "hungarian",
    "hy": "armenian",
    "id": "indonesian",
    "is": "icelandic",
    "it": "italian",
    "ja": "japanese",
    "jv": "javanese",
    "ka": "georgian",
    "kk": "kazakh",
    "km": "khmer",
    "kn": "kannada",
    "ko": "korean",
    "la": "latin",
    "lb": "luxembourgish",
    "ln": "lingala",
    "lo": "lao",
    "lt": "lithuanian",
    "lv": "latvian",
    "mg": "malagasy",
    "mi": "maori",
    "mk": "macedonian",
    "ml": "malayalam",
    "mn": "mongolian",
    "mr": "marathi",
    "ms": "malay",
    "mt": "maltese",
    "my": "myanmar",
    "ne": "nepali",
    "nl": "dutch",
    "nn": "nynorsk",
    "no": "norwegian",
    "oc": "occitan",
    "pa": "punjabi",
    "pl": "polish",
    "ps": "pashto",
    "pt": "portuguese",
    "ro": "romanian",
    "ru": "russian",
    "sa": "sanskrit",
    "sd": "sindhi",
    "si": "sinhala",
    "sk": "slovak",
    "sl": "slovenian",
    "sn": "shona",
    "so": "somali",
    "sq": "albanian",
    "sr": "serbian",
    "su": "sundanese",
    "sv": "swedish",
    "sw": "swahili",
    "ta": "tamil",
    "te": "telugu",
    "tg": "tajik",
    "th": "thai",
    "tk": "turkmen",
    "tl": "tagalog",
    "tr": "turkish",
    "tt": "tatar",
    "uk": "ukrainian",
    "ur": "urdu",
    "uz": "uzbek",
    "vi": "vietnamese",
    "yi": "yiddish",
    "yo": "yoruba",
    "zh": "chinese",
}

_WHISPER_LANGUAGE_ALIASES: dict[str, str] = {
    "burmese": "my",
    "valencian": "ca",
    "flemish": "nl",
    "haitian": "ht",
    "letzeburgesch": "lb",
    "pushto": "ps",
    "panjabi": "pa",
    "moldavian": "ro",
    "moldovan": "ro",
    "sinhalese": "si",
    "castilian": "es",
    "mandarin": "zh",
    "jw": "jv",
    "iw": "he",
    "in": "id",
    "ji": "yi",
    "modern greek": "el",
    "norwegian nynorsk": "nn",
}

_WHISPER_NAME_TO_ISO_639_1: dict[str, str] = {
    **{name: code for code, name in WHISPER_ISO_639_1_LANGUAGES.items()},
    **_WHISPER_LANGUAGE_ALIASES,
}


def normalize_whisper_language_code(raw: str | None) -> str | None:
    """Normalize Whisper verbose_json language name or code to 2-letter ISO-639-1."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower().replace("_", "-")
    if not cleaned:
        return None
    if cleaned in WHISPER_ISO_639_1_LANGUAGES:
        return cleaned
    if cleaned in _WHISPER_NAME_TO_ISO_639_1:
        return _WHISPER_NAME_TO_ISO_639_1[cleaned]
    if "-" in cleaned:
        prefix = cleaned.split("-", 1)[0]
        if prefix in WHISPER_ISO_639_1_LANGUAGES:
            return prefix
        if prefix in _WHISPER_LANGUAGE_ALIASES:
            return _WHISPER_LANGUAGE_ALIASES[prefix]
    return None


class ASRProvider(Protocol):
    """Abstract ASR provider interface (Faster-Whisper local default; Groq Whisper cloud fallback)."""

    async def transcribe_chunk(
        self,
        audio_path: Path,
        language: str | None = None,
        *,
        task_id: str | None = None,
        chunk_index: int | None = None,
        on_retry: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Transcribe an audio chunk and return verbose_json segment payload."""
        ...


_ASR_LOG_CONTROL_CHARS_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f]+")
_ASR_SENSITIVE_PARAM_RE = re.compile(
    r"(?i)([?&;,\s]|^)(upload_id|session_crd|api_key|apikey|access_token|refresh_token|token|key|secret|password|passwd|auth)=([^&\s'\"<>)]+)"
)
_ASR_BEARER_TOKEN_RE = re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]+")
_ASR_RAW_PROVIDER_TOKEN_RE = re.compile(r"\b(?:gsk_[A-Za-z0-9_-]+|ya29\.[A-Za-z0-9._-]+)")


def _sanitize_asr_log_text(value: Any, *, max_len: int = 300) -> str:
    """Neutralize control chars (CWE-117) and redact sensitive URL params/tokens (CWE-532)."""
    if value is None:
        return ""
    cleaned = _ASR_LOG_CONTROL_CHARS_RE.sub(" ", str(value)).strip()
    if not cleaned:
        return ""
    cleaned = _ASR_SENSITIVE_PARAM_RE.sub(r"\1\2=[REDACTED]", cleaned)
    cleaned = _ASR_BEARER_TOKEN_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _ASR_RAW_PROVIDER_TOKEN_RE.sub("[REDACTED]", cleaned)
    if max_len > 0:
        return cleaned[:max_len]
    return cleaned


def _format_exception_chain(err: BaseException) -> str:
    """Format an exception along with any nested __cause__ chain for diagnostics."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = err
    while current is not None and id(current) not in seen and len(parts) < 10:
        seen.add(id(current))
        parts.append(repr(current))
        current = current.__cause__
    return " <- ".join(parts)


class GroqWhisperProvider:
    """Default ASR provider backed by Groq Developer Tier whisper-large-v3-turbo."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = GROQ_WHISPER_MODEL,
        max_concurrent_calls: int = 3,
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.max_concurrent_calls = max(1, int(max_concurrent_calls))
        self._shared_semaphore = semaphore
        self._semaphore_loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._shared_semaphore is not None:
            return self._shared_semaphore
        loop = asyncio.get_running_loop()
        if self._semaphore is None or self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self.max_concurrent_calls)
            self._semaphore_loop = loop
        return self._semaphore

    async def transcribe_chunk(
        self,
        audio_path: Path,
        language: str | None = None,
        *,
        task_id: str | None = None,
        chunk_index: int | None = None,
        on_retry: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        resolved_key = (self.api_key or config_module.settings.GROQ_API_KEY).strip()
        if not resolved_key:
            raise MediaPipelineError(
                "whisper_failed",
                "Hệ thống chưa cấu hình khóa dịch vụ nhận diện giọng nói.",
            )
        if not audio_path.is_file():
            raise MediaPipelineError(
                "whisper_failed",
                "Không tìm thấy phân đoạn âm thanh để nhận diện giọng nói.",
            )

        audio_bytes = await asyncio.to_thread(audio_path.read_bytes)
        payload_size_bytes = len(audio_bytes)
        data_fields: dict[str, Any] = {
            "model": self.model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["segment"],
            "temperature": "0",
        }
        normalized_language = normalize_whisper_language_code(language)
        if normalized_language:
            data_fields["language"] = normalized_language

        ctx_parts: list[str] = []
        if task_id is not None:
            ctx_parts.append(f"task_id={_sanitize_asr_log_text(task_id, max_len=64)}")
        if chunk_index is not None:
            ctx_parts.append(f"chunk_index={int(chunk_index)}")
        ctx_prefix = f" {' '.join(ctx_parts)}" if ctx_parts else ""

        timeout = httpx.Timeout(connect=15.0, read=120.0, write=60.0, pool=15.0)
        limits = httpx.Limits(max_keepalive_connections=0)
        semaphore = self._get_semaphore()

        for attempt in range(_MAX_GROQ_RETRIES):
            started = time.monotonic()
            try:
                async with semaphore:
                    async with httpx.AsyncClient(
                        timeout=timeout,
                        limits=limits,
                        http2=False,
                    ) as client:
                        resp = await client.post(
                            GROQ_AUDIO_TRANSCRIPTIONS_URL,
                            headers={"Authorization": f"Bearer {resolved_key}"},
                            data=data_fields,
                            files={
                                "file": (
                                    audio_path.name,
                                    io.BytesIO(audio_bytes),
                                    "audio/mpeg",
                                ),
                            },
                        )
            except httpx.HTTPError as err:
                elapsed_ms = round((time.monotonic() - started) * 1000)
                logger.warning(
                    "Groq Whisper transport error%s file=%s bytes=%d elapsed_ms=%d attempt=%d/%d: %s",
                    ctx_prefix,
                    audio_path.name,
                    payload_size_bytes,
                    elapsed_ms,
                    attempt + 1,
                    _MAX_GROQ_RETRIES,
                    _sanitize_asr_log_text(_format_exception_chain(err), max_len=500),
                )
                if attempt + 1 >= _MAX_GROQ_RETRIES:
                    break
                if on_retry is not None:
                    on_retry()
                delay = min(2.0 * (2**attempt), 30.0) + random.uniform(0.2, 1.5)
                await asyncio.sleep(delay)
                continue

            elapsed_ms = round((time.monotonic() - started) * 1000)
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, dict):
                    return payload
                raise MediaPipelineError(
                    "whisper_failed",
                    "Phản hồi nhận diện giọng nói không đúng định dạng.",
                )

            logger.warning(
                "Groq Whisper request failed%s file=%s bytes=%d elapsed_ms=%d attempt=%d/%d status=%d body=%s",
                ctx_prefix,
                audio_path.name,
                payload_size_bytes,
                elapsed_ms,
                attempt + 1,
                _MAX_GROQ_RETRIES,
                resp.status_code,
                _sanitize_asr_log_text(resp.text[:300], max_len=300),
            )

            if resp.status_code in {408, 429} or resp.status_code >= 500:
                if attempt + 1 >= _MAX_GROQ_RETRIES:
                    break
                if on_retry is not None:
                    on_retry()
                retry_after = resp.headers.get("retry-after")
                try:
                    base_delay = (
                        float(retry_after)
                        if retry_after
                        else min(2.0 * (2**attempt), 30.0)
                    )
                except ValueError:
                    base_delay = min(2.0 * (2**attempt), 30.0)
                await asyncio.sleep(
                    min(base_delay, 60.0) + random.uniform(0.2, 1.5)
                )
                continue

            raise MediaPipelineError(
                "whisper_failed",
                "Dịch vụ nhận diện giọng nói từ chối yêu cầu xử lý phân đoạn âm thanh.",
            )

        raise MediaPipelineError(
            "whisper_failed",
            "Không thể hoàn tất nhận diện giọng nói sau nhiều lần thử lại. Vui lòng thử lại sau.",
        )


_FASTER_WHISPER_MODEL_CACHE: dict[
    tuple[str, str, str, int, int, str | None], Any
] = {}
_FASTER_WHISPER_MODEL_LOCK = threading.Lock()


def clear_faster_whisper_model_cache() -> None:
    """Clear cached local Faster-Whisper model instances (intended for tests)."""
    with _FASTER_WHISPER_MODEL_LOCK:
        _FASTER_WHISPER_MODEL_CACHE.clear()


def _load_faster_whisper_model(
    *,
    model_size: str,
    device: str,
    compute_type: str,
    cpu_threads: int,
    num_workers: int,
    download_root: str | None,
) -> Any:
    """Lazily load and cache a thread-safe CTranslate2 WhisperModel instance."""
    cache_key = (
        model_size,
        device,
        compute_type,
        cpu_threads,
        num_workers,
        download_root,
    )
    with _FASTER_WHISPER_MODEL_LOCK:
        cached = _FASTER_WHISPER_MODEL_CACHE.get(cache_key)
        if cached is not None:
            return cached

        try:
            from faster_whisper import WhisperModel
        except ImportError as err:
            raise MediaPipelineError(
                "whisper_failed",
                "Chưa cài đặt thư viện faster-whisper cho chế độ nhận diện giọng nói cục bộ.",
            ) from err

        init_kwargs: dict[str, Any] = {
            "device": device,
            "compute_type": compute_type,
            "cpu_threads": cpu_threads,
            "num_workers": num_workers,
        }
        if download_root:
            init_kwargs["download_root"] = download_root

        logger.info(
            "Loading Faster-Whisper model model=%s device=%s compute_type=%s cpu_threads=%d num_workers=%d",
            model_size,
            device,
            compute_type,
            cpu_threads,
            num_workers,
        )
        model = WhisperModel(model_size, **init_kwargs)
        _FASTER_WHISPER_MODEL_CACHE[cache_key] = model
        return model


_SENTENCE_END_PUNCT = frozenset({"。", "？", "！", ".", "?", "!"})
_CLAUSE_COMMA_PUNCT = frozenset({",", "，", "、", ";", "；"})


def _extract_segments_from_faster_whisper(
    raw_segments: list[Any],
    *,
    pause_split_sec: float = 0.0,
    comma_split_min_chars: int = 0,
) -> list[dict[str, Any]]:
    """Convert faster-whisper Segment objects to verbose_json dicts, splitting on word pauses/clauses."""
    segments_payload: list[dict[str, Any]] = []
    next_id = 0

    for seg in raw_segments:
        score = getattr(seg, "avg_logprob", None)
        confidence = {"avg_logprob": score} if isinstance(score, (int, float)) and math.isfinite(score) else {}
        raw_words = getattr(seg, "words", None)
        words = [
            w
            for w in (raw_words or [])
            if (getattr(w, "word", "") or "").strip()
        ]
        if words:
            groups: list[list[Any]] = [[words[0]]]
            for word in words[1:]:
                prev = groups[-1][-1]
                prev_end = float(getattr(prev, "end", 0.0) or 0.0)
                curr_start = float(getattr(word, "start", prev_end) or prev_end)
                gap = curr_start - prev_end
                prev_text = (getattr(prev, "word", "") or "").rstrip()
                current_group_len = sum(
                    len((getattr(item, "word", "") or "").strip())
                    for item in groups[-1]
                )
                should_split_pause = (
                    pause_split_sec > 0.0
                    and (
                        gap >= pause_split_sec
                        or (gap >= min(pause_split_sec, 0.35) and current_group_len >= 6)
                    )
                )
                should_split_punct = (
                    pause_split_sec > 0.0
                    and bool(prev_text)
                    and prev_text[-1] in _SENTENCE_END_PUNCT
                    and current_group_len >= 2
                )
                should_split_comma = (
                    comma_split_min_chars > 0
                    and bool(prev_text)
                    and prev_text[-1] in _CLAUSE_COMMA_PUNCT
                    and current_group_len >= comma_split_min_chars
                )
                if should_split_pause or should_split_punct or should_split_comma:
                    groups.append([word])
                else:
                    groups[-1].append(word)

            for group in groups:
                text = "".join(getattr(w, "word", "") or "" for w in group).strip()
                if not text:
                    continue
                start_ts = float(getattr(group[0], "start", getattr(seg, "start", 0.0)))
                end_ts = float(getattr(group[-1], "end", getattr(seg, "end", start_ts)))
                if end_ts < start_ts:
                    end_ts = start_ts
                segments_payload.append(
                    {
                        "id": next_id,
                        "start": start_ts,
                        "end": end_ts,
                        "text": text,
                        **confidence,
                    }
                )
                next_id += 1
            continue

        text = (getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start_ts = float(seg.start)
        end_ts = max(float(seg.end), start_ts)
        segments_payload.append(
            {
                "id": int(getattr(seg, "id", next_id)),
                **confidence,
                "start": start_ts,
                "end": end_ts,
                "text": text,
            }
        )
        next_id += 1

    return segments_payload


class FasterWhisperProvider:
    """Local CTranslate2 ASR provider backed by faster-whisper."""

    def __init__(
        self,
        model_size: str | None = None,
        *,
        device: str | None = None,
        compute_type: str | None = None,
        cpu_threads: int | None = None,
        num_workers: int | None = None,
        beam_size: int | None = None,
        vad_filter: bool | None = None,
        vad_threshold: float | None = None,
        vad_min_speech_ms: int | None = None,
        vad_min_silence_ms: int | None = None,
        vad_speech_pad_ms: int | None = None,
        word_timestamps: bool | None = None,
        condition_on_previous_text: bool | None = None,
        no_speech_threshold: float | None = None,
        hallucination_silence_threshold: float | None = None,
        pause_split_sec: float | None = None,
        comma_split_min_chars: int | None = None,
        initial_prompt: str | None = None,
        download_root: str | None = None,
        max_concurrent_calls: int = 1,
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        active = config_module.settings
        self.model_size = (model_size or active.FASTER_WHISPER_MODEL).strip()
        self.device = (device or active.FASTER_WHISPER_DEVICE).strip().lower()
        self.compute_type = (
            compute_type or active.FASTER_WHISPER_COMPUTE_TYPE
        ).strip().lower()
        self.cpu_threads = (
            active.FASTER_WHISPER_CPU_THREADS
            if cpu_threads is None
            else max(0, int(cpu_threads))
        )
        self.num_workers = (
            active.FASTER_WHISPER_NUM_WORKERS
            if num_workers is None
            else max(1, int(num_workers))
        )
        self.beam_size = (
            active.FASTER_WHISPER_BEAM_SIZE
            if beam_size is None
            else max(1, int(beam_size))
        )
        self.vad_filter = (
            active.FASTER_WHISPER_VAD_FILTER
            if vad_filter is None
            else bool(vad_filter)
        )
        self.vad_threshold = (
            active.FASTER_WHISPER_VAD_THRESHOLD
            if vad_threshold is None
            else float(vad_threshold)
        )
        self.vad_min_speech_ms = (
            active.FASTER_WHISPER_VAD_MIN_SPEECH_MS
            if vad_min_speech_ms is None
            else max(0, int(vad_min_speech_ms))
        )
        self.vad_min_silence_ms = (
            active.FASTER_WHISPER_VAD_MIN_SILENCE_MS
            if vad_min_silence_ms is None
            else max(50, int(vad_min_silence_ms))
        )
        self.vad_speech_pad_ms = (
            active.FASTER_WHISPER_VAD_SPEECH_PAD_MS
            if vad_speech_pad_ms is None
            else max(0, int(vad_speech_pad_ms))
        )
        self.word_timestamps = (
            active.FASTER_WHISPER_WORD_TIMESTAMPS
            if word_timestamps is None
            else bool(word_timestamps)
        )
        self.condition_on_previous_text = (
            active.FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT
            if condition_on_previous_text is None
            else bool(condition_on_previous_text)
        )
        self.no_speech_threshold = (
            active.FASTER_WHISPER_NO_SPEECH_THRESHOLD
            if no_speech_threshold is None
            else float(no_speech_threshold)
        )
        self.hallucination_silence_threshold = (
            active.FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD
            if hallucination_silence_threshold is None
            else max(0.0, float(hallucination_silence_threshold))
        )
        self.pause_split_sec = (
            active.FASTER_WHISPER_PAUSE_SPLIT_SEC
            if pause_split_sec is None
            else max(0.0, float(pause_split_sec))
        )
        self.comma_split_min_chars = (
            active.FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS
            if comma_split_min_chars is None
            else max(0, int(comma_split_min_chars))
        )
        raw_prompt = (
            active.FASTER_WHISPER_INITIAL_PROMPT
            if initial_prompt is None
            else initial_prompt
        )
        self.initial_prompt = raw_prompt.strip() or None
        raw_root = (
            active.FASTER_WHISPER_DOWNLOAD_ROOT
            if download_root is None
            else download_root
        )
        self.download_root = raw_root.strip() or None
        self.max_concurrent_calls = max(1, int(max_concurrent_calls))
        self._shared_semaphore = semaphore
        self._semaphore_loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._shared_semaphore is not None:
            return self._shared_semaphore
        loop = asyncio.get_running_loop()
        if self._semaphore is None or self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self.max_concurrent_calls)
            self._semaphore_loop = loop
        return self._semaphore

    def _transcribe_sync(
        self,
        audio_path: Path,
        normalized_language: str | None,
    ) -> dict[str, Any]:
        model = _load_faster_whisper_model(
            model_size=self.model_size,
            device=self.device,
            compute_type=self.compute_type,
            cpu_threads=self.cpu_threads,
            num_workers=self.num_workers,
            download_root=self.download_root,
        )
        transcribe_kwargs: dict[str, Any] = {
            "beam_size": self.beam_size,
            "best_of": self.beam_size,
            "temperature": (0.0, 0.2, 0.4, 0.6),
            "vad_filter": self.vad_filter,
            "word_timestamps": self.word_timestamps,
            "condition_on_previous_text": self.condition_on_previous_text,
            "no_speech_threshold": self.no_speech_threshold,
            "compression_ratio_threshold": 2.4,
            "repetition_penalty": 1.1,
            "no_repeat_ngram_size": 3,
        }
        if self.vad_filter:
            transcribe_kwargs["vad_parameters"] = {
                "threshold": self.vad_threshold,
                "min_speech_duration_ms": self.vad_min_speech_ms,
                "min_silence_duration_ms": self.vad_min_silence_ms,
                "speech_pad_ms": self.vad_speech_pad_ms,
            }
        if self.word_timestamps and self.hallucination_silence_threshold > 0.0:
            transcribe_kwargs["hallucination_silence_threshold"] = (
                self.hallucination_silence_threshold
            )
        effective_prompt = self.initial_prompt
        if not effective_prompt and normalized_language == "zh":
            effective_prompt = "以下是普通话简体中文对话，请使用正确的中文标点符号。"
        if effective_prompt:
            transcribe_kwargs["initial_prompt"] = effective_prompt
        if normalized_language:
            transcribe_kwargs["language"] = normalized_language

        raw_segments_iter, info = model.transcribe(
            str(audio_path), **transcribe_kwargs
        )
        raw_segments = list(raw_segments_iter)

        detected_raw = getattr(info, "language", None)
        detected_language = (
            normalize_whisper_language_code(detected_raw)
            or (
                detected_raw.strip().lower()
                if isinstance(detected_raw, str) and detected_raw.strip()
                else None
            )
            or normalized_language
        )

        segments_payload = _extract_segments_from_faster_whisper(
            raw_segments,
            pause_split_sec=self.pause_split_sec if self.word_timestamps else 0.0,
            comma_split_min_chars=(
                self.comma_split_min_chars if self.word_timestamps else 0
            ),
        )

        payload: dict[str, Any] = {
            "language": detected_language,
            "language_probability": float(
                getattr(info, "language_probability", 0.0) or 0.0
            ),
            "duration": float(getattr(info, "duration", 0.0) or 0.0),
            "segments": segments_payload,
        }
        return payload

    async def transcribe_chunk(
        self,
        audio_path: Path,
        language: str | None = None,
        *,
        task_id: str | None = None,
        chunk_index: int | None = None,
        on_retry: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        del on_retry  # Local inference has no HTTP transport retries
        if not audio_path.is_file():
            raise MediaPipelineError(
                "whisper_failed",
                "Không tìm thấy phân đoạn âm thanh để nhận diện giọng nói.",
            )

        normalized_language = normalize_whisper_language_code(language)
        ctx_parts: list[str] = []
        if task_id is not None:
            ctx_parts.append(f"task_id={_sanitize_asr_log_text(task_id, max_len=64)}")
        if chunk_index is not None:
            ctx_parts.append(f"chunk_index={int(chunk_index)}")
        ctx_prefix = f" {' '.join(ctx_parts)}" if ctx_parts else ""

        semaphore = self._get_semaphore()
        started = time.monotonic()
        try:
            async with semaphore:
                payload = await asyncio.to_thread(
                    self._transcribe_sync,
                    audio_path,
                    normalized_language,
                )
        except MediaPipelineError:
            raise
        except Exception as err:
            elapsed_ms = round((time.monotonic() - started) * 1000)
            logger.warning(
                "Faster-Whisper transcription failed%s file=%s elapsed_ms=%d: %s",
                ctx_prefix,
                audio_path.name,
                elapsed_ms,
                _sanitize_asr_log_text(_format_exception_chain(err), max_len=500),
            )
            raise MediaPipelineError(
                "whisper_failed",
                "Không thể hoàn tất nhận diện giọng nói cục bộ cho phân đoạn âm thanh.",
            ) from err

        elapsed_ms = round((time.monotonic() - started) * 1000)
        logger.info(
            "Faster-Whisper transcribed%s file=%s segments=%d language=%s elapsed_ms=%d",
            ctx_prefix,
            audio_path.name,
            len(payload.get("segments") or []),
            payload.get("language") or "unknown",
            elapsed_ms,
        )
        return payload


def build_asr_provider(
    target_settings: config_module.Settings | None = None,
    *,
    provider: str | None = None,
    semaphore: asyncio.Semaphore | None = None,
    cpu_threads: int | None = None,
) -> ASRProvider:
    """Construct the configured ASR provider for TransVoice Step 1."""
    active = target_settings or config_module.settings
    provider_name = config_module.parse_asr_provider(provider or active.ASR_PROVIDER)
    if provider_name == "groq":
        asr_kwargs: dict[str, Any] = {
            "api_key": active.GROQ_API_KEY,
            "max_concurrent_calls": active.MAX_CONCURRENT_WHISPER_CALLS,
        }
        if (
            semaphore is not None
            and "semaphore" in inspect.signature(GroqWhisperProvider).parameters
        ):
            asr_kwargs["semaphore"] = semaphore
        return GroqWhisperProvider(**asr_kwargs)

    fw_kwargs: dict[str, Any] = {
        "model_size": active.FASTER_WHISPER_MODEL,
        "device": active.FASTER_WHISPER_DEVICE,
        "compute_type": active.FASTER_WHISPER_COMPUTE_TYPE,
        "cpu_threads": (
            int(cpu_threads)
            if cpu_threads is not None
            else active.FASTER_WHISPER_CPU_THREADS
        ),
        "num_workers": active.FASTER_WHISPER_NUM_WORKERS,
        "beam_size": active.FASTER_WHISPER_BEAM_SIZE,
        "vad_filter": active.FASTER_WHISPER_VAD_FILTER,
        "vad_threshold": active.FASTER_WHISPER_VAD_THRESHOLD,
        "vad_min_speech_ms": active.FASTER_WHISPER_VAD_MIN_SPEECH_MS,
        "vad_min_silence_ms": active.FASTER_WHISPER_VAD_MIN_SILENCE_MS,
        "vad_speech_pad_ms": active.FASTER_WHISPER_VAD_SPEECH_PAD_MS,
        "word_timestamps": active.FASTER_WHISPER_WORD_TIMESTAMPS,
        "condition_on_previous_text": active.FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT,
        "no_speech_threshold": active.FASTER_WHISPER_NO_SPEECH_THRESHOLD,
        "hallucination_silence_threshold": active.FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD,
        "pause_split_sec": active.FASTER_WHISPER_PAUSE_SPLIT_SEC,
        "comma_split_min_chars": active.FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS,
        "initial_prompt": active.FASTER_WHISPER_INITIAL_PROMPT,
        "download_root": active.FASTER_WHISPER_DOWNLOAD_ROOT,
        "max_concurrent_calls": active.MAX_CONCURRENT_WHISPER_CALLS,
    }
    if (
        semaphore is not None
        and "semaphore" in inspect.signature(FasterWhisperProvider).parameters
    ):
        fw_kwargs["semaphore"] = semaphore
    return FasterWhisperProvider(**fw_kwargs)
