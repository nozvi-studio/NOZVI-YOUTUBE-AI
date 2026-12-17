import asyncio
from pathlib import Path
from types import SimpleNamespace
import sys
import types

import pytest

from backend.app.core import config as config_module
from backend.app.modules.asr import asr_provider
from backend.app.shared.media_processor import (
    ChunkTranscript,
    MediaPipelineError,
    render_srt_from_chunks,
)


def _make_fake_faster_whisper_module(
    *,
    init_calls: list[tuple[str, dict]],
    transcribe_calls: list[tuple[str, dict]],
    segments_factory=None,
    info_factory=None,
    raise_on_transcribe: Exception | None = None,
):
    class FakeWhisperModel:
        def __init__(self, model_size_or_path: str, **kwargs):
            init_calls.append((model_size_or_path, kwargs))

        def transcribe(self, audio_path: str, **kwargs):
            transcribe_calls.append((audio_path, kwargs))
            if raise_on_transcribe is not None:
                raise raise_on_transcribe
            segs = (
                segments_factory()
                if segments_factory is not None
                else [
                    SimpleNamespace(id=0, start=0.0, end=2.5, text="  Xin chao the gioi  "),
                    SimpleNamespace(id=1, start=2.5, end=3.0, text="   "),
                    SimpleNamespace(id=2, start=3.0, end=5.2, text="Day la ban thu"),
                ]
            )
            info = (
                info_factory()
                if info_factory is not None
                else SimpleNamespace(
                    language="Vietnamese",
                    language_probability=0.98,
                    duration=5.2,
                )
            )
            return iter(segs), info

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = FakeWhisperModel  # type: ignore[attr-defined]
    return fake_mod


def test_faster_whisper_provider_transcribes_and_reuses_cached_model(
    monkeypatch, tmp_path: Path
):
    asr_provider.clear_faster_whisper_model_cache()
    init_calls: list[tuple[str, dict]] = []
    transcribe_calls: list[tuple[str, dict]] = []
    fake_mod = _make_fake_faster_whisper_module(
        init_calls=init_calls,
        transcribe_calls=transcribe_calls,
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)

    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"fake-mp3-data")

    provider = asr_provider.FasterWhisperProvider(
        model_size="small",
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        num_workers=1,
        beam_size=5,
        vad_filter=True,
        download_root=str(tmp_path / "models"),
    )

    payload_first = asyncio.run(
        provider.transcribe_chunk(
            audio_file,
            language=None,
            task_id="task-1",
            chunk_index=0,
        )
    )
    payload_second = asyncio.run(
        provider.transcribe_chunk(
            audio_file,
            language="Vietnamese",
            task_id="task-1",
            chunk_index=1,
        )
    )

    assert len(init_calls) == 1
    assert init_calls[0][0] == "small"
    assert init_calls[0][1] == {
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": 4,
        "num_workers": 1,
        "download_root": str(tmp_path / "models"),
    }

    assert len(transcribe_calls) == 2
    assert "language" not in transcribe_calls[0][1]
    assert transcribe_calls[0][1]["vad_filter"] is True
    assert transcribe_calls[0][1]["vad_parameters"] == {
        "threshold": 0.3,
        "min_speech_duration_ms": 100,
        "min_silence_duration_ms": 300,
        "speech_pad_ms": 300,
    }
    assert transcribe_calls[0][1]["word_timestamps"] is True
    assert transcribe_calls[0][1]["condition_on_previous_text"] is False
    assert transcribe_calls[0][1]["no_speech_threshold"] == pytest.approx(0.6)
    assert "hallucination_silence_threshold" not in transcribe_calls[0][1]
    assert transcribe_calls[0][1]["beam_size"] == 5
    assert transcribe_calls[1][1]["language"] == "vi"

    assert payload_first["language"] == "vi"
    assert payload_first["language_probability"] == pytest.approx(0.98)
    assert payload_first["duration"] == pytest.approx(5.2)
    assert payload_first["segments"] == [
        {"id": 0, "start": 0.0, "end": 2.5, "text": "Xin chao the gioi"},
        {"id": 2, "start": 3.0, "end": 5.2, "text": "Day la ban thu"},
    ]
    assert payload_second["language"] == "vi"

    srt_output = render_srt_from_chunks(
        [
            ChunkTranscript(
                chunk_index=0,
                start_ms=0,
                end_ms=5200,
                transcript_json=payload_first,
            )
        ]
    )
    assert "Xin chao the gioi" in srt_output
    assert "Day la ban thu" in srt_output
    asr_provider.clear_faster_whisper_model_cache()


