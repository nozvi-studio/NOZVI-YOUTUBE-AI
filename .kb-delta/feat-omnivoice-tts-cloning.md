# KB Delta: `feat/omnivoice-tts-cloning`

- **Branch:** `feat/omnivoice-tts-cloning`
- **Parent Branch:** `feat/two-voice-narration` (`.kb-delta/feat-two-voice-narration.md`)
- **Status:** Unmerged (Verified locally; pending merge to `main`)

---

## 1. Affected Notion Master KB Domain Pages (To Apply on Merge)

### Architecture & Media Pipeline
- **TTS Engine Abstraction (`backend/app/services/tts_engines.py`):**
  - Supports `edge_tts` (unchanged) and `omnivoice` (zero-shot voice cloning).
  - **OmniVoice Dual Mode:**
    - *Remote GPU HTTP Mode (preferred):* Calls `POST {OMNIVOICE_API_URL}/v1/audio/speech/clone` with multipart `ref_audio`, `text`, `ref_text`, `speed`, `duration`, and optional Bearer `OMNIVOICE_API_KEY`.
    - *Local Worker Mode (lazy fallback):* Lazy-loads `k2-fsa/OmniVoice` only when `OMNIVOICE_API_URL` is unset, with per-reference `voice_clone_prompt` caching. Local `.venv` stays lightweight (no `torch`/`omnivoice` required).
  - **Auto Duration Fitting & Auto-Split (`omnivoice`):** `narration.auto_split_long_lines()` automatically splits long cues (`> 120` chars, `> 8s`, or exceeding market CPS budget) at natural punctuation/whitespace boundaries with proportional timestamps. `tts_engines` trims leading/trailing silence in pure NumPy (`0` FFmpeg subprocesses), borrows up to `450 ms` of inter-cue silence when available, retries once with OmniVoice native `duration` target, and applies FFmpeg `atempo` up to `2.0x`.
  - **GPU Batch Inference & Voice Caching:** `scripts/omnivoice_server.py` exposes `POST /v1/voices/register` (caches `voice_clone_prompt` by `voice_id`) and `POST /v1/audio/speech/clone-batch` (runs native `model.generate(text=[...], num_step=16)` in batches of `OMNIVOICE_BATCH_SIZE=8` grouped by voice role, with automatic single-cue fallback).
  - **Realtime Narration Progress:** `narration.render()` writes throttled `draft["progress"] = {completed, total, percent, stage}` (`preparing | synthesizing | encoding | done`) exposed via `GET /api/v1/tts/states` and `GET /api/v1/tts/{task_id}/{market_id}` and rendered as a live progress bar in `TtsQueueTable.tsx` and `NarrationPanel.tsx`.
  - **Non-Blocking Narration Worker (`backend/app/services/narration.py` & `runner.py`):** Claims pending jobs (`preparing`/`queued`) -> commits `state='running'` to release DB lock -> runs synthesis outside DB transaction -> commits final `review`/`ready`/`failed`. Startup calls `narration.reclaim_interrupted_jobs()` to recover interrupted `running` jobs.
- **Standalone GPU Server Script (`scripts/omnivoice_server.py`) & `backend/requirements-omnivoice.txt`:**
  - Ready-to-run FastAPI server exposing `GET /health` and `POST /v1/audio/speech/clone` with SHA-256 `voice_clone_prompt` LRU caching and async GPU inference lock for RunPod, Colab, or CUDA VPS deployments.

### Database Schema & Migrations
- **Migration `0011_market_voice_samples`** (revises `0010_narrations`):
  - `public.market_global_config`: added `omnivoice_api_url` (`TEXT NOT NULL DEFAULT ''`), `omnivoice_api_key` (`TEXT NOT NULL DEFAULT ''`).
  - `public.markets`: added `tts_ref_audio_male`, `tts_ref_text_male`, `tts_ref_audio_female`, `tts_ref_text_female` (`TEXT NOT NULL DEFAULT ''`).
- **Storage:** Per-market normalized reference voices (mono 24 kHz 16-bit WAV, validated 2–30s, max 20 MB) stored at `MEDIA_DATA_DIR/.voices/<market_id>/<gender>.wav`.

### API Contract
- `GET/PATCH /api/v1/markets/config`: now exposes `omnivoiceApiUrl`, `hasOmnivoiceApiKey` (write-only key), and accepts `omnivoiceApiUrl` / `omnivoiceApiKey`.
- `POST /api/v1/markets/config/omnivoice-health`: probes remote OmniVoice server `/health` (or local runtime readiness).
- `POST /api/v1/markets/{market_id}/voice-sample/{gender}` (`male | female`): uploads and normalizes reference voice sample + optional `refText`.
- `GET /api/v1/markets/{market_id}/voice-sample/{gender}`: streams normalized WAV for UI preview.
- `DELETE /api/v1/markets/{market_id}/voice-sample/{gender}`: deletes voice sample file and clears DB fields.
- `PUT /api/v1/tts/{task_id}/{market_id}` (`generate=True`): accepts both `edge_tts` and `omnivoice`; for `omnivoice`, uses uploaded male/female voice samples when present or automatically falls back to OmniVoice Voice Design (`instruct="male"` / `"female"`) when omitted. Confirmed empty-text cues are allowed and skipped during audio rendering.
- `POST /api/v1/tts/{task_id}/{market_id}/generate`: queues TTS synthesis directly from the already-reviewed saved draft (used by the outer `Tạo giọng đọc` button on `TtsQueueTable.tsx`).

### Frontend UI
- `src/client/utils/translationPrompt.ts`: added `omnivoice` (`OmniVoice (Clone giọng mẫu)`).
- `src/client/components/workspace/VoiceSampleEditor.tsx`: reusable Male/Female voice sample uploader, optional transcript input, audio preview player, and delete control.
- `src/client/components/workspace/MarketsWorkspace.tsx`: OmniVoice server URL/key inputs + "Kiểm tra kết nối" button in shared config; `VoiceSampleEditor` inside market edit modal.
- `src/client/components/workspace/TransVoiceWorkspace.tsx`, `NarrationPanel.tsx`, `TtsQueueTable.tsx`: inline `VoiceSampleEditor` in Step 3 `/tts` when provider is `omnivoice`, plus `running` state badge and polling support.

---

## 2. Verification Results
- `pytest backend/tests/test_speaker_narration.py`: **14/14 passed** (1.73s).
- `npm test`: **56/56 passed** (incl. `uiCopyGuardrail.test.js`).
- `npm run build`: **Passed** (`tsc --noEmit` + `vite build`, 0 errors).
- `alembic -c backend/alembic.ini upgrade head`: applied `0011_market_voice_samples`.


## Update: Edge TTS Concurrency/Fitting Upgrade & Gemini TTS API

### Database & Config
- Added Alembic migration `backend/alembic/versions/0012_gemini_tts_config.py` (revises `0011_market_voice_samples`):
  - `public.market_global_config`: added `gemini_api_key_encrypted` (`TEXT NOT NULL DEFAULT ''`, encrypted via `AES-256-GCM` using `TOKEN_ENCRYPTION_KEY`, `AAD = "market_global_config:gemini_api_key"`) and `gemini_tts_model` (`TEXT NOT NULL DEFAULT 'gemini-2.5-flash-preview-tts'`).
- Added env fallbacks in `backend/app/core/config.py` and `.env.example`: `EDGE_TTS_CONCURRENCY=4`, `GEMINI_API_KEY`, `GEMINI_TTS_MODEL=gemini-2.5-flash-preview-tts`, `GEMINI_TTS_CONCURRENCY=4`, `GEMINI_TTS_TIMEOUT_SECONDS=60`.
- Added `encrypt_secret()` / `decrypt_secret()` helpers in `backend/app/services/token_crypto.py`.

### Backend TTS Engines & Endpoints
- `backend/app/services/tts_engines.py`:
  - Added shared `fit_pcm_to_window()` (NumPy silence trim + natural `atempo` up to `2.0x` + optional short-cue compression).
  - Added `synthesize_gemini_tts_pcm()` calling `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` (`x-goog-api-key`, `responseModalities: ["AUDIO"]`, raw 24 kHz 16-bit mono PCM) with verbatim read-aloud prompt directive and exponential-backoff retry on `429`/`5xx`/network errors.
  - Added `check_gemini_tts_health()` and `check_edge_tts_health()`.
