# KB Delta: `feat/universal-pipeline-speed`

- **Branch:** `feat/universal-pipeline-speed`
- **Parent Branch:** `feat/local-data-scan-isolation` (inherits `.kb-delta/feat-local-data-scan-isolation.md` and ancestor deltas back to `main`)
- **Status:** Implemented & verified locally (unmerged)
- **Target Notion Master KB Pages (on merge into `main`):**
  - `State`
  - `Worker & Media Pipeline`
  - `Decision Log (ADR)`

---

## 1. Summary of Changes (Hardware-Adaptive Speed Optimizations)

### A. Stage 1 Vocal Separation (`backend/app/services/vocal_separator.py`)
- **Vectorized `istft_mdx()`:** Replaced the pure-Python `for t in range(DIM_T)` overlap-add loop with precomputed offset/norm tables and `np.bincount()` (accelerates CPU, OpenVINO, and CUDA machines identically).
- **Dynamic CUDA Batching:** `_OrtRunner` inspects ONNX input batch dimension and enables `max_batch_size = 4` on `CUDAExecutionProvider` (with automatic fallback to `batch = 1` on fixed-batch models, OOM, CPU, or OpenVINO).
- **Tuned `CUDAExecutionProvider`:** Configured `arena_extend_strategy: kNextPowerOfTwo`, `cudnn_conv_algo_search: HEURISTIC`, and `do_copy_in_default_stream: True`.

### B. Stage 2 FFmpeg Video Render (`backend/app/services/video_renderer.py`, `backend/app/core/config.py`)
- **Hardware-Accelerated Decode (`-hwaccel`):** Added `_hwaccel_decode_args()` mapping `h264_nvenc -> cuda`, `h264_qsv -> qsv`, `h264_amf -> d3d11va` (Windows).
- **3-Tier Runtime Fallback in `_run_ffmpeg_remux()`:** `(hw_encoder, hwaccel=True)` -> `(hw_encoder, hwaccel=False)` -> `("libx264", hwaccel=False)`.
- **Configurable NVENC Preset:** Added `RENDER_NVENC_PRESET` (`p1..p7`, default `p3`) in `config.py` and `.env.example`.

### C. Step 3 TTS & Audio Mixing (`backend/app/services/narration.py`, `backend/app/services/tts_engines.py`, `scripts/omnivoice_server.py`)
- **Vectorized `_mix_into_track()`:** Replaced sample-by-sample Python `array("h")` loop with NumPy `int32` addition + `np.clip(-32768, 32767)`.
- **Single-Pass FFmpeg `atempo` for Gemini TTS:** Added `base_tempo` to `fit_pcm_to_window()` so market speaking rate and window-overflow speed adjustments execute in a single FFmpeg subprocess instead of two.
- **Hardware-Adaptive CUDA Precision in `scripts/omnivoice_server.py`:** Enables TF32 (`allow_tf32 = True`) and uses `bfloat16` on CUDA GPUs supporting BF16 (Ampere/Ada/Blackwell), `float16` on older CUDA/MPS GPUs, and `float32` on CPU.
- **Batch-First OmniVoice Fitting & Cache-Progress Batching (`backend/app/services/tts_engines.py`, `backend/app/services/narration.py`):** Moved `on_progress` out of the per-cached-cue OmniVoice loop (1 DB update per role instead of N DB updates), limited sequential single-cue `/clone` duration retries to severe overflows (`>1.95x`) with parallel `asyncio.gather` CPU `atempo` fitting, and upgraded empty-clip recovery to `(speed=1.0) -> (speed=0.85, step=16, seed+1) -> (speed=1.0, dur=1.8s, step=16, seed+2) -> (speed=0.8, step=16, seed+3)`.

