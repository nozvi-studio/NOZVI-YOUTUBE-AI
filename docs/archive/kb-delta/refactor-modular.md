# Branch KB Delta — `refactor/modular`

- **Branch:** `refactor/modular`
- **Parent Branch:** `feat/phase3-backend` (base commit `5ff5fee`)
- **Date:** 2026-12-14
- **Status:** R0–R6 done; unpushed. No application behaviour changed (apart from the two bug fixes merged from `fix/drive-revoke-and-tts-states`).
- **Scope:** Modular refactor of backend and frontend, in steps R0–R6. Each step keeps routes, payloads and behaviour unchanged.

---

## 1. Plan (proposed 2026-12-14; user approved starting R0)

| Step | Content |
| --- | --- |
| R0 | Baseline: failing-test list, OpenAPI snapshot, FE build/tests, import-linter. |
| R1 | Done: one import root `backend.app.*`, rename `worker/queue.py` -> `worker/job_queue.py`, add missing `__init__.py`. Sidecar move deferred to R2 (speakers module); `config.py` split deferred to R3. |
| R2 | Done: `services/` and `api/v1/endpoints/` removed; 61 files moved with `git mv` into `app/modules/<feature>/` and `app/shared/` (layout in section 5). File names kept (no renames) so history follows. `models/` and `schemas/` stay as shared layers. |
| R3 | Done: `video_renderer` -> 12 files (`render_config`, `render_subtitles`, `render_encoders`, `render_filters`, `render_ffmpeg`, `render_job_queue`, `render_preview`, ...); `drive_client` -> `drive_common/oauth/scan/download/upload` + facade; `srt_translator` -> `translation_state`, `claude_client`, `translation_engine`, `translation_cue_context`, `translation_batch_cache`, `translated_srt_files`, `srt_compare`; `ocr_hardsub` -> `ocr_defaults/engine/box_filter/cue_merge/frames`; `narration` -> `narration_errors/draft/cache/render/leases`; `tts_engines` -> `tts_common/voice_samples/audio/omnivoice_local/omnivoice/gemini` + facade; `pipeline/router.py` -> `batches/tasks/srt/events/monitoring` sub-routers (same route order); `config.py` -> `config_defaults.py`, `config_parsers.py`, `Settings.__init__` in 10 ordered `_load_*` sections. Pure moves (verified line-by-line / AST); test monkeypatch targets moved to where the caller looks the name up. |
| R4 | Done: `worker/stages/` = `task_context` (`TaskRunContext`, ownership guard, heartbeat), `download_stage`, `extract_stage`, `asr_stage` (`AsrTranscription`), `ocr_stage`, `srt_output_stage`, `followup_stage`, `failure_handling` (exception classification, scratch-busy / lease-loss / failure handlers, `finalize_task_run`); `srt_stage.py` 1096->139 (orchestrator only); `runner.py` 876->642 (`process_task` = context -> load task -> heartbeat -> SRT pipeline race -> typed except handlers -> finalize; `run_worker_loop` unchanged). Moved log calls keep their original logger names. |
| R5 | Done: `src/client/features/{auth,research,settings,logs,markets,transvoice}`; code used by 2+ features (TransVoice API/types/upload context, AuthContext, httpClient, ui/layout/common) stays shared. Split `MarketsWorkspace` 2232->324, `TransVoiceWorkspace` 1333->512, `NarrationPanel` 1605->290, `TransVoiceUploadContext` 1102->513, `RenderQueueTable` 1047->311 into hooks + section components (hook call order verified identical). Move commit bundle byte-identical. |
| R6 | Done: `backend/tests/{api,contracts,core,shared,worker,integration,support,modules/<feature>}`; phase-named files renamed by subject; `phase3_test_fakes.py` -> `support/fakes.py`; snapshot -> `contracts/snapshots/openapi.json`. 343 tests, same names before/after. |

## 2. Decisions

- **Module boundary:** other code imports a module only through its public surface (`__init__.py` / `service.py`); `core/` and `shared/` never import `modules/`. Enforced by import-linter contracts added as modules appear.
- **No re-export shims when moving modules:** tests use `monkeypatch.setattr(module, ...)` in 234 places; patching a shim leaves the real module untouched, so tests would pass without testing anything. Imports in code and tests move in the same commit.
- **One import root `backend.app`:** 56 `try: from backend.app... except ImportError: from app...` blocks and 81 relative imports were rewritten (AST codemod; every try/except pair was verified to import the same names). `backend.app` was chosen over `app` because every launcher already uses it (`start-nozvi.bat`, Docker, `deploy/paas/start.sh`, `python -m backend.app.worker`, Alembic with `-c backend/alembic.ini` from the repo root, tests). Two roots could load one file as two module objects, which also defeats monkeypatching. Consequence: the backend must be started from the repo root (already the case everywhere).

