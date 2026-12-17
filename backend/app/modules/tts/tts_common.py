"""Shared TTS constants and error types used by every TTS engine."""

from __future__ import annotations

from typing import Literal


SAMPLE_RATE = 24000
BYTES_PER_MS = SAMPLE_RATE * 2 // 1000  # 16-bit mono PCM -> 48 bytes/ms
MAX_NATURAL_ATEMPO = 2.0

VoiceGender = Literal["male", "female"]


class TtsEngineError(RuntimeError):
    """User-actionable TTS synthesis or voice sample validation error."""


class GeminiEmptyAudioError(TtsEngineError):
    """Raised when Gemini TTS returns HTTP 200 without audio inlineData."""

    def __init__(
        self,
        message: str,
        *,
        finish_reason: str = "",
        block_reason: str = "",
    ) -> None:
        super().__init__(message)
        self.finish_reason = finish_reason
        self.block_reason = block_reason


class DurationExceededError(RuntimeError):
    """Raised when synthesized speech still exceeds the subtitle cue window."""