- **Local Folder Task Deduplication (`backend/app/services/local_data_scanner.py`, `backend/app/services/transvoice_service.py`):** Added `deduplicate_visible_tasks()` and wired it into `load_user_batches()` so superseded/cancelled historical tasks pointing to the same `data/<video>` folder do not appear as duplicate rows in the video list or SSE snapshot.
- **Disable Empty Diarization Gap Rows (`backend/app/services/speaker_review.py`, `backend/app/services/narration.py`, `backend/app/api/v1/endpoints/narration.py`):** Removed empty `original=""` (`index=0`) gap-row insertion in `speaker_review.align()` and filtered legacy empty gap rows in `narration.prepare()`, `narration.edit()`, and `endpoints.narration.view()` so `/tts` displays only real SRT cues without breaking saves on existing drafts.
- **Step 2 Translation DB Pool Resilience (`backend/app/services/srt_translator.py`):** Coalesced cached-batch progress into a single callback before calling Claude, throttled live progress DB writes (`>= 5%` or `>= 3s`), made progress DB updates best-effort so transient `QueuePool` timeouts cannot abort completed batches at 95%, and added short retry backoff (`_retry_db_write`) on final completion/failure DB writes.
- **4-Lane CPU/GPU/NVENC/Network Resource Scheduler (`backend/app/services/resource_lanes.py`, `backend/app/worker/runner.py`, `backend/app/worker/stages/srt_stage.py`, `backend/app/services/narration.py`, `backend/app/services/video_renderer.py`, `backend/app/services/vocal_separator.py`, `backend/app/services/hardware_policy.py`):** Replaced flat worker job slots with 4 independent hardware lanes (`gpu_compute` with ASR > local OmniVoice TTS priority and per-batch yielding, `cpu_heavy` for diarization/UVR-MDX CPU/libx264 fallback capped at ~75% CPU cores in `max` mode, `nvenc` for dedicated H.264 hardware encoding running concurrently with CUDA/CPU, and `network` for detached `auto_chain_translate` + cloud/remote TTS). Switched local `.env` to `WORKER_PROCESSES=1` for centralized zero-contention lane coordination and lower DB/VRAM overhead.
- **Step 1 Auto-Chain Heartbeat Race & Step 2 5%-Convoy Fix (`backend/app/worker/queue.py`, `backend/app/worker/runner.py`, `backend/app/worker/stages/srt_stage.py`, `backend/app/services/srt_translator.py`):** Stopped `_heartbeat_loop` cleanly via `heartbeat_stop_event` before `commit_task_completion()` (and ignored `completed` rows inside `_heartbeat_loop`) so lease-loss cancellation can no longer abort `auto_chain_translate` right after SRT completion. Held `sem` across the full per-batch translation + reflection/condense lifecycle in `translate_srt_cues_with_claude()` so each batch caches and advances progress smoothly instead of freezing at 5% until all Pass-1 batches finish.

---

## 2. Verification Results
- Backend pytest: 82/82 passed (`test_video_render.py`, `test_speaker_narration.py`, `test_local_data_scanner.py`, `test_worker_benchmark.py`, `test_phase3_worker_queue.py`, `test_phase3_media_pipeline.py`), including round-trip STFT/ISTFT accuracy, dynamic GPU batching, 3-tier `-hwaccel` fallback, vectorized `_mix_into_track` clipping, and single-pass `base_tempo` `fit_pcm_to_window`.

### P0 Pipeline Quality & Windows Operations Upgrades (Phase 1 + Phase 5.1)
- **Slot-Based Translation Budget & Speaker-Aware Translation (`backend/app/services/srt_translator.py`)**:
  - Added `compute_cue_slot_sec()` (harmonized `+1.20s` max spillover clamped by `next_start - 40ms`) to compute realistic speaking slot budgets instead of raw cue duration.
  - Added `load_speaker_roles_for_srt()` reading cached Step-1 diarization (`speakers.json`, verified via SRT SHA-256) to pass `"speaker": "Nam" | "Nữ"` into Claude translation batches for accurate pronouns/honorifics without breaking prompt cache.
- **TTS Acoustic QC, Per-Language Speed Caps & FLAC Cue Cache (`backend/app/services/tts_qc.py`, `tts_engines.py`, `narration.py`)**:
  - Added fast in-process `tts_qc.py` checking internal dead silence (`> 850ms`), spectral high-band shrillness (`4.5-10.5 kHz`) + NumPy high-shelf de-esser, voiced F0 gender sanity via Parselmouth, and cached 3D-Speaker CAM++ (`sherpa_onnx`) voice-drift cosine similarity, with single shifted-seed retry on failure.
  - Added per-language `LANGUAGE_MAX_ATEMPO` ceilings (`ko/ja: 1.20x`, `ar/hi/tr: 1.25x`, others `1.35x`) with single-pass Claude text condensation before falling back to `atempo`, bounded `-18 dBFS` active-RMS cue normalization + soft peak limiter, `alimiter` on final MP3 export, and lossless in-process `.flac` cue caching (`soundfile`, ~65% disk savings, legacy `.pcm` backward-compatible).