def test_faster_whisper_provider_missing_file_raises_media_pipeline_error(tmp_path: Path):
    provider = asr_provider.FasterWhisperProvider(model_size="small")
    with pytest.raises(MediaPipelineError) as exc_info:
        asyncio.run(provider.transcribe_chunk(tmp_path / "missing.mp3"))
    assert exc_info.value.code == "whisper_failed"


def test_faster_whisper_provider_wraps_runtime_errors(monkeypatch, tmp_path: Path):
    asr_provider.clear_faster_whisper_model_cache()
    fake_mod = _make_fake_faster_whisper_module(
        init_calls=[],
        transcribe_calls=[],
        raise_on_transcribe=RuntimeError("ctranslate2 decode failure"),
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)

    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"fake-mp3-data")

    provider = asr_provider.FasterWhisperProvider(model_size="small")
    with pytest.raises(MediaPipelineError) as exc_info:
        asyncio.run(provider.transcribe_chunk(audio_file, task_id="task-err", chunk_index=0))
    assert exc_info.value.code == "whisper_failed"
    asr_provider.clear_faster_whisper_model_cache()


def test_build_asr_provider_routes_by_setting(monkeypatch):
    monkeypatch.setenv("ASR_PROVIDER", "faster_whisper")
    monkeypatch.setenv("FASTER_WHISPER_MODEL", "medium")
    monkeypatch.setenv("FASTER_WHISPER_DEVICE", "cpu")
    monkeypatch.setenv("FASTER_WHISPER_COMPUTE_TYPE", "int8")
    monkeypatch.setenv("FASTER_WHISPER_CPU_THREADS", "6")
    monkeypatch.setenv("FASTER_WHISPER_NUM_WORKERS", "2")
    monkeypatch.setenv("FASTER_WHISPER_BEAM_SIZE", "3")
    monkeypatch.setenv("FASTER_WHISPER_VAD_FILTER", "false")
    fw_settings = config_module.Settings()

    fw_provider = asr_provider.build_asr_provider(fw_settings)
    assert isinstance(fw_provider, asr_provider.FasterWhisperProvider)
    assert fw_provider.model_size == "medium"
    assert fw_provider.device == "cpu"
    assert fw_provider.compute_type == "int8"
    assert fw_provider.cpu_threads == 6
    assert fw_provider.num_workers == 2
    assert fw_provider.beam_size == 3
    assert fw_provider.vad_filter is False

    monkeypatch.setenv("ASR_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_123")
    groq_settings = config_module.Settings()

    groq_provider = asr_provider.build_asr_provider(groq_settings)
    assert isinstance(groq_provider, asr_provider.GroqWhisperProvider)
    assert groq_provider.api_key == "gsk_test_123"