- **`models/` and `schemas/` stay shared (R2):** `DubTask` / `DubTaskResponse` are used by 6+ features; moving them into one module would make every other module import that module's internals. Revisit once module APIs exist.
- **Location-independent paths (R2):** code that derived repo paths from `Path(__file__).parents[n]` now uses `core.config.ROOT_DIR` (data dir, fonts, runtime status); sidecar scripts are located relative to the speakers module (`modules/speakers/sidecar/`).

## 3. Baseline and guard rails (R0)

- `.importlinter` (repo root, root package `backend.app` since R1): layers contract `main` > `api | worker` > `services` > `schemas` > `models` > `core`. Kept, with 2 known violations ignored: `core.security -> models.profile`, `schemas.market -> services.climax_voice`.
  Run from the repo root: `lint-imports`.
- `backend/tests/contracts/test_openapi_snapshot.py` + `backend/tests/contracts/snapshots/openapi.json` (84 paths, 69 component schemas). Regenerate only for an intended API change: `UPDATE_OPENAPI_SNAPSHOT=1`.
- Test cleanup: the 41 tests failing at the base commit were stale, not refactor regressions. All fixed in tests only (no `backend/app` change):
  - Main cause: the app defaults to `LOCAL_STATE_MODE=sqlite` since f9881fb, but suites overrode only `get_db` / `database.AsyncSessionLocal`. New helper `use_legacy_postgres_state_mode()` in `phase3_test_fakes.py` (autouse in the shared-Postgres suites), `get_local_db` overrides added, `FakeAsyncSession` fills NOT NULL Python defaults.
  - Others: retuned hardware thread limits (406de2b), TTS step cascade (35c5b8c), Drive `drive.readonly` scope (d04e3d5), `profiles.hardware_mode` (0014), `ocrAvailable` in `/auth/me/asr`, omnivoice fitting threshold, narration provider-switch test re-targeted after Edge TTS removal. Removed only the destination-folder validator assertion (feature removed in 9c6760b).
  - 2 real app bugs found (`worker/runner.py` drive_revoked path, `GET /tts/states` on Postgres) were fixed on `fix/drive-revoke-and-tts-states` and merged here; their xfail markers are removed.
- `backend/requirements-dev.txt`: pytest, pytest-asyncio, import-linter, pyflakes.
- Frontend at base: `tsc --noEmit` clean, `vite build` OK (one chunk > 500 kB warning), `npm test` 56/56.
- Backend after cleanup and fixes: 343 passed, 0 failed. A refactor step must keep it at 0 failed.

## 4. Tech debt found

- `app/`, `app/api`, `app/core`, `app/schemas`, `app/services` have no `__init__.py` (namespace packages).
- 184 function-level imports, mostly avoiding import cycles.
- Files over 1,000 lines: `video_renderer.py` 2156, `narration.py` 1780, `srt_translator.py` 1779, `tts_engines.py` 1699, `ocr_hardsub.py` 1181, `srt_stage.py` 1129, `endpoints/transvoice.py` 1070, `drive_client.py` 1000; FE `MarketsWorkspace.tsx` 2091, `TransVoiceWorkspace.tsx` 1333, `NarrationPanel.tsx` 1285, `TransVoiceUploadContext.tsx` 1102, `RenderQueueTable.tsx` 1047.

## 5. Layout after R2