- `backend/app/services/narration.py` & `backend/app/api/v1/endpoints/narration.py`:
  - Enabled `auto_split_long_lines()` and shared duration fitting for `edge_tts`, `gemini_tts`, and `omnivoice`.
  - Upgraded `edge_tts` rendering to run concurrently (`EDGE_TTS_CONCURRENCY=4`) with 3-attempt backoff retry, inter-cue `450ms` silence borrowing, and realtime `draft["progress"]`.
  - Added `gemini_tts` rendering (`GEMINI_TTS_CONCURRENCY=4`, default voices `Puck`/`Kore` when market voice IDs are blank or Edge-formatted) and automatic `api_usage_logs` recording (`service_type="tts"`, `provider="gemini_tts"`).
- `backend/app/api/v1/endpoints/markets.py` & `backend/app/services/market_service.py`:
  - Added `POST /api/v1/markets/config/tts-health` supporting `edge_tts`, `gemini_tts`, and `omnivoice`.
  - `MarketGlobalConfigResponse` exposes `hasGeminiApiKey` (write-only) and `geminiTtsModel`.

### Frontend UI
- `src/client/utils/translationPrompt.ts`: added `gemini_tts` (`Gemini TTS (API Key)`), `GEMINI_TTS_MODEL_OPTIONS`, `EDGE_VOICE_PRESETS`, and `GEMINI_VOICE_PRESETS`.
- `src/client/components/workspace/MarketsWorkspace.tsx`: added provider-specific config panels and unified "Kiểm tra kết nối" action for `edge_tts`, `gemini_tts`, and `omnivoice`.
- `src/client/components/workspace/TransVoiceWorkspace.tsx`: added Gemini API key configuration status badge in Step 3 `/tts`.

### Verification
- `alembic -c backend/alembic.ini upgrade head`: applied `0012_gemini_tts_config`.
- `python -m pytest backend/tests/test_speaker_narration.py -v`: 20/20 passed.
- `npm test`: 56/56 passed (includes `uiCopyGuardrail.test.js`).
- `npm run build`: passed (`tsc --noEmit` + `vite build`, 0 errors).
- Live health & synthesis checks: verified `check_edge_tts_health()` (318 voices) and `check_gemini_tts_health()` + Korean cue synthesis (`gemini-2.5-flash-preview-tts`, 24 kHz PCM).


## Update: Per-Cue Checkpoint Resume & Runtime Auto-Split / Adaptive Fitting

- **Per-Cue Disk Cache & Resume (`backend/app/services/narration.py`):**
  - Added `cue_cache_dir(task, market)` (`MEDIA_DATA_DIR/.narration/<task_id>/.cache/<market_id>/<sha256>.pcm`) with atomic `.tmp -> .pcm` writes across `edge_tts`, `gemini_tts`, and `omnivoice`.
  - Subsequent runs after an error or interruption skip already-synthesized cues from cache and resume directly from where the previous run stopped; cache directory is cleaned up once the final MP3 is atomically replaced.
  - Preserved `draft["progress"]` (with `stage="failed"`) on job failure so both `TtsQueueTable.tsx` and `NarrationPanel.tsx` display saved progress.
- **Resume-Friendly Queue Endpoint (`backend/app/api/v1/endpoints/narration.py`):**
  - Updated `POST /api/v1/tts/{task_id}/{market_id}/generate` so prior `LineTooLong` warnings on `failed` jobs no longer block resuming with HTTP 422 (while still enforcing speaker assignment and non-duration review warnings).
- **Auto-Split & Adaptive Duration Fitting (`backend/app/services/narration.py`, `backend/app/services/tts_engines.py`):**
  - Tightened `auto_split_long_lines()` (`max_chars=100`, `dur_ms >= 1400`, midpoint fallback for unspaced CJK/Korean strings).
  - Added runtime 2-part auto-split fallback for `edge_tts` and `gemini_tts` if a cue still exceeds its window.
  - Enabled adaptive chained `atempo` (`has_active_speech()` check, up to `3.5x` or `4.5x` for `<= 1.2s` exclamations) for `edge_tts` as well as `gemini_tts`/`omnivoice`, plus `+450ms` tail allowance on multi-cue Edge TTS jobs.
- **Frontend Resume UI (`TtsQueueTable.tsx`, `NarrationPanel.tsx`):**
  - Added checkpoint progress indicator (`Đã lưu X/Y câu (Z%)`) and `"Tiếp tục giọng đọc"` / `"Thử lại giọng đọc"` actions when `state === "failed"`.
