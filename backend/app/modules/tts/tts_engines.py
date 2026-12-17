"""TTS synthesis engines (Edge TTS and OmniVoice remote/local) and voice sample processing.

Public entry point re-exporting the TTS engine API. Implementations live in:
- ``tts_common``: shared constants and error types
- ``tts_voice_samples``: voice reference sample storage and normalization
- ``tts_audio``: PCM decoding, trimming, tempo and cue-window fitting
- ``tts_omnivoice_local``: in-process OmniVoice runner
- ``tts_omnivoice``: OmniVoice remote/batch/cue synthesis and health check
- ``tts_gemini``: Gemini TTS synthesis, pricing and health check
"""

from __future__ import annotations

from backend.app.modules.tts.tts_audio import (
    apply_pcm_atempo,
    decode_audio_to_pcm24k,
    decode_mp3_bytes_to_pcm24k,
    decode_wav_bytes_to_pcm24k,
    fit_pcm_to_window,
    has_active_speech,
    trim_pcm_silence,
)
from backend.app.modules.tts.tts_common import (
    BYTES_PER_MS,
    MAX_NATURAL_ATEMPO,
    SAMPLE_RATE,
    DurationExceededError,
    GeminiEmptyAudioError,
    TtsEngineError,
    VoiceGender,
)
from backend.app.modules.tts.tts_gemini import (
    DEFAULT_GEMINI_VOICE_FEMALE,
    DEFAULT_GEMINI_VOICE_MALE,
    GEMINI_API_BASE_URL,
    check_gemini_tts_health,
    estimate_gemini_tts_cost_usd,
    resolve_gemini_tts_rates,
    synthesize_gemini_tts_pcm,
)
from backend.app.modules.tts.tts_omnivoice import (
    check_omnivoice_health,
    register_omnivoice_voice,
    synthesize_omnivoice_batch_pcm,
    synthesize_omnivoice_cue_pcm,
    synthesize_omnivoice_remote_pcm,
)
from backend.app.modules.tts.tts_voice_samples import (
    VOICE_SAMPLE_MAX_BYTES,
    VOICE_SAMPLE_MAX_SECONDS,
    VOICE_SAMPLE_MIN_SECONDS,
    VOICE_SAMPLE_SLOTS,
    VoiceSampleMetadata,
    delete_voice_sample_file,
    file_sha256,
    normalize_voice_sample,
    resolve_voice_sample_file,
    voice_sample_path,
    voices_root,
)

__all__ = [
    "BYTES_PER_MS",
    "DEFAULT_GEMINI_VOICE_FEMALE",
    "DEFAULT_GEMINI_VOICE_MALE",
    "GEMINI_API_BASE_URL",
    "MAX_NATURAL_ATEMPO",
    "SAMPLE_RATE",
    "VOICE_SAMPLE_MAX_BYTES",
    "VOICE_SAMPLE_MAX_SECONDS",
    "VOICE_SAMPLE_MIN_SECONDS",
    "VOICE_SAMPLE_SLOTS",
    "DurationExceededError",
    "GeminiEmptyAudioError",
    "TtsEngineError",
    "VoiceGender",
    "VoiceSampleMetadata",
    "apply_pcm_atempo",
    "check_gemini_tts_health",
    "check_omnivoice_health",
    "decode_audio_to_pcm24k",
    "decode_mp3_bytes_to_pcm24k",
    "decode_wav_bytes_to_pcm24k",
    "delete_voice_sample_file",
    "estimate_gemini_tts_cost_usd",
    "file_sha256",
    "fit_pcm_to_window",
    "has_active_speech",
    "normalize_voice_sample",
    "register_omnivoice_voice",
    "resolve_gemini_tts_rates",
    "resolve_voice_sample_file",
    "synthesize_gemini_tts_pcm",
    "synthesize_omnivoice_batch_pcm",
    "synthesize_omnivoice_cue_pcm",
    "synthesize_omnivoice_remote_pcm",
    "trim_pcm_silence",
    "voice_sample_path",
    "voices_root",
]
