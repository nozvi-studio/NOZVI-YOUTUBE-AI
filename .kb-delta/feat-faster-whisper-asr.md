# Branch KB Delta: `feat/faster-whisper-asr`

- **Branch:** `feat/faster-whisper-asr`
- **Parent Branch:** `main` (forked at `6f6a339`)
- **Status:** Active (unmerged; do not mutate Notion Master KB directly until merged into `main`)
- **Scope:** Switch TransVoice Step 1 (SRT extraction worker) default ASR provider to local `faster-whisper` (CTranslate2) while keeping `GroqWhisperProvider` selectable via `ASR_PROVIDER=groq`. Docker and YouTube Research fallback (`backend/app/services/transcript.py`) are intentionally out of scope on this branch.

---

## 1. Pending Updates for Notion Master KB (`State` & Domain Sub-Pages)

### A. TransVoice Step 1 / Backend Architecture
- **`backend/app/services/asr_provider.py`:**
  - Added `FasterWhisperProvider` implementing `ASRProvider` protocol with exact `verbose_json` output parity (`language`, `language_probability`, `duration`, `segments: [{id, start, end, text}]`).
  - Added thread-safe lazy model singleton cache (`_FASTER_WHISPER_MODEL_CACHE` + `threading.Lock`) and `clear_faster_whisper_model_cache()` so `WhisperModel` is loaded once per worker process and safely shared across threads.
  - Offloads synchronous `model.transcribe(...)` and generator consumption `list(segments)` into `asyncio.to_thread(...)`, bounded by the shared worker `_get_whisper_semaphore()` (`MAX_CONCURRENT_WHISPER_CALLS`).
  - Uses lazy import of `faster_whisper.WhisperModel` and wraps runtime/import errors in `MediaPipelineError("whisper_failed", ...)`.
  - Added `build_asr_provider(target_settings, *, semaphore=None)` factory routing between `FasterWhisperProvider` (`faster_whisper`, default) and `GroqWhisperProvider` (`groq`).
- **`backend/app/worker/stages/srt_stage.py`:**
  - Replaced hardcoded `GroqWhisperProvider(...)` instantiation with `asr_provider.build_asr_provider(config_module.settings, semaphore=_get_whisper_semaphore())`.
  - Upgraded sequential chunk loop into an overlapped producer-consumer pipeline: bootstraps `detected_language` on chunk 0, fans out remaining chunks concurrently under `ASR_CHUNK_CONCURRENCY` (default `2`, range `1..8`), immediately hands each finished ASR chunk off to concurrent `GroqSrtProofreader.proofread_transcript_payload(...)` under `SRT_PROOFREAD_CONCURRENCY` (default `2`, range `1..8`), serializes `AsyncSession` DB writes with a per-task `asyncio.Lock`, and assembles final SRT in strict `chunk_index` order.
