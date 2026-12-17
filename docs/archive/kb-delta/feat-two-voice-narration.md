# Two dubbing roles

Parent `feat/video-speaker-mapping` at `8d184c0`. Inherit `.kb-delta/feat-video-speaker-mapping.md`.

## SRT processing and review

Speech-turn identities remain internal to acoustic analysis. User-facing role IDs are 1 (male) and 2 (female), with 0 reserved for unresolved speech. Estimate pitch across voiced frames using Praat autocorrelation, checking up to three samples per internal identity. Prefer existing human role choices. Estimate remaining cues from their own audio where possible. Conflicting or insufficient evidence can require review. This suggests dubbing roles and does not establish a speaker's gender.

Single-pass FFmpeg audio decoding: `media_processor.extract_audio_segments` supports multi-output extraction (`chunk_%03d.mp3` + shared `segments/audio.wav` 16 kHz mono PCM) in one FFmpeg pass during `run_srt_stage`. `speaker_review.analyze` accepts `audio_wav` and reuses that single WAV across diarization (`turns_for`), identity pitch estimation (`voice_roles.infer`), and per-cue pitch fallback (`voice_roles.resolve_remaining`) with zero extra FFmpeg decodes (or at most 1 decode when invoked standalone outside `run_srt_stage`). `audio.wav` lives in task scratch `segments/` so it is reused on transient retry and auto-cleaned with task scratch on completion.

Version the task sidecar and migrate market drafts on access. Retain text, split boundaries and existing warnings. Legacy pending synthesis returns to review after conversion. Preserve the clean SRT. Labeled exports use the Vietnamese role names. No schema migration.

## TTS interface and API

The two voice IDs are configured once per market through the existing market PATCH API directly in the TTS workspace. Added `GET /api/v1/tts/states` returning per-user `(task_id, market_id)` narration states in a single joined query. The `/tts` workspace uses a Master-Detail popup layout consistent with `/srt` and `/translate`: `TtsQueueTable.tsx` displays the full video list with status/source/market filters, search, inline step/market controls, and 20-item `PaginationBar`; clicking a video opens `NarrationPanel.tsx` as a popup modal (`max-w-6xl`, `max-h-[90vh]`, `Esc`/backdrop close) showing SRT + voice review cues with voice-role filter tabs, search, 30-cue `PaginationBar`, a one-click `Tự động gán nam/nữ` button (nearest-neighbor timeline assignment with dominant-role fallback + auto-confirmation for `speaker == 0` cues), non-blocking original audio preview, inline split, warning confirmation, and MP3 playback/download. Kept `"Chưa xác định rõ người nói"` strictly for unresolved `speaker == 0` cues (`voice_roles.sanitize_warnings`, `speaker_review.align`, `endpoints/narration.view`) and deduplicated the unresolved "Cần nghe lại" label in both `SrtCompareModal.tsx` and `NarrationPanel.tsx`. Reject additional roles server-side. Use the selected market voices when generating audio.

## Verification and pending Master KB updates

Verified the existing 166-identity video and its saved draft retained all 1,555 review intervals and texts. Both now contain 526 male-role rows, 568 female-role rows and 461 unresolved rows. No listening-based accuracy audit performed. Frontend build, 56 client tests and Chromium review flow passed. Backend had 173 passes and two known failures in Drive OAuth scopes and upload settings validation. Single-pass FFmpeg multi-output and WAV reuse verified with 50/50 passing backend tests (`test_speaker_narration.py`, `test_phase3_media_pipeline.py`, `test_phase3_runtime_fixes.py`, `test_worker_stage_logging.py`, `test_phase3_vps_readiness.py`).

Upon merge update State, the ASR/SRT workflow, the TTS review and market configuration contract, and the testing record. Record the decision to use two fixed dubbing roles with an explicit manual-review state in the Decision Log.