- **Windows Keep-Awake & GPU Capability Probe (`backend/app/services/keep_awake.py`, `worker/runner.py`, `hardware_policy.py`, `worker/benchmark.py`)**:
  - Added Win32 `SetThreadExecutionState` keep-awake controller toggled automatically while worker jobs are active.
  - Added `probe_gpu_capabilities()` detecting NVIDIA VRAM, CUDA/DirectML/TensorRT availability, and GPU feature flags (`supportsGpuInpaint`, `supportsGpu3Stem`, `supportsGpuOcr`) exposed in machine benchmark results.
- Added unit tests in `backend/tests/test_p0_tts_qc_and_slot.py`.

### Phase 2 Hardsub OCR Extractor (`RapidOCR` ONNX / Hybrid ASR+OCR)
- Created `backend/app/services/ocr_hardsub.py` (0 PyTorch, streaming FFmpeg ROI `bgr24` pipe -> 4x grayscale frame-diff gate -> `rapidocr-onnxruntime` inference -> box-size & corner-watermark sign filter -> consensus temporal cue merging -> `merge_ocr_and_asr_cues` hybrid merge).
- Extended `ALLOWED_ASR_PROVIDERS` (`faster_whisper`, `groq`, `hardsub_ocr`, `hybrid_ocr`), added `HARDSUB_OCR_*` settings in `backend/app/core/config.py`, created Alembic migration `0021_hardsub_ocr_providers.py`, updated `Profile` / `DubTask` check constraints, `/api/v1/auth/me/asr` (`ocrAvailable`), `srt_stage.py` (with automatic Faster-Whisper fallback if 0 hardsub cues found), and `AsrSettingsField.tsx` Vietnamese options.
- Added optional `requirements-ocr.txt` and end-to-end FFmpeg + RapidOCR tests in `backend/tests/test_hardsub_ocr.py`.

### Data-First Local SQLite WAL & Cloud `job_runs` Tracking (`LOCAL_STATE_MODE=sqlite`)
- **Dual-DB Split (`backend/app/core/local_db.py`, `config.py`, `models/transvoice.py`, `models/narration.py`, `models/render_job.py`):**
  - Default `LOCAL_STATE_MODE=sqlite` stores all local video/queue state (`dub_batches`, `dub_tasks`, `dub_task_chunks`, `narrations`, `render_jobs`) in `<MEDIA_DATA_DIR>/.nozvi_local.db` (SQLite WAL via `aiosqlite`, `schema_translate_map={"public": None}`, cross-dialect `Uuid`/`JSON`, `with_for_update_safe`, `build_upsert_stmt`, `build_insert_ignore_stmt`).
  - Supabase Cloud (`DATABASE_URL`) stores only Accounts/Auth (`profiles`, `user_drive_credentials`), Markets/Global Config/API Usage (`markets`, `market_global_config`, `api_usage_logs`), System Event Logs (`transvoice_event_logs`, FK on `task_id` dropped), `worker_machines`, and lightweight `public.job_runs`.
- **Data-First Mirror & Machine-Shared State (`backend/app/services/local_data_scanner.py`, `transvoice_service.py`, `batch_state.py`, `narration.py`):**
  - Local `data/` folders are mirrored 1:1 on each scan: new folders appear immediately, deleted inactive folders are auto-pruned along with empty batches, and any user signed into the same machine shares the local `data/` video list without cross-account video sync.
- **Local SSE Bridge (`backend/app/services/sse_hub.py`, `backend/app/api/v1/endpoints/internal.py`, `router.py`):**
  - Eliminates idle Supabase `asyncpg LISTEN` connections in SQLite mode; worker pushes progress events to `POST http://127.0.0.1:8000/api/v1/internal/sse-push` (loopback-only + `X-Nozvi-Internal-Token`), broadcasting live progress across connected users on the local machine.