- **Verification:** `python -m pytest backend/tests/test_speaker_narration.py -v` (21/21 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Skip Punctuation-Only Cues & Export Readable MP3

- `backend/app/services/narration.py`:
  - Added `_has_speakable_text(text)` (`any(ch.isalnum() for ch in text)`) to skip punctuation-only cues (such as `-`, `...`, `?!`) across `edge_tts`, `gemini_tts`, and `omnivoice`, preventing `NoAudioReceived` failures.
  - Added `export_path(task, market)` to atomically copy the finished MP3 to `<video_folder>/<video_stem>.<MARKET_CODE>.mp3` (e.g. `data/TT062415/TT062415.KR.mp3`) alongside the video and translated SRT.
- Verification: `python -m pytest backend/tests/test_speaker_narration.py -v` (22/22 passed).

## Update: Step 2 Batch Checkpoint & Step 3 SSE Push Optimization

- **Step 2 Claude Translation Checkpoint (`backend/app/services/srt_translator.py`):**
  - Added content-addressed per-batch disk cache (`data/.translation-cache/<task_id>/<market_id>/<sha256[:24]>/batch_<idx>.json`, atomic `.json.tmp -> .json`) keyed by `SHA-256(original_srt + system_prompt + model + batch_size)`.
  - Interrupted or failed translations resume without re-calling Claude for completed batches or double-charging `api_usage_logs`; cache directory is cleaned up after writing the final `<video>.<MARKET_CODE>.srt`.
- **Step 3 Narration SSE Push (`backend/app/services/batch_state.py`, `narration.py`, `endpoints/narration.py`):**
  - Added `emit_narration_update()` publishing lightweight `narration_update` events (`taskId`, `marketId`, `state`, `version`, `message`, `progress`) on PostgreSQL channel `dub_task_progress`.
  - Emitted on `preparing`, `queued`, `running`, throttled `report_progress`, and terminal states (`review`, `ready`, `failed`).
- **Frontend SSE Subscription (`transvoice.ts`, `transVoiceApi.ts`, `TransVoiceUploadContext.tsx`, `TransVoiceWorkspace.tsx`, `NarrationPanel.tsx`):**
  - Added `narration_update` parsing and `subscribeNarrationUpdates()` fan-out over the existing single SSE stream.
  - Replaced Step 3 `3s` table polling and `2.5s` modal polling with SSE push while connected; retained a slow `15s` visibility-aware safety fallback only when SSE is disconnected, and fetch full `draft.lines` once when settling into `review`/`ready`/`failed`.
- **Verification:** `python -m pytest backend/tests/test_speaker_narration.py -v` (24/24 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Auto-Chain Pipeline Steps & Mid-Run Pause on Untick

- **Prerequisite Cascade (`backend/app/schemas/transvoice.py`, `src/client/components/workspace/transvoice/BatchQueueTable.tsx`, `TransVoiceWorkspace.tsx`):**
  - Enforced step dependencies (`tts` -> `["srt", "translate", "tts"]`; `translate` -> `["srt", "translate"]`; unticking `translate` also unticks `tts`; `srt` stays base step) and required `targetMarketId` selection before submitting staged items with `translate` or `tts`.
- **End-to-End Auto-TTS (`backend/app/services/narration.py`, `backend/app/services/srt_translator.py`, `backend/app/api/v1/endpoints/narration.py`):**
  - Moved `attach_provider_config()` into `services/narration.py` and added `auto_assign_unresolved_speakers()` so when `task.pipeline_steps` includes `"tts"`, `narration.process_next()` automatically resolves `speaker=0` cues, attaches active TTS provider config, and queues synthesis straight to `state="ready"` (falling back safely to `review` with a clear message if provider config is missing).
  - Step 2 completion resets existing non-active `Narration` rows to `preparing` and emits `narration_update` SSE.
- **Auto-Trigger on Tick & Cooperative Pause on Untick (`backend/app/services/transvoice_service.py`, `endpoints/transvoice.py`, `srt_translator.py`, `narration.py`):**
  - Unticking `Dịch` or `TTS` mid-run pauses active Step 2 (`TranslationPausedError`, preserving `.translation-cache/`) and Step 3 (`NarrationPausedError` via version bump, preserving `.cache/` PCM clips).
  - Ticking `Dịch` or `TTS` on an already-completed task automatically triggers the next missing stage.
- **Verification:** `python -m pytest backend/tests/test_speaker_narration.py -v` (26/26 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Multi-Market Checkboxes & Concurrent Multi-Market Execution

- **Database & Schemas (`backend/alembic/versions/0013_multi_market_tasks.py`, `models/transvoice.py`, `schemas/transvoice.py`):**
  - Added `target_market_ids` (`JSONB`, backfilled from `target_market_id`) and `market_translations` (`JSONB`, per-market status/progress/path/error) to `public.dub_tasks` while keeping scalar `target_market_id` and `translate_*` fields synchronized.
  - Updated `batch_state.emit_task_update()` to emit `targetMarketIds` and `marketTranslations` via SSE.
- **Parallel Multi-Market Backend (`srt_translator.py`, `srt_stage.py`, `transvoice_service.py`, `endpoints/transvoice.py`, `runner.py`):**
  - Keyed active/paused translation tracking by `(task_id, market_id)` and added `run_task_translations_for_markets()` running all ticked markets concurrently via `asyncio.gather()` with row-locked `market_translations` updates.
  - Unticking an individual market mid-run pauses only that market's Step 2 translation and Step 3 narration (preserving caches); ticking a new market on a completed Step 1 task auto-starts Step 2/3 for that market immediately.
  - Upgraded `runner.py` to run up to `MAX_CONCURRENT_MEDIA_JOBS` concurrent `narration.process_next()` workers so multiple markets can synthesize TTS MP3s simultaneously.
- **Frontend Multi-Market Checkbox UI (`MarketCheckboxGroup.tsx`, `BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `TransVoiceWorkspace.tsx`, `BatchIntakePanel.tsx`, `TransVoiceUploadContext.tsx`):**
  - Added reusable `MarketCheckboxGroup` replacing single `<select>` market dropdowns across Step 1, Step 2, and Step 3 tables.
- **Verification:** `alembic upgrade head` (applied `0013_multi_market_tasks`), `pytest` (27/27 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Searchable Multi-Select Market Dropdown & Per-Market Parallel Progress Bars

- `src/client/components/workspace/transvoice/MarketCheckboxGroup.tsx`:
  - Upgraded from inline chip wrapping to a compact searchable multi-select dropdown rendered via `createPortal(..., document.body)` with fixed viewport positioning and auto flip-up so it is never clipped by table `overflow-x-auto` / `overflow-hidden` and scales cleanly to many markets.
  - Added search by market code/name/language, filtered "Chọn tất cả" / "Bỏ chọn" controls, and selected-count badge.
- `BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`:
  - Added per-market parallel progress bars when multiple markets are selected (`marketTranslations` for Step 2, `narrationStates["taskId:marketId"]` for Step 3 with direct click-to-open `NarrationPanel` per market).
- Verification: `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Claude Cost Accuracy, Edge TTS Rate-Limit Cooldown & Unified `/srt` Status UI

- **Claude Pricing & Prompt Caching Accounting (`backend/app/core/config.py`, `translation_prompt.py`, `srt_translator.py`):**
  - Updated default Claude Haiku rates to `$1.00 / 1M` input and `$5.00 / 1M` output (was `$0.10 / $0.50`).
  - Parsed `cache_creation_input_tokens` (`1.25x` input rate) and `cache_read_input_tokens` (`0.10x` input rate) from Anthropic `usage` responses and included them in `estimate_claude_cost_usd()` and `TranslationExecutionResult.input_tokens`.
- **Edge TTS Rate-Limit Protection (`backend/app/services/narration.py`, `config.py`):**
  - Shared a global per-loop Edge TTS concurrency semaphore (`DEFAULT_EDGE_TTS_CONCURRENCY = 3`) across all parallel market jobs to prevent Microsoft WebSocket `close code 1006` bursts.
  - Increased retries to 6 attempts with jittered exponential backoff (`1.5s -> 3s -> 6s -> 12s -> 20s`) and a shared `4s` cooldown whenever `1006`/`429`/connection-closed errors occur.
- **Unified `/srt` Status Column (`BatchQueueTable.tsx`, `TransVoiceWorkspace.tsx`):**
  - Wired `narrationStates` and SSE `narration_update` into Step 1 `/srt` and displayed unified per-market progress rows (Dịch + TTS) for all ticked markets without dropping legacy markets lacking `market_translations` entries.
- **Verification:** `pytest` (28/28 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Settings Expandable List UI & Compact Step 3 `/tts` Config Bar

- **Global Market Config (`backend/app/schemas/market.py`, `backend/app/services/market_service.py`, `src/client/types/market.ts`):**
  - Exposed `ttsConcurrency` on `GET /api/v1/markets/config` (`MarketGlobalConfigResponse`), resolved dynamically by active provider (`EDGE_TTS_CONCURRENCY`, `GEMINI_TTS_CONCURRENCY`, or `OMNIVOICE_BATCH_SIZE`).
- **Settings Page (`src/client/components/workspace/SettingsWorkspace.tsx`):**
  - Converted the 5 stacked settings cards (`Thông tin tài khoản`, `Kết nối nguồn video`, `Nhận dạng giọng nói`, `Kiểm tra máy của tôi`, `Tùy chọn vận hành`) into a compact click-to-expand accordion list (all collapsed by default).
  - Lazy-mounted `AsrSettingsField` and `MachineSettings` only when their row is expanded.
- **Step 3 `/tts` Top Bar (`src/client/components/workspace/TransVoiceWorkspace.tsx`):**
  - Replaced the large market selector & inline voice editor card with a compact summary bar matching Step 2 `/translate`, showing only the active **Nhà cung cấp giọng đọc** (provider), **Số luồng đồng thời** (`ttsConcurrency`), and a **Quản lý thị trường** link.
- **Verification:** `npm test` (56/56 passed), `npm run build` (0 errors), `pytest backend/tests/test_speaker_narration.py` (28/28 passed) + `test_markets_global_config_and_daily_usage` passed.

## Update: 3-Mode Hardware Limit Settings (`max` / `balanced` / `light`)

- **Database Migration (`0014_hardware_mode`):**
  - Added `hardware_mode` (`TEXT NOT NULL DEFAULT 'balanced'`, `CHECK (hardware_mode IN ('max', 'balanced', 'light'))`) to `public.profiles` (`backend/alembic/versions/0014_hardware_mode.py`, `backend/app/models/profile.py`).
- **Hardware Resource Policy & API (`backend/app/services/hardware_policy.py`, `backend/app/api/v1/endpoints/auth.py`):**
  - Added `GET /api/v1/auth/me/hardware` and `PUT /api/v1/auth/me/hardware` returning active mode, host CPU cores / RAM, and resolved `effectiveLimits` (`maxConcurrentMediaJobs`, `ffmpegThreads`, `whisperCpuThreads`, `asrChunkConcurrency`, `diarizationThreads`, `processPriority`).
  - Modes: `max` (full cores, `NORMAL` priority, up to 4 jobs), `balanced` (~50% cores, `BELOW_NORMAL`/`nice 10`, 2 jobs), `light` (1 job sequential, 1–3 threads, `IDLE`/`nice 19`).
- **Live Worker & Subprocess Enforcement (`runner.py`, `srt_stage.py`, `asr_provider.py`, `media_processor.py`, `speaker_review.py`, `campplus.py`, `diarize.py`, `narration.py`, `tts_engines.py`):**
  - `runner.py` syncs `hardware_mode` every 5s, dynamically adjusting `max_jobs` and OS process priority (`psutil.Process().nice()`).
  - All FFmpeg and diarization subprocesses apply mode-specific `-threads`, `NOZVI_DIARIZATION_THREADS`, and Windows `creationflags` priority classes.
- **Settings UI (`HardwareSettingsField.tsx`, `SettingsWorkspace.tsx`):**
  - Added `Giới hạn phần cứng` expandable row in Settings with live mode badge, 3 selectable mode cards (`Tối đa`, `Cân bằng`, `Nhẹ`), and computed per-host resource limits.
- **Verification:** Alembic `0014_hardware_mode` applied, `pytest backend/tests/test_hardware_policy.py backend/tests/test_speaker_narration.py` (31/31 passed), `npm test` (56/56 passed), `npm run build` (0 errors).

## Update: Edge TTS Throughput Optimization (PyAV In-Memory Decode, Shared TCPConnector, Non-Blocking Retry)

- **In-Memory MP3 Decode (`backend/app/services/tts_engines.py`):**
  - Added `decode_mp3_bytes_to_pcm24k()` using `PyAV` (`av.open(io.BytesIO(...))` + `AudioResampler(format="s16", layout="mono", rate=24000)`) with FFmpeg `-threads 1` stdin-pipe fallback, eliminating ~1,600+ per-cue disk writes and Windows `ffmpeg.exe` process spawns.
  - Pinned `apply_pcm_atempo()` to `-threads 1` for short per-cue PCM clips to avoid per-cue FFmpeg thread-pool startup overhead.
- **Edge TTS Stream, Connection Reuse & Retry Discipline (`backend/app/services/narration.py`, `.env`):**
  - Switched Edge TTS from `.save(clip_file)` to `.stream()` with a shared per-job `aiohttp.TCPConnector` (`keepalive_timeout=30`, `ttl_dns_cache=300`) and `max_retries=0` (preventing 3x6=18x double-retry amplification).
  - Scoped `_get_edge_tts_global_semaphore()` strictly to the WebSocket stream call so retry backoff sleeps and PyAV decoding never block other slots.
  - Replaced the 4s global cooldown on every single error with a short adaptive cooldown (`0.5s..2.0s`) triggered only on consecutive rate/connection errors (`>= 2`).
  - Lowered `.env` `EDGE_TTS_CONCURRENCY` from `6` to `4` to avoid Microsoft `close code 1006` rate-limit storms.
- **Verification:** `pytest backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py` (**32/32 passed**, including real PyAV in-memory MP3 decode and shared connector test).

## Update: 3-Layer Automatic Long Subtitle Handling (Step 2 Reflection Loop + Step 3 Auto-Condense & Graceful Fit)

- **Step 2 Translation Reflection Loop (`backend/app/services/srt_translator.py`):**
  - After each translated batch, detects over-budget cues (`len(text) > max(round(max_chars * 1.35), max_chars + 8)`) and runs a targeted Claude condensation pass only on those cues, accounting for all tokens/costs.
  - Added `condense_single_cue_text()` helper for Step 3 runtime condensation.
- **Step 3 Runtime Auto-Condense & Zero-Crash Graceful Fit (`backend/app/services/tts_engines.py`, `backend/app/services/narration.py`):**
  - Added `_apply_pcm_fade_out()` (35ms linear tail fade) and `allow_graceful_truncate` mode to `fit_pcm_to_window()`, unified across Edge TTS, Gemini TTS, and OmniVoice.
  - On `DurationExceededError`, Step 3 automatically condenses overly long cues via `condense_single_cue_text()` and re-synthesizes; if audio still exceeds the window (including ultra-short/quiet cues like `0.32s "Oo."` below `-45 dBFS`), `allow_graceful_truncate` applies safe chained `atempo` + 35ms fade-out unconditionally instead of aborting the whole video with `LineTooLong`.
  - `narration.edit()` now clears stale `"Lời đọc vượt thời lượng của câu"` warnings so saving/regenerating from the review panel never hits a 422 block.
  - Added `logger.warning` logging for auto-condensed/gracefully-fitted cues and `LineTooLong`/`ReviewError` failures in `process_next()`.
- **Verification:** `pytest backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py` (**34/34 passed**).

## Update: Auto-Handle Missing Translations & Edge TTS `NoAudioReceived`

- **Step 2 Missing-Cue Fill (`backend/app/services/srt_translator.py`):**
  - Added a missing-cue fill pass in `_translate_batch()` whenever Claude omits an index from a translated batch, preventing raw source-script cues (e.g. CJK) from leaking into target-language SRTs.
  - Added `force_translate=True` option on `condense_single_cue_text()`.
- **Step 3 `NoAudioReceived` Auto-Recovery (`backend/app/services/narration.py`):**
  - On Edge TTS `NoAudioReceived` (unpronounceable characters for target voice), automatically translates the cue via `condense_single_cue_text(..., force_translate=True)` and retries once; if still unpronounceable, logs a warning and skips with silence (`b""`) instead of aborting the narration job.
- **Verification:** `pytest backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py` (**35/35 passed**).


### Step 4: Video Render, ONNX Vocal Separation & Market Dubbing Mux
- **Database Migration (`0015_render_jobs.py` -> applied):**
  - Created `public.render_jobs` (`task_id`, `market_id` composite PK with FK CASCADE to `dub_tasks` / `markets`, `state` in `queued | separating | mixing | ready | failed`, `progress_pct`, `stage`, `output_path`, `file_size`, `message`, `created_at`, `updated_at`, index `ix_render_jobs_state_updated`).
  - Model: `backend/app/models/render_job.py` (`RenderJob`), exported in `backend/app/models/__init__.py`.
- **Pure ONNX / Native OpenVINO Vocal Separation (`backend/app/services/vocal_separator.py`):**
  - Uses `UVR-MDX-NET-Inst_HQ_3.onnx` (~66.8 MB, auto-downloaded once to `data/.models/mdx/`) running via **native OpenVINO (`GPU` FP16 on Intel Iris Xe -> `CPU`)** with automatic fallback to `onnxruntime` (`CUDAExecutionProvider` -> `CPUExecutionProvider`), zero PyTorch dependency, low RAM (< 150 MB).
  - Measured benchmark on host i9-13900H + Intel Iris Xe: **`0.53s/chunk`** (down from `3.40s/chunk` on 4-thread CPU -> **6.4x faster per chunk**).
  - SRT-guided & silence RMS bypass (`parse_srt_speech_intervals` with `±0.40s` pad + `20ms` linear crossfade) skips non-dialogue/silent chunks (~30% of `TT062415.mp4`), and `CHUNK_MARGIN` reduced from `0.5s` to `0.25s` (cutting overlap overhead from `20.3%` to `9.2%`).
  - Separates original vocals **once per video** and caches instrumental track at `data/<video_stem>/<video_stem>.instrumental.m4a` (deduplicated across markets with per-task `asyncio.Lock` and global `_separation_semaphore(1)`).
  - Syncs CPU fallback thread cap (`whisper_cpu_threads`) and FFmpeg subprocess priority with `hardware_policy.py`.
- **Fast Market Remux (`backend/app/services/video_renderer.py`):**
  - Mixes cached instrumental (`0.75`) + Step 3 dubbed market MP3 (`1.0`) via FFmpeg `amix` + fast peak limiter `alimiter=limit=0.95:attack=5:release=50` (replacing slow single-threaded `loudnorm`), encodes AAC `192k` (`-movflags +faststart`), and copies video stream without re-encoding (`-c:v copy`).
  - Atomically writes output video to `data/<video_stem>/<video_stem>.<MARKET_CODE>.mp4`.
  - Guards `_update_job_progress()` and cancels pending progress tasks before writing `ready` so late async `mixing` callbacks can never overwrite a completed job back to `99%`.
- **Pipeline Auto-Chaining, API, SSE & Worker:**
  - Extended `PipelineStepKey` to `["srt", "translate", "tts", "render"]` with prerequisite cascade in `backend/app/schemas/transvoice.py` and `src/client/types/transvoice.ts`.
  - Fixed `transvoice_service.update_task()` to never reset already-`"ready"` narrations back to `"preparing"` when toggling `pipeline_steps`, and to auto-enqueue `RenderJob` for `"ready"` markets when `"render"` is enabled.
  - Step 3 `narration.process_next()` automatically enqueues `RenderJob` on completion when `"render"` is in `task.pipeline_steps`.
  - Added `backend/app/api/v1/endpoints/render.py` (`/api/v1/render/jobs`, `POST /tasks/{task_id}/markets/{market_id}`, `POST /tasks/{task_id}/batch`, `GET /tasks/{task_id}/markets/{market_id}/download`, `DELETE /tasks/{task_id}/markets/{market_id}`).
  - Added `emit_render_update` SSE event (`render_update`) in `backend/app/services/batch_state.py`, wired into `TransVoiceUploadContext.tsx` (`subscribeRenderUpdates`) and `transVoiceApi.ts`.
  - Wired `render_jobs` fair polling (guaranteed 1 render slot before filling remaining slots with narrations) and startup `reclaim_interrupted_jobs()` into `backend/app/worker/runner.py`.
- **Frontend Step 4 `/render` UI:**
  - Added `src/client/types/render.ts`, `src/client/services/renderApi.ts`, `src/client/components/workspace/transvoice/RenderQueueTable.tsx`, `src/client/components/workspace/transvoice/RenderPreviewModal.tsx`, and integrated into `TransVoiceWorkspace.tsx` (matching Step 2/Step 3 4-column card layout, filter toolbar, theme tokens `accent`/`canvas`/`elevated`/`selected`, and accurate TTS-in-progress badge).
- **Verification:** `pytest backend/tests/test_video_render.py backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py` (**42/42 passed**); `npm test` (**56/56 passed**, including `uiCopyGuardrail.test.js`); `npm run build` (**0 errors**).

## Update: Parallel Market Rendering (`MAX_CONCURRENT_RENDER_JOBS`) & Independent Multi-Worker Processes (`WORKER_PROCESSES`)

- **Database Migration (`0016_worker_leases.py` -> applied):**
  - Added `locked_by` (`UUID NULL`) and `locked_at` (`TIMESTAMPTZ NULL`) plus partial active-lease indexes (`ix_narrations_active_lease`, `ix_render_jobs_active_lease`) to `public.narrations` and `public.render_jobs`.
  - Updated `backend/app/models/narration.py` and `backend/app/models/render_job.py`.
- **Env Config, Worker DB Pool & 3-Mode Hardware Scaling (`config.py`, `database.py`, `hardware_policy.py`, `auth.py`, `.env`, `.env.example`, `docker-compose.yml`):**
  - Added `MAX_CONCURRENT_RENDER_JOBS` (default `2`, range `1..8`, local `.env` set to `4`), `WORKER_PROCESSES` (default `1`, range `1..8`, local `.env` set to `4`), `WORKER_DB_POOL_SIZE` (default `1`), and `WORKER_DB_MAX_OVERFLOW` (default `1`).
  - `database.py` detects `NOZVI_PROCESS_ROLE=worker` and uses `WORKER_DB_POOL_SIZE`/`WORKER_DB_MAX_OVERFLOW` (`1`/`0` in local `.env` with `WORKER_PROCESSES=4`), and `runner.py` skips the extra persistent `_cancel_listener_loop` `LISTEN` connection when `WORKER_PROCESSES > 1` (relying on `renew_task_lease` cancellation checks) so `1 web-api + 4 workers` peaks at `8/15` connections under Supabase Session Pooler's 15-client cap.
  - `backend/app/worker/__main__.py` staggers child worker startup by `0.5s` to avoid simultaneous cold connection bursts.
  - Updated `hardware_policy.resolve_hardware_limits()` to return `max_concurrent_render_jobs` and `worker_processes`, dividing per-worker CPU/FFmpeg/Whisper/diarization thread budgets across `WORKER_PROCESSES` across all 3 modes (`light`, `balanced`, `max`), and exposed them in `GET/PUT /api/v1/auth/me/hardware`.
  - Removed static `container_name: nozvi-media-worker` in `docker-compose.yml` to support `docker compose up --scale media-worker=4`.
- **Multi-Worker Safe Leases, Heartbeats & Cross-Process GPU/File Locks (`file_lock.py`, `vocal_separator.py`, `video_renderer.py`, `narration.py`, `runner.py`, `__main__.py`):**
  - Added dependency-free cross-platform advisory file lock `backend/app/core/file_lock.py` (`msvcrt` on Windows / `fcntl` on POSIX + per-path `threading.Lock`).
  - Serialized GPU vocal separation (`data/.models/mdx/.gpu_separation.lock`) and `.onnx` model download (`.model_download.lock`) across processes with double-checked `instrumental.m4a` cache and PID+UUID temp filenames before atomic `os.replace()`.
  - Replaced destructive startup `reclaim_interrupted_jobs()` with lease-timeout `reclaim_expired_leases()` (startup + 60s janitor sweep), 30s background heartbeat loops, `worker_id`-fenced progress updates, and graceful-shutdown `requeue_owned_jobs(worker_id)`.
  - Upgraded `runner.py` to schedule up to `max_render_jobs` concurrent renders per worker, and upgraded `backend/app/worker/__main__.py` with a multi-process supervisor (`WORKER_PROCESSES` / `--workers N` / `--single`).
- **Verification:** `alembic upgrade head` (`0016_worker_leases` applied), `pytest backend/tests/test_hardware_policy.py backend/tests/test_video_render.py backend/tests/test_speaker_narration.py` (**46/46 passed**), `npm test` (**56/56 passed**).

## Update: TransVoice UI Consistency, Full-Width Layout, Dedicated File Column & Compact Intake

- **Shared UI Tokens (`src/client/components/workspace/transvoice/uiTokens.ts`):**
  - Centralized fixed-height Tailwind tokens across Steps 1–4: action buttons (`h-8 px-3 rounded-lg text-xs font-semibold`), status/count badges (`h-6 px-2.5 rounded-full text-[11px] font-semibold leading-none`), filter pills (`h-8 px-3 rounded-lg text-xs`), toolbar selects/search (`h-8`), and card/table chrome.
  - Updated `StageStatusBadge.tsx` to use `BADGE_BASE`.
- **Full-Width Layout & Removal of Unnecessary Subtitles (`TransVoiceWorkspace.tsx`, `MarketsWorkspace.tsx`, `SystemLogsWorkspace.tsx`, `SettingsWorkspace.tsx`):**
  - Removed `max-w-7xl mx-auto` / `max-w-5xl mx-auto` excess horizontal margins; switched to `w-full px-4 sm:px-5 py-4 space-y-4`.
  - Merged the 4-step pipeline stepper onto the header row, removed redundant explanatory subtitles across headers, intake cards, and queue tables, and removed the static Step 4 informational bar (moving `"Làm mới trạng thái"` into Step 4's table header).
  - Fixed `loadMarkets()` in `TransVoiceWorkspace.tsx` to depend on `isProfileVerified` so Step 1 immediately resolves real market codes (`KR`/`VI`/`PH`) instead of UUID prefixes (`55B2`/`A246`/`49FC`).
- **Compact Intake Panel (`DriveConnectionBar.tsx`, `IntakeSourceCards.tsx`):**
  - Compacted `DriveConnectionBar` to a slim single-row bar (`px-4 py-2.5`) without helper prose.
  - Converted `IntakeSourceCards` from tall centered dropzones (`p-6 sm:p-8`) to compact horizontal 12-column cards (`p-3.5 sm:p-4`), cutting vertical height by >50%.
- **Unified 5-Column Queue Tables (`BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `RenderQueueTable.tsx`):**
  - Standardized all 4 tables to identical 5 columns (`Video` | `Nguồn & File` | `Bước xử lý` | `Trạng thái` | `Thao tác`), dedicated Source/Size/Path column (`Tải từ máy · 2.2 GB` + `data/<folder>`), full 4 step checkboxes (`SRT`, `Dịch`, `TTS`, `Render`) + `MarketCheckboxGroup`, identical filter toolbars (Source + Market + Search including Step 1 `BatchQueueTable`), fixed-width equal action buttons in Step 4 (`w-[88px]` for `Xem`/`Tải`/`Render lại`, `w-[124px]` for `Render`/`Render tất cả`), constrained Step 4 status column (`w-[290px]`, inline file size, `min-h-8` + `align-top` + `gap-1.5` locked to Column 5 button rows), uniform `h-8` action buttons / `h-6` badges, and always-visible `PaginationBar`.
- **Global Helper-Copy Cleanup Across Entire Frontend:**
  - Removed all redundant explanatory subtitles, helper captions, and verbose empty-state instructions across `Sidebar.tsx`, `LoginView.tsx`, `MarketsWorkspace.tsx`, `VoiceSampleEditor.tsx`, `SettingsWorkspace.tsx`, `HardwareSettingsField.tsx`, `MachineSettings.tsx`, `SystemLogsWorkspace.tsx`, `NarrationPanel.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `RenderQueueTable.tsx`, `SrtCompareModal.tsx`, `StagedVideoList.tsx`, `VideoRankingList.tsx`, and `ScriptReaderPanel.tsx` while preserving all runtime errors, confirmations, and live data labels.
- **Verification:** `npm run build` (**0 TypeScript/Vite errors**, 136 modules, 690ms), `npm test` (**56/56 passed**, including `uiCopyGuardrail.test.js`, `phase3SecurityAudit.test.js`, `authWorkflow.test.js`).

## Update: Exact API Cost Reconciliation (`$0.10/$0.50` Claude + Cache Token Columns) & Paid TTS Cost Table

- **Database Migration (`0017_api_usage_cache_tokens.py` -> applied):**
  - Added `cache_write_tokens` and `cache_read_tokens` (`INTEGER NOT NULL DEFAULT 0`) to `public.api_usage_logs` (`backend/app/models/market.py`).
- **Pricing & Accurate Token/Cost Logging (`config.py`, `.env`, `srt_translator.py`, `tts_engines.py`, `narration.py`):**
  - Aligned `DEFAULT_CLAUDE_INPUT_COST_PER_MTOK = 0.10` and `DEFAULT_CLAUDE_OUTPUT_COST_PER_MTOK = 0.50` (and `.env`) to match the user's `claude-haiku-5-5` billing rate, and recalculated existing `api_usage_logs` (`service_type='translation'`) so 2026-12-01 (`$0.0682`) and 2026-12-03 (`$0.1040`) match token counts to 6 decimals.
  - Separated `input_tokens`, `cache_write_tokens`, and `cache_read_tokens` in `TranslationExecutionResult` and `record_api_usage()` instead of collapsing them; fixed `condense_single_cue_text()` to use `settings.CLAUDE_TRANSLATION_MODEL`.
  - Added official Gemini 2.5 TTS pricing (`gemini-2.5-flash-preview-tts`: `$0.50/1M` text input, `$10.00/1M` audio output; `gemini-2.5-pro-preview-tts`: `$1.00/1M` text input, `$20.00/1M` audio output; configurable via `GEMINI_TTS_*_COST_PER_MTOK` env vars).
  - Updated `tts_engines.synthesize_gemini_tts_pcm()` to parse `usageMetadata` (`promptTokenCount`, `candidatesTokenCount`) and `narration.py` to accumulate & log real `input_tokens`, `output_tokens`, `characters_count`, and `cost_usd` only for uncached Gemini TTS API calls.
- **API & Frontend Cost Tables (`schemas/market.py`, `market_service.py`, `types/market.ts`, `MarketsWorkspace.tsx`):**
  - Extended `DailyApiUsageResponse` with `cacheWriteTokens`/`cacheReadTokens`, `translationDays`, `ttsDays`, `ttsProvider`, `ttsModel`, `ttsIsPaid`, `ttsInputCostPerMtok`, `ttsOutputCostPerMtok`, `ttsTodayCostUsd`, `ttsPeriodTotalCostUsd`.
  - Updated `MarketsWorkspace.tsx` with a dedicated `Model` column + `In / Cache / Out` token breakdown in Table 1 (`Chi phí Dịch thuật`), and a dedicated Table 2 (`Chi phí Giọng đọc TTS` with `Model`, `Nhà cung cấp`, `Lượt gọi`, `Token / Ký tự`, `Chi phí`) automatically shown when using a paid TTS provider (`Gemini TTS`) or when TTS usage exists; `handleSaveGlobalConfig()` now triggers `loadDailyUsage(usageDays)` immediately, and `effectiveTtsProvider` + client-side fallback rows/rates ensure Table 2 and KPI pricing update instantaneously when switching to Gemini TTS.
- **Verification:** `alembic upgrade head` (`0017_api_usage_cache_tokens`), `pytest backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py backend/tests/test_video_render.py` (**46/46 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).

## Update: Multi-User Real-Time System Monitoring (4-Step) & System Logs SSE Sync

- **Multi-User SSE Fan-Out & Log Events (`sse_hub.py`, `transvoice_logs.py`, `narration.py`, `video_renderer.py`, `endpoints/transvoice.py`):**
  - Extended `NotificationHub.subscribe(..., is_admin=True)` to fan out `log_update`, `task_update`, `batch_update`, `narration_update`, and `render_update` events to connected `admin` sessions across all users (deduplicated per queue).
  - Emitted lightweight `log_update` SSE notifications from `transvoice_logs.record_event_log()`.
  - Added full Step 3 (`tts_started`, `tts_completed`, `tts_failed`) and Step 4 (`render_started`, `render_completed`, `render_failed`) event logging in `narration.py` and `video_renderer.py`.
- **4-Step Monitoring & Filtered Logs Endpoints (`endpoints/transvoice.py`):**
  - Upgraded `GET /api/v1/transvoice/monitoring` to aggregate active jobs across **all 4 pipeline steps** (`SRT`, `Translate`, `TTS`, `Render`), returning `step`, `marketCode`, admin `actorName`/`actorEmail`, privacy-safe `systemActiveCount` (total active across all users), and `workerProcesses`.
  - Upgraded `GET /api/v1/transvoice/logs` with `step` filter (`srt | translate | tts | render`) and HTTP 503 error reporting on DB errors instead of silent empty 200.
- **Frontend Real-Time Monitoring & Logs (`GlobalMonitoringBar.tsx`, `SystemLogsWorkspace.tsx`, `TransVoiceUploadContext.tsx`, `transVoiceApi.ts`, `types/transvoice.ts`):**
  - Wired `subscribeLogUpdates` and `subscribeMonitoringSignals` in `TransVoiceUploadContext.tsx`.
  - Upgraded `GlobalMonitoringBar.tsx` with 4-step summary grid (`SRT / Dịch / TTS / Render`), worker count badge, privacy-safe multi-user load notice (`systemActiveCount`), step/market/actor badges per job, offline indicator, SSE-triggered debounced refresh, and fixed redundant re-fetch on expand/collapse; added `pb-16` bottom clearance in `DashboardLayout.tsx` so the floating pill never overlaps bottom-right pagination controls.
  - Upgraded `SystemLogsWorkspace.tsx` with SSE real-time sync, live-pause toggle, `document.hidden` guard, pipeline step filter, and natural Vietnamese event-type labels.
- **Verification:** `pytest` (**46/46 passed**), `npm run build` (**0 errors**, 582ms), `npm test` (**56/56 passed**).

## Update: PaaS Deployment Readiness (Railway / Render Single-Container Mode & Shared Docker Data Volume)

- **Multi-Mode Container Entrypoint (`deploy/paas/start.sh`, `Dockerfile`):**
  - Added `deploy/paas/start.sh` using `gosu` to `chown` root-mounted PaaS persistent volumes (`MEDIA_WORKSPACE_DIR`, `MEDIA_DATA_DIR`, `FASTER_WHISPER_DOWNLOAD_ROOT`) to non-root `appuser` (uid `1000`) before dropping privileges.
  - Added `RUN_MIGRATIONS_ON_START=true` (runs `alembic -c backend/alembic.ini upgrade head`), dynamic `PORT` binding (`${PORT:-8000}`), and `RUN_COMBINED_WORKER=true` single-container supervisor (runs `web-api` + `media-worker` together with coordinated `SIGTERM` shutdown for PaaS platforms where a persistent volume attaches to a single service).
  - Updated `Dockerfile` to install `gosu`, create `/app/data` and `/app/storage`, normalize LF endings on `deploy/paas/start.sh`, and use `ENTRYPOINT ["/app/deploy/paas/start.sh"]`.
- **Platform Blueprints & Compose Sync (`railway.toml`, `render.yaml`, `docker-compose.yml`, `.env.example`):**
  - Added `railway.toml` (Dockerfile builder + `/api/v1/health` healthcheck) and `render.yaml` Blueprint (Docker web service + `/app/storage` persistent disk + CPU-optimized `ASR_PROVIDER=groq` / single-worker defaults).
  - Added shared `nozvi_data:/app/data` volume and `MEDIA_DATA_DIR` / `FASTER_WHISPER_DOWNLOAD_ROOT` to both `web-api` and `media-worker` in `docker-compose.yml`.
  - Documented `ANTHROPIC_API_KEY`, `CLAUDE_*`, `ASR_PROVIDER`, `FASTER_WHISPER_*`, `MEDIA_DATA_DIR`, `DB_POOL_SIZE`, `RUN_COMBINED_WORKER`, and `RUN_MIGRATIONS_ON_START` in `.env.example`.
- **Verification:** `npm run build` (**0 errors**), `npm test` (**56/56 passed**).

## Update: Merge Render Checkbox into TTS Auto-Chaining

- **Backend (`backend/app/schemas/transvoice.py`, `backend/app/services/video_renderer.py`):**
  - `_normalize_pipeline_steps()` now maps `"tts"` or `"render"` to `["srt", "translate", "tts", "render"]` so ticking TTS automatically enables Step 4 Render with zero DB migration.
  - `enqueue_render_if_enabled()` checks `"render" in steps or "tts" in steps` so legacy DB tasks with `["srt", "translate", "tts"]` also auto-chain into Step 4 Render when TTS completes.
- **Frontend (`BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `RenderQueueTable.tsx`):**
  - Removed the separate `Render` checkbox across all 4 queue tables, keeping 3 checkboxes (`SRT`, `Dịch`, `TTS`); toggling `TTS` on sends `["srt", "translate", "tts", "render"]`, toggling `TTS` off sends `["srt", "translate"]`.
  - Consolidated Step 1 staged bulk preset toolbar to 3 buttons (`Chỉ SRT`, `SRT + Dịch`, `SRT + Dịch + TTS`).
  - Preserved Step 4 `/render` navigation tab and all manual render buttons (`Render`, `Render lại`, `Render tất cả`).
- **Verification:** `pytest` (**46/46 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).

## Update: Step 4 Translated Subtitle Burn-In Over Blurred Original Subtitle Region (`0018_render_subtitle_config`)

- **Database Migration (`0018_render_subtitle_config.py` -> applied):**
  - Added `subtitle_config` (`JSONB NULL`) to `public.render_jobs` (`backend/app/models/render_job.py`).
- **Backend Subtitle Overlay & FFmpeg Filtergraph (`video_renderer.py`, `schemas/render.py`, `endpoints/render.py`, `Dockerfile`):**
  - Added `normalize_subtitle_config`, `collect_subtitle_cues` (prefers Step 3 `Narration.draft["lines"]` synced with dubbed audio, falls back to Step 2 translated `.srt`), `write_ass_subtitle_file` (resolution-aware `PlayResX`/`PlayResY`, UTF-8 BOM, `Noto Sans`), `probe_video_dimensions`, and `escape_ffmpeg_filter_path` (Windows `C\:/...` safe).
  - Upgraded `build_remux_command()` to support `maskMode="blur"` (`split` -> `crop` -> `boxblur` with `yuv420p`-safe clamped luma/chroma radii -> `overlay` -> `ass`), `maskMode="box"` (`drawbox=black@0.82` -> `ass`), and `maskMode="none"` (`ass`), encoding with `libx264 -preset veryfast -crf 20 -pix_fmt yuv420p`; preserves `-c:v copy` when `enabled=false`.
  - Extended `POST /api/v1/render/tasks/{task_id}/markets/{market_id}` and `/batch` to accept optional `StartRenderRequest.subtitleConfig`.
  - Added `fontconfig`, `fonts-noto-core`, `fonts-noto-cjk`, and `fc-cache -fv` to `Dockerfile` for Vietnamese/CJK/Korean glyph rendering in Linux/Docker.
- **Frontend Step 4 Controls (`types/render.ts`, `renderApi.ts`, `RenderQueueTable.tsx`, `TransVoiceWorkspace.tsx`):**
  - Added a compact 1-row subtitle overlay config bar in `RenderQueueTable.tsx` (`Chèn phụ đề dịch`, `Làm mờ vùng sub gốc` / `Dải nền đen che sub gốc` / `Chỉ chèn chữ dịch`, `Cách đáy (%)`, `Cao vùng che (%)`, `Cỡ chữ`), persisted in `localStorage` and sent with `Render` / `Render lại` / `Render tất cả`.
- **Verification:** `alembic upgrade head` (`0018_render_subtitle_config`), `pytest` (**47/47 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).

## Update: Remove 40 GiB Default Free-Disk Floor (`MIN_FREE_DISK_GB=0`)

- **Backend Config (`backend/app/core/config.py`, `.env.example`, `render.yaml`):**
  - Changed `MIN_FREE_DISK_GB` default from `40` to `0` and relaxed `validate_phase3_runtime_settings()` from `< 1` to `< 0` so uploads/downloads are no longer blocked by an artificial 40 GiB reserve while `DiskReservationLedger` still prevents exceeding actual free disk space.
- **Railway Readiness Fixes (`Dockerfile`, `deploy/paas/start.sh`, `railway.toml`):**
  - Removed `VOLUME` directive from `Dockerfile` (unsupported by Railway), added `libgomp1` and `ARG VITE_SUPABASE_PUBLISHABLE_KEY=""`.
  - Updated `deploy/paas/start.sh` to only `chown -R 1000:1000` when directory owner != `1000` (avoiding slow recursive chown on large volumes) and handle `HF_HOME`.
  - Increased `healthcheckTimeout` in `railway.toml` from `60` to `180` seconds.
- **Worker Loop Slot-Starvation Fix (`backend/app/worker/runner.py`):**
  - Fixed deterministic ping-pong livelock in `run_worker_loop()` where empty `render_jobs` and `narration_jobs` probes filled `max_jobs` on alternating iterations without waking `wake_poll_event`, starving Step 1 `claim_next_task` (Drive/Upload SRT tasks) under remote DB latency.
  - Step 1 now claims at least 1 task first when `in_flight_runners` is empty, and all `render_jobs` / `narration_jobs` attach `add_done_callback(lambda _t: wake_poll_event.set())`.
- **Parallel Drive Download `AsyncSession` Race-Condition Fix (`backend/app/services/drive_client.py`, `backend/app/worker/stages/srt_stage.py`, `backend/tests/test_drive_download_progress.py`):**
  - Added non-blocking `emit_in_flight` coalescing in `_download_drive_file_parallel_ranges._report_bytes()` so concurrent HTTP Range streams never overlap `on_progress` invocations or stall behind remote DB latency.
  - Added `download_db_lock = asyncio.Lock()` and monotonic `pct > (task.progress_pct or 0)` checks around `_fenced_update_task()` inside `_acquire_media_source._on_download_progress()`, preventing `asyncpg.InterfaceError: cannot perform operation: another operation is in progress` on shared `AsyncSession` (`WORKER_DB_POOL_SIZE=1`).
  - Verification: `pytest backend/tests/test_drive_download_progress.py backend/tests/test_video_render.py backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py -q` (**49/49 passed**).
- **Step 1 -> Step 2 Auto-Chain `NameError` Fix (`backend/app/worker/stages/srt_stage.py`):**
  - Fixed bare `settings.ANTHROPIC_API_KEY` -> `config_module.settings.ANTHROPIC_API_KEY` at line 906 in `run_srt_stage()` so Step 1 completion auto-chains cleanly into Step 2 translation instead of raising `NameError: name 'settings' is not defined`.
- **Gemini TTS Empty-Audio Hardening (`backend/app/services/tts_engines.py`, `backend/app/services/narration.py`, `backend/tests/test_speaker_narration.py`):**
  - Added `safetySettings` (`BLOCK_ONLY_HIGH` across the 4 harm categories) and `GeminiEmptyAudioError(TtsEngineError)` carrying `finish_reason` / `block_reason` in `synthesize_gemini_tts_pcm()`.
  - Added 3-stage prompt-variant retry on HTTP 200 empty-audio responses (`verbatim` -> `Say aloud: {text}` -> plain `{text}`) with structured diagnostic warnings (`finish_reason`, `block_reason`, cue preview) and excluded prompt-level blocks (`promptFeedback.blockReason`) from `usage_out` token accounting to match Google Gemini API billing.
  - Added 2-tier recovery in `narration.py` Gemini branch: soft rewrite retry via `condense_single_cue_text(..., force_translate=True)` followed by graceful cue skip (`b""`) on persistent `GeminiEmptyAudioError`, keeping fatal errors (`401/403`, network exhaustion) fail-fast.
  - Verification: `pytest backend/tests/test_drive_download_progress.py backend/tests/test_video_render.py backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py -q` (**52/52 passed**).
- **Provider-Switch Regenerate Narration (`endpoints/narration.py`, `services/narration.py`, `batch_state.py`, `transVoiceApi.ts`, `TransVoiceWorkspace.tsx`, `TtsQueueTable.tsx`, `NarrationPanel.tsx`):**
  - Exposed `draft["provider"]` in `GET /api/v1/tts/states` and SSE `narration_update` events so Step 3 UI detects when an active/failed/ready narration was created with a different TTS provider than the currently selected `MarketGlobalConfig.tts_provider`.
  - Added `force: bool = Query(False)` to `POST /api/v1/tts/{task_id}/{market_id}/generate` allowing users to supersede a `queued` / `running` / `failed` / `ready` job via cooperative version fencing (`version += 1`, clearing `locked_by`/`locked_at` and stale `draft["progress"]`, attaching the new active provider config).
  - Validated Edge TTS voice IDs in `attach_provider_config()` so switching from Gemini TTS -> Edge TTS with leftover non-Edge voice names fails fast with a clear Vietnamese message.
  - Wired `"Tạo lại giọng đọc"` button (`force=true`) into both `TtsQueueTable.tsx` and `NarrationPanel.tsx` whenever `hasProviderMismatch` (even while `queued`/`running`) or `ready`.
  - Verification: `pytest` (**54/54 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).
- **Edge TTS Bounded Worker Pool + Adaptive Pacing & Claude `tool_use` Recovery (`services/narration.py`, `services/srt_translator.py`, `.env`):**
  - Replaced unbounded per-cue `asyncio.create_task` fan-out (2,197 simultaneous coroutines) in `narration.py` Edge TTS branch with a fast cached-cue pre-pass + bounded `asyncio.Queue` worker pool (`worker_count = min(EDGE_TTS_CONCURRENCY, uncached)`), adaptive handshake pacing (`0.10s..0.60s`), `TCPConnector(limit_per_host=concurrency, force_close=True)`, and detailed error logging (`exc` message).
  - Lowered `.env` `EDGE_TTS_CONCURRENCY` from `4` to `3` to eliminate Microsoft Edge TTS `ConnectionClosedBeforeAudio` rate-limit bursts.
  - Updated `_call_claude_messages()` in `srt_translator.py` to parse stringified JSON `tool_use.input["items"]` and retry up to 3 attempts when `tool_use` omits valid `items` instead of failing immediately.
  - Verification: `pytest` (**55/55 passed**).
- **Multi-Worker Safe Lease Reclaim & "Tiếp tục" Resume Controls Across Steps 2–4 (`narration.py`, `runner.py`, `endpoints/narration.py`, `endpoints/render.py`, `video_renderer.py`, `renderApi.ts`, `TransVoiceWorkspace.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `NarrationPanel.tsx`, `RenderQueueTable.tsx`):**
  - Added `.with_for_update(skip_locked=True)` to `narration.reclaim_expired_leases()` to prevent multi-worker janitor race conditions from running duplicate narration jobs concurrently; lowered worker janitor sweep interval in `runner.py` from `60s` to `30s`.
  - Preserved `draft["progress"]` on `POST /api/v1/tts/{task_id}/{market_id}/generate?force=true` when resuming on the same provider (still clears on provider change or `ready`).
  - Added `force: bool = Query(False)` to `POST /api/v1/render/tasks/{task_id}/markets/{market_id}` and cleared `locked_by` / `locked_at` inside `video_renderer.enqueue_render_job()`.
  - Added `"Tiếp tục dịch"` (Step 2), `"Tiếp tục"` / `"Tiếp tục giọng đọc"` (Step 3 table & modal), and `"Tiếp tục"` (Step 4 render) buttons for active/stuck states (`queued`, `running`, `translating`, `separating`, `mixing`) so users can resume immediately after worker/API restarts while reusing disk caches.
  - Verification: `pytest` (**56/56 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).
- **Edge TTS High-Resilience Requeue, Adaptive Serial Degrade & `EDGE_TTS_PROXY` (`config.py`, `services/narration.py`, `.env.example`, `tests/test_speaker_narration.py`):**
  - Added `EDGE_TTS_PROXY` config setting forwarded directly to `edge_tts.Communicate(..., proxy=...)` when set.
  - Raised per-cue `max_attempts` from `5` -> `8`, added `max_requeues = 2` (requeueing `ConnectionClosedBeforeAudio` / `1006` cues to the tail of `pending_queue` instead of aborting the whole narration job), and added automatic degraded serial mode (`degraded_serial_mode` after `>= 3` consecutive drops with pacing up to `1.5s` / cooldown up to `5.0s`, auto-recovering after `>= 6` consecutive successes).
  - Verification: `pytest` (**57/57 passed**).
- **Built-in OmniVoice Voice Catalog (`voices/omnivoice/`), Voice Consistency Fixes & Step 4 Hardware Subtitle Burn-In (`config.py`, `voice_catalog.py`, `tts_engines.py`, `narration.py`, `market_service.py`, `endpoints/markets.py`, `scripts/omnivoice_server.py`, `video_renderer.py`, `marketApi.ts`, `VoiceSampleEditor.tsx`, `.env.example`):**
  - Added `VOICES_CATALOG_DIR` (default `./voices`) and `backend/app/services/voice_catalog.py` indexing all 82 WAV reference voices across 13 languages (`ar`, `en`, `es`, `fil`, `fr`, `hi`, `id`, `ja`, `ko`, `ru`, `th`, `tr`, `vi`) with exact transcripts (`voices.json`), seeds, and measured CPS (`voices/voice_speed.json`).
  - Added market catalog endpoints (`GET /api/v1/markets/voice-catalog`, `GET /api/v1/markets/voice-catalog/{lang}/{voice_id}/preview`, `POST /api/v1/markets/{market_id}/voice-sample/{gender}/preset`) and wired preset selector/preview/apply (with automatic CPS sync) into `VoiceSampleEditor.tsx`.
  - Fixed OmniVoice batch duration-retry bug where `synthesize_omnivoice_remote_pcm()` dropped `voice_id` and `ref_audio_path`, causing random unconditioned voices mid-track; added deterministic per-voice `seed` across `_LocalOmniVoiceRunner`, `synthesize_omnivoice_remote_pcm()`, `synthesize_omnivoice_batch_pcm()`, and `scripts/omnivoice_server.py` (plus `OMNIVOICE_NUM_STEP` forwarding in local runner).
  - Added `_polish_reference_wav()` in `normalize_voice_sample()` to trim excessive leading silence (`> 200ms` -> `50ms`, fixing `fil/drF1_d4.wav`) and apply linear gain boost (capped at `-1.5 dBFS` peak) to quiet samples (`mean < -28 dBFS`, fixing `id/vxF1_d4.wav` and `id/vxM1_d4.wav`).
  - Added automatic catalog fallback in `narration.attach_provider_config()` so OmniVoice markets without manually uploaded reference audio resolve the language's recommended catalog voice (`ref_audio` + `ref_text` + `seed`) instead of falling back to unanchored Voice Design.
  - Added `RENDER_VIDEO_ENCODER` (`auto` | `nvenc` | `qsv` | `libx264`), `video_renderer.detect_video_encoder()` (`h264_nvenc` -> `h264_qsv` -> `libx264` with automatic runtime fallback to `libx264`), and 1/4-resolution downscale-blur-upscale (`scale=bw:bh:flags=bilinear,boxblur=...,scale=w:mask_h:flags=bilinear`) for Step 4 blurred subtitle burn-in.
  - Verification: `pytest backend/tests/test_drive_download_progress.py backend/tests/test_video_render.py backend/tests/test_speaker_narration.py backend/tests/test_hardware_policy.py -q` (**63/63 passed**), `npm run build` (**0 errors**), `npm test` (**56/56 passed**).