| Package | Contents |
| --- | --- |
| `shared/` | media_processor, subprocess_compat, srt_utils, sse_hub, hardware_policy, resource_lanes, keep_awake, url_validator, token_crypto |
| `modules/pipeline/` | batch_state, job_tracker, transvoice_logs, monitoring_service, disk_ledger, transvoice_service, local_data_scanner, tus_uploads; `router.py` (was endpoints/transvoice), `internal_router.py` |
| `modules/asr/` | asr_provider |
| `modules/ocr/` | ocr_hardsub, ocr_quality; `router.py` (was endpoints/transvoice_ocr) |
| `modules/translation/` | srt_translator, translation_prompt, translation_providers, glossary_service |
| `modules/markets/` | market_service; `router.py` |
| `modules/speakers/` | speaker_review, speaker_identity, climax_voice, voice_roles; `router.py`; `sidecar/` diarize, campplus, gender_id, ecapa_gender (scripts run by path, was `worker/`) |
| `modules/tts/` | tts_engines, tts_qc, voice_catalog |
| `modules/narration/` | narration; `router.py` |
| `modules/render/` | video_renderer, render_fonts, audio_separator_3stem, vocal_separator, video_inpaint; `router.py` |
| `modules/drive/` | drive_client, drive_provider; `router.py` |
| `modules/research/` | transcript, youtube; `router.py` |
| `modules/storage/` | disk_cleaner, runtime_status; `router.py` |
| `modules/auth/` | `router.py` |
| `modules/system/` | `health_router.py`, `machine_router.py` |
| `api/v1/router.py` | aggregates the module routers (unchanged prefixes and tags) |

Layers contract now: `main` > `api | worker` > `modules` > `shared` > `schemas` > `models` > `core` (kept; `shared` imports no module).
Verified: 343 passed, OpenAPI snapshot unchanged, real ECAPA gender sidecar run from the new path (CUDA).

## 6. After R3 / R5

- Verified on `refactor/modular` after R4+R6 (3 runs): backend 343 passed, OpenAPI snapshot unchanged, import-linter kept; frontend `tsc` 0 errors, `vite build` OK, `npm test` 56/56.
- Facades: `video_renderer.py`, `drive_client.py`, `tts_engines.py`, `srt_translator.py`, `ocr_hardsub.py`, `narration.py` keep re-exporting names other modules use (`__all__`). Tests patch the defining/calling module, not the facade.
- Logger names of moved code changed to the new module paths (message text unchanged); exception classes report a new `__module__`.
- Still over 700 lines: backend `transvoice_service.py` 955, `market_service.py` 915, `config.py` 906, `asr_provider.py` 874, `schemas/transvoice.py` 804; frontend `SrtCompareModal` 958, `transVoiceApi.ts` 953, `SystemLogsWorkspace` 949, `StorageCleanerSection` 841, `BatchQueueTable` 825.
- `tests/e2e/speakerNarration.spec.ts` already referenced labels missing from `NarrationPanel` before R5 (stale e2e; not run).
- Agent worktrees do not get the gitignored font binaries (`backend/assets/fonts/*.ttf`), so 2 font tests fail in a fresh checkout until `setup/bootstrap.ps1` / `scripts/fetch_fonts.py` runs.

## 7. Database Migrations Applied (2026-12-16)

- Applied Alembic migrations `0027_ocr_srt_score_climax` and `0028_remove_edge_tts_default` to the shared Supabase Cloud PostgreSQL database (`0026_dub_tasks_render_overrides` -> `0028_remove_edge_tts_default`). Resolves HTTP 500 `UndefinedColumnError` on `public.markets.tts_climax_config`.

## 8. Step 1 ASR/OCR Selector, Single-Region OCR Editor & Video Streaming Optimization (2026-12-16)

- **Step 1 `/srt` ASR/OCR Selector:** Added `SrtSourceModeBar` (`src/client/features/transvoice/components/transVoiceWorkspace/SrtSourceModeBar.tsx`) directly at the top of `/srt` (`TransVoiceWorkspace.tsx`), wired to `GET/PUT /api/v1/auth/me/asr` for quick switching between ASR (`faster_whisper` / `groq`), OCR (`hardsub_ocr`), and Hybrid (`hybrid_ocr`). `BatchQueueTable.tsx` now also displays the configured `asrProvider` badge on queued/active tasks.
- **Single-Region OCR Editor & Pointer Capture Fix (`OcrRoiEditorPanel.tsx`):**
  - Simplified UI to a single OCR region (drawing a new rectangle replaces the previous region; backend `bands: [band]` / `[]` format preserved).
  - Replaced `onMouseDown/Move/Up/Leave` with Pointer Events (`onPointerDown` + `setPointerCapture`, `onPointerMove`, `onPointerUp`, `onPointerCancel`, `touchAction: 'none'`) and removed `onMouseLeave={handleMouseUp}`, preventing drag cutoff when the cursor leaves the frame bounds.
  - Constrained vertical 9:16 frame canvas to `max-h-[58vh]` with tight `inline-block` image wrapper, collapsed advanced tuning switches into `<details>`, and added debounced auto-load on timeline scrub with client-side LRU frame cache + `AbortController`.