- **`backend/app/core/config.py` & `.env.example`:**
  - Added `ASR_PROVIDER` (`faster_whisper` default | `groq`) and `FASTER_WHISPER_*` tuning variables:
    - `FASTER_WHISPER_MODEL` (default `large-v3-turbo`)
    - `FASTER_WHISPER_DEVICE` (default `cpu`; `cpu` | `cuda` | `auto`)
    - `FASTER_WHISPER_COMPUTE_TYPE` (default `int8`)
    - `FASTER_WHISPER_CPU_THREADS` (default `4`, min `0`)
    - `FASTER_WHISPER_NUM_WORKERS` (default `1`, min `1`)
    - `FASTER_WHISPER_BEAM_SIZE` (default `5`, range `1..10`)
    - `FASTER_WHISPER_VAD_FILTER` (default `false` to prevent dropping soft drama dialogue over music), `FASTER_WHISPER_VAD_THRESHOLD` (default `0.3`), `FASTER_WHISPER_VAD_MIN_SPEECH_MS` (default `100`), `FASTER_WHISPER_VAD_MIN_SILENCE_MS` (default `300`), `FASTER_WHISPER_VAD_SPEECH_PAD_MS` (default `300`)
    - `FASTER_WHISPER_WORD_TIMESTAMPS` (default `true`), `FASTER_WHISPER_CONDITION_ON_PREVIOUS_TEXT` (default `false`), `FASTER_WHISPER_NO_SPEECH_THRESHOLD` (default `0.6`), `FASTER_WHISPER_HALLUCINATION_SILENCE_THRESHOLD` (default `0.0`), `FASTER_WHISPER_PAUSE_SPLIT_SEC` (default `0.5`), `FASTER_WHISPER_COMMA_SPLIT_MIN_CHARS` (default `8`), `FASTER_WHISPER_INITIAL_PROMPT` (optional)
    - Optional AI SRT Proofreader: `SRT_PROOFREAD_ENABLED` (default `false`), `SRT_PROOFREAD_MODEL` (default `qwen/qwen3.8-27b`), `SRT_PROOFREAD_BATCH_SIZE` (default `40`, range `10..100`) implemented in `backend/app/services/srt_proofreader.py` using sparse-diff JSON edits with strict timestamp locking.
    - `FASTER_WHISPER_DOWNLOAD_ROOT` (default empty -> HuggingFace default cache)
  - Updated `validate_phase3_runtime_settings()` so `GROQ_API_KEY` is required in `production` only when `ASR_PROVIDER=groq`, and added fail-fast validation for `ASR_PROVIDER` and `FASTER_WHISPER_*`.
  - Added configurable SQLAlchemy async pool settings (`DB_POOL_SIZE=2` [1..20], `DB_MAX_OVERFLOW=3` [0..20], `DB_POOL_RECYCLE_SEC=300` [>=30]) wired into `backend/app/core/database.py` to prevent `EMAXCONNSESSION` on 15-connection Supabase Session Pooler when running `web-api` + `media-worker` concurrently.
- **`backend/requirements.txt`:**
  - Added `faster-whisper>=1.1.0` and pinned `av>=11,<19` (PyAV 19 removed `metadata_errors` required by `faster-whisper 1.2.1`).

### B. Test Suite & Tech Debt Delta
- Added `backend/tests/test_faster_whisper_provider.py` (5 unit tests covering `FasterWhisperProvider` transcription, model caching, language normalization, SRT rendering parity, missing file / runtime error wrapping, `build_asr_provider` routing, and `validate_phase3_runtime_settings` rules).
- Updated existing Groq-specific worker/config tests (`test_phase3_media_pipeline.py`, `test_phase3_runtime_fixes.py`, `test_phase3_vps_readiness.py`, `test_worker_stage_logging.py`) to explicitly set `ASR_PROVIDER="groq"` when monkeypatching `GroqWhisperProvider`.
- **Deferred / Tech Debt Note:** Docker (`Dockerfile` / `docker-compose.yml` model cache volume & optional CUDA image) and YouTube Research fallback (`backend/app/services/transcript.py`) were intentionally deferred for local-first rollout.

---

## 2. Candidate ADR Entry (Promote to `Decision Log (ADR)` Upon Merge)

- **Title:** Switch TransVoice Step 1 Default ASR Backend to Local `faster-whisper` with Configurable `ASR_PROVIDER`
- **Context:** Relying exclusively on Groq Whisper API incurred external API rate limits, network transport errors, and mandatory `GROQ_API_KEY` in production. Local CTranslate2 inference via `faster-whisper` eliminates API quota bottlenecks for TransVoice Step 1 while keeping `GroqWhisperProvider` available as a cloud fallback.
- **Decision:** Implement `FasterWhisperProvider` behind the existing `ASRProvider` protocol and route via `ASR_PROVIDER` (defaulting to `faster_whisper` with CPU `int8`, `small`, `vad_filter=true`, `cpu_threads=4`, `num_workers=1`). Offload inference to `asyncio.to_thread` with a process-level thread-safe model singleton and shared concurrency semaphore.
- **Consequences:**
  - Zero external ASR API dependency for TransVoice Step 1 in local/self-hosted mode.
  - First run downloads the configured CTranslate2 model from HuggingFace into local cache (`FASTER_WHISPER_DOWNLOAD_ROOT` or default HF cache).
  - Existing `DubTaskChunk.transcript_json` and `render_srt_from_chunks` contracts remain unchanged.