def test_validate_phase3_runtime_settings_asr_provider_rules(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:secret@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require",
    )
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "a" * 64)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csec")
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "https://studio.example.com/api/v1/drive/oauth/callback",
    )
    monkeypatch.setenv("CORS_ORIGINS", "https://studio.example.com")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("ASR_PROVIDER", "faster_whisper")

    # faster_whisper in production does NOT require GROQ_API_KEY
    cfg = config_module.Settings()
    cfg.validate_phase3_runtime_settings()

    # groq in production DOES require GROQ_API_KEY
    cfg.ASR_PROVIDER = "groq"
    with pytest.raises(ValueError, match="nhận diện giọng nói"):
        cfg.validate_phase3_runtime_settings()

    # Invalid ASR_PROVIDER fails fast
    cfg.ASR_PROVIDER = "unknown_asr"
    with pytest.raises(ValueError, match="ASR_PROVIDER"):
        cfg.validate_phase3_runtime_settings()

    # Invalid faster_whisper device fails fast
    cfg.ASR_PROVIDER = "faster_whisper"
    cfg.FASTER_WHISPER_DEVICE = "tpu"
    with pytest.raises(ValueError, match="FASTER_WHISPER_DEVICE"):
        cfg.validate_phase3_runtime_settings()

    # Invalid VAD threshold fails fast
    cfg.FASTER_WHISPER_DEVICE = "cpu"
    cfg.FASTER_WHISPER_VAD_THRESHOLD = 1.2
    with pytest.raises(ValueError, match="FASTER_WHISPER_VAD_THRESHOLD"):
        cfg.validate_phase3_runtime_settings()


def test_faster_whisper_word_timestamps_pause_splitting_and_initial_prompt(
    monkeypatch, tmp_path: Path
):
    asr_provider.clear_faster_whisper_model_cache()
    init_calls: list[tuple[str, dict]] = []
    transcribe_calls: list[tuple[str, dict]] = []

    def _segments_with_words():
        return [
            SimpleNamespace(
                id=0,
                start=0.0,
                end=10.0,
                text="这栋市中心的别墅可是你花八千万买的",
                words=[
                    SimpleNamespace(start=1.2, end=2.0, word="这栋市中心的别墅"),
                    SimpleNamespace(start=2.8, end=4.1, word="可是你花八千万买的"),
                ],
            )
        ]

    fake_mod = _make_fake_faster_whisper_module(
        init_calls=init_calls,
        transcribe_calls=transcribe_calls,
        segments_factory=_segments_with_words,
        info_factory=lambda: SimpleNamespace(
            language="zh",
            language_probability=0.99,
            duration=10.0,
        ),
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)

    audio_file = tmp_path / "chunk_000.mp3"
    audio_file.write_bytes(b"fake-mp3-data")

    provider = asr_provider.FasterWhisperProvider(
        model_size="large-v3-turbo",
        word_timestamps=True,
        pause_split_sec=0.45,
        initial_prompt="以下是普通话简体中文对话。",
    )
    payload = asyncio.run(provider.transcribe_chunk(audio_file))

    assert transcribe_calls[0][1]["initial_prompt"] == "以下是普通话简体中文对话。"
    assert payload["language"] == "zh"
    assert payload["segments"] == [
        {"id": 0, "start": 1.2, "end": 2.0, "text": "这栋市中心的别墅"},
        {"id": 1, "start": 2.8, "end": 4.1, "text": "可是你花八千万买的"},
    ]

    # Verify comma splitting on long clauses even when gap < pause_split_sec
    comma_segs = asr_provider._extract_segments_from_faster_whisper(
        [
            SimpleNamespace(
                id=0,
                start=0.0,
                end=5.0,
                text="这栋市中心的别墅,可是你花八千万买的",
                words=[
                    SimpleNamespace(start=0.5, end=2.0, word="这栋市中心的别墅,"),
                    SimpleNamespace(start=2.05, end=4.0, word="可是你花八千万买的"),
                ],
            )
        ],
        pause_split_sec=0.5,
        comma_split_min_chars=8,
    )
    assert comma_segs == [
        {"id": 0, "start": 0.5, "end": 2.0, "text": "这栋市中心的别墅,"},
        {"id": 1, "start": 2.05, "end": 4.0, "text": "可是你花八千万买的"},
    ]
    asr_provider.clear_faster_whisper_model_cache()