- **Video & Frame Loading Performance:**
  - Backend `GET /api/v1/transvoice/tasks/{task_id}/frame`: added `format=jpeg|png` (default `png` for compatibility; FE uses `jpeg` via `grab_frame_jpeg`), in-memory `(path, mtime, size)` cache for `_probe_video_meta`, and `Cache-Control: private, max-age=300`.
  - Backend Render Streaming (`backend/app/modules/render/router.py` & `backend/app/main.py`): added `POST /api/v1/render/tasks/{task_id}/markets/{market_id}/stream-token` (HMAC-SHA256, 5-min TTL) and `GET /api/v1/render/tasks/{task_id}/markets/{market_id}/stream?token=...` serving `FileResponse` with HTTP Range (`206 Partial Content`) + CORS `expose_headers` (`Content-Range`, `Accept-Ranges`, `Content-Length`). Updated `RenderPreviewModal.tsx` to stream directly instead of buffering full MP4 blobs into RAM.
  - Added `AbortSignal` support to `fetchQuickRenderPreview()` (`QuickRenderPreviewModal.tsx`) and disabled redundant 4s `listBatches` polling in `TransVoiceUploadContext.tsx` while SSE is connected or tab is hidden.
  - Updated OpenAPI snapshot (`backend/tests/contracts/snapshots/openapi.json`).

## 9. Default OCR Mode & SrtCompareModal Detail UI Optimization (2026-12-16)

- **Default Step 1 Mode = `hardsub_ocr`:**
  - Changed `DEFAULT_ASR_PROVIDER` in `backend/app/core/config_defaults.py` to `"hardsub_ocr"` (and local `.env` `ASR_PROVIDER=hardsub_ocr`).
  - `GET /api/v1/auth/me/asr` (`backend/app/modules/auth/router.py`) falls back to `"faster_whisper"` when `profile.asr_provider` is `NULL` and `ocrAvailable` is `False`.
  - Fixed local Faster-Whisper resource-lane routing in `backend/app/shared/resource_lanes.py` and `backend/app/worker/stages/asr_stage.py` so OCR fallback / `hybrid_ocr` local ASR uses `gpu_compute`/`cpu_heavy` instead of `network`.
  - Reordered OCR first in `SrtSourceModeBar.tsx` and `AsrSettingsField.tsx`.
- **SrtCompareModal ("Xem chi tiết") UI Refactor (`src/client/features/transvoice/components/SrtCompareModal.tsx`):**
  - Replaced crowded 7-button header with full-width title, primary translate CTA, WAI-ARIA `"Tải xuống"` dropdown menu (`role="menu"`), compact refresh button, `×` close button, and `Escape` key handler.
  - Split modal body into 2 dedicated WAI-ARIA tabs (`Nội dung phụ đề` / `Chọn vùng OCR`) so `OcrRoiEditorPanel` scrolls independently inside `flex-1 min-h-0 overflow-y-auto` without clipping or squeezing the subtitle table.
  - Adaptive table: renders a clean 3-column layout (`#`, `Thời gian`, `Nội dung phụ đề gốc`) and hides translation-only filters when a task has no translation/market context yet; fixed `filteredCues` `useMemo` dependency array (`scoreCueByIndex`, `lowScoreThreshold`).

## 10. Pre-Run OCR Region Selection (`staged` & `queued`/`failed`/`cancelled`) (2026-12-16)

- **Backend Batch Creation (`ocrConfig`):** Added optional `ocr_config` (alias `ocrConfig`) to `CreateDriveBatchFileInput` and `InitUploadBatchFileInput` (`backend/app/schemas/transvoice.py`), normalized via `ocr_quality.normalize_ocr_config()` and persisted onto `DubTask.ocr_config` in `create_drive_batch` / `init_local_upload_batch` (`backend/app/modules/pipeline/transvoice_service.py`). Updated `backend/tests/contracts/snapshots/openapi.json`.
- **Staged Local Video OCR Selector (`LocalOcrRoiModal.tsx`):** Added client-side modal reading frames directly from local `File` via `<video src={objectUrl} preload="metadata">` (with `URL.revokeObjectURL` cleanup, single OCR region + `setPointerCapture`, and apply-to-all staged videos). Wired to `staged` local rows in `BatchQueueTable.tsx` and submitted via `perVideoOcrConfigByIndex`.
- **Queued / Failed / Cancelled OCR Access:** Added `initialTab?: "subtitles" | "ocr"` to `SrtCompareModal.tsx` and inline `"Chọn vùng OCR"` / `"Sửa vùng OCR"` trigger on `queued`, `failed`, and `cancelled` task rows in `BatchQueueTable.tsx`.