- **Cloud Job Execution Tracking (`backend/alembic/versions/0022_job_runs_tracking.py`, `models/job_run.py`, `services/job_tracker.py`, `endpoints/transvoice.py`, `SystemLogsWorkspace.tsx`):**
  - Added Alembic migration `0022_job_runs_tracking` creating `public.job_runs` and dropping the FK constraint on `transvoice_event_logs.task_id`.
  - Wired best-effort `record_job_run_milestone()` hooks at batch init, Step 1 SRT completion/failure, Step 2 translation completion/failure + USD cost, Step 3 TTS completion/failure + Gemini USD cost, Step 4 render completion/failure, and task cancel.
  - Added `GET /api/v1/transvoice/job-runs` (Admin sees all users, Member sees own runs) and the **"Theo dõi công việc"** tab inside `SystemLogsWorkspace.tsx`.
- **Verification:** Backend pytest `59/59 passed` (`test_local_sqlite_and_job_runs.py` + full regression suite), `backend.app.main` import OK, single Alembic head `0022_job_runs_tracking`, Frontend `npm run build` + `npm test` `56/56 passed`.

### Phase 3: Bundled Multi-Language Fonts, Quick Preview, Video Speed, Aspect Presets & 3-Stem GPU Audio Sidecar
- **Bundled Multi-Language Fonts (`backend/app/services/render_fonts.py`, `backend/assets/fonts/README.md`):**
  - Added automatic `market_code` / `target_language` -> ASS `Fontname` mapping (`KR -> Noto Sans KR`, `JP -> Noto Sans JP`, `TH -> Noto Sans Thai`, `AR -> Noto Sans Arabic`, `HI -> Noto Sans Devanagari`, `VI -> Be Vietnam Pro`, default `Noto Sans`).
  - Automatically passes `fontsdir='<escaped>'` into FFmpeg's `ass=` filter when bundled `.ttf`/`.otf`/`.ttc` files exist in `RENDER_FONTS_DIR` or `backend/assets/fonts/`.
- **Video Speed, Aspect Presets & Quick 10s/PNG Preview (`backend/app/services/video_renderer.py`, `backend/app/schemas/render.py`, `backend/app/api/v1/endpoints/render.py`):**
  - Extended `RenderSubtitleConfig` (JSON-backward-compatible, 0 DB migrations) with `videoSpeed` (`0.95..1.10`, synced `setpts=PTS/speed`, `atempo=speed`, and ASS cue scaling), `aspectPreset` (`original`, `9:16` `1080x1920`, `3:4` `1080x1440`), `separationMode` (`fast_2stem`, `cinematic_3stem`), and 3-channel independent gains (`voiceGain`, `musicGain`, `sfxGain`).
  - Added `POST /api/v1/render/tasks/{task_id}/markets/{market_id}/preview` (`format="mp4"` 10s preview or `format="png"` instant frame) and `GET /api/v1/render/capabilities`.
- **3-Stem Audio GPU Sidecar (`backend/app/services/audio_separator_3stem.py`, `scripts/audio_sep3_server.py`, `requirements-sep3.txt`):**
  - Added isolated FastAPI sidecar (`127.0.0.1:8882`, 0 PyTorch in main worker) producing cached shared per-video `music.m4a` and `sfx.m4a` reused across all target markets, coordinated via `resource_lanes.lanes.gpu_compute`, with automatic graceful fallback to `fast_2stem` (`UVR-MDX-NET`) when sidecar is unavailable.
- **Step 4 UI (`src/client/types/render.ts`, `src/client/services/renderApi.ts`, `src/client/components/workspace/transvoice/RenderQueueTable.tsx`):**
  - Added pure Vietnamese controls for aspect preset, video speed, 2-stem/3-stem separation mode, and independent voice/music/SFX volume sliders.
- **Verification:** Backend pytest `63/63 passed` (including real FFmpeg E2E PNG & MP4 preview in `test_phase3_render_and_sep3.py`), Frontend `npm run build` + `npm test` `56/56 passed`.