## 10. OCR Band Detection, ASR Fallback Rules & CPU Speed (2026-12-16)

- `ocr_roi_detect.py` (new): samples 24 frames and finds the subtitle band when no region is chosen (no task bands, no explicit argument, `HARDSUB_OCR_ROI_*` at defaults, video >= 60s). The fixed band starting at 74% missed TT012410, whose subtitles sit at ~68%.
- `ocr_quality.ocr_rejection_reason()`: OCR is rejected with no cues, episode score < 50, or < 5 cues/min (density is skipped for user-chosen regions). `hardsub_ocr` then runs ASR; `hybrid_ocr` keeps ASR only. Wrong-region output scored 78-85, so score alone does not catch it.
- `ocr_engine.py`: at most 8 CPU threads (18 threads took 49s vs 17s) and `det_limit_side_len=320` (was 736; 3-4x faster on thin strips, same text on the 3 sample videos).

## 11. ONNX Runtime on NVIDIA (2026-12-16)

- `shared/ort_runtime.py` (new): `cuda_ready()` opens a tiny CUDA session once per process. OCR, MDX separation and their lane choice use it instead of `get_available_providers()`, which lists CUDA even when sessions fall back to the CPU. It also loads the CUDA libraries shipped with PyTorch when no CUDA Toolkit is installed.
- `requirements-onnx-gpu.txt` (new) pins `onnxruntime-gpu==1.26.0` (CUDA 12). 1.28.0+ needs CUDA 13. `setup/bootstrap.ps1 -Extras onnx-gpu` installs it last and re-applies it on later runs, because other packages pull in the CPU `onnxruntime`.
- MDX batch on CUDA is 1 (was 4): same speed, 2.8 GB instead of 9.2 GB VRAM. Measured on 180s clips: separation 35s -> 10s, OCR 23-29s -> 14-16s. Whisper + OmniVoice + MDX + OCR resident together peak at 10.7 GB of 16 GB.

## 12. Sharing the GPU Lane (2026-12-16)

- `PriorityLane`: waiters are served by priority, then `order` (a job's `ticket()`), then arrival. The first waiter of a priority goes ahead of higher priorities after `AGING_SEC` (30s). `hold()` now yields a `LaneSlot`; `yield_to_others()` lends the slot for one turn to another priority.
- OCR on the GPU lends the slot every `OCR_GPU_TURN_SEC` (60s) through a `checkpoint` callback in the OCR thread; FFmpeg waits on its pipe, so the SRT is identical. 10s turns doubled the OCR time in a test.
- OmniVoice functions take `gpu_slot` and hold it only around synthesis requests. `narration_render` keeps 3 batches in flight on the local GPU (1 for remote URLs). The runner allows 2 local OmniVoice jobs; the later one fills GPU gaps.
- MDX separation and Whisper still hold the slot until they finish.

## 13. Early Separation and Stage Timings (2026-12-16)

- `render/background_audio.py` owns 2-stem separation. `separate_early()` runs after Step 1 at `PRIORITY_BACKGROUND`; `ensure_for_render()` is the render entry point. Lock order is `_gate` -> lane -> file lock; taking the lane first deadlocks with a paused early run.
- `PRIORITY_BACKGROUND` never ages and never receives a loan. `PriorityLane.promote()` raises a queued early run once any render needs a separation.
- `.narration/<task>/early-separation.txt` holds the speech-timing digest until a render accepts the track; a changed SRT timing forces a new separation.
- The ECAPA gender sidecar holds `gpu_compute` (5s on GPU, 106s on CPU for 198 voices). WAV extraction stays outside the lanes (5s, while diarization holds `cpu_heavy` for 77s).
- `job_runs.stage_timings` adds `queued_wait_s`, `diarize_wait_s`, `diarize_s`, `separate_early_s`, and per market `translate_s:KR`, `tts_s:KR`, `separate_s:KR`, `render_s:KR`.
