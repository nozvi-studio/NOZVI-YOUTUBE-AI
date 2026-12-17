# KB Delta: `feat/local-data-scan-isolation`

- **Branch:** `feat/local-data-scan-isolation`
- **Parent Branch:** `feat/bundled-ffmpeg-render-check` (inherits `.kb-delta/feat-bundled-ffmpeg-render-check.md` and ancestor deltas back to `main`)
- **Status:** Implemented & verified locally (unmerged)
- **Target Notion Master KB Pages (on merge into `main`):**
  - `State`
  - `Database Schema`
  - `API Endpoints & Contracts`
  - `Worker & Media Pipeline`
  - `Decision Log (ADR)`

---

## 1. Summary of Changes

### A. Local `MEDIA_DATA_DIR` (`/data`) Scanner & Idempotent Reconciler
- Added `backend/app/services/local_data_scanner.py`:
  - `scan_local_data_folders(data_dir, known_market_codes)`: uses `os.scandir()` (non-symlink) to discover video subfolders under `MEDIA_DATA_DIR`, skipping dot-directories (`.narration`, `.models`, `.translation-cache`, `.voices`, `.worker-machine-id`) and `.tmp` files.
  - Detects source video (`<stem><ext>`, distinct from rendered `<stem>.<MARKET>.mp4`), Step 1 `<stem>.srt`, Step 2 `<stem>.<MARKET>.srt`, Step 3 `<stem>.<MARKET>.mp3`, and Step 4 `<stem>.<MARKET>.mp4`.
  - `reconcile_local_data_for_user(user_id)`: idempotently imports/updates local video folders into `DubBatch`, `DubTask`, `Narration(state="ready")`, and `RenderJob(state="ready")` in an isolated DB session (safe under SSE read-session rollback) with a 3-second TTL cache.
  - `is_task_visible_on_local_machine(task, local_folders, local_volume)`: returns `True` only when the task's folder exists in local `MEDIA_DATA_DIR` or the task is an active in-flight job belonging to the current machine's `volume`.

### B. Local Machine Visibility Filtering & Multi-Machine Volume Isolation
- Database Schema Delta (`backend/alembic/versions/0020_local_volume_scoping.py`):
  - Added nullable `volume TEXT` column to `public.dub_tasks` and `public.render_jobs` (matching `public.narrations.volume`).
- `backend/app/services/transvoice_service.py`:
  - `load_user_batches()` reconciles local `MEDIA_DATA_DIR` and filters batches/tasks to those visible on the current machine (hiding remote-only tasks without deleting them from PostgreSQL).
  - `create_drive_batch()`, `init_local_upload_batch()`, and `retry_task()` stamp `DubTask.volume = speaker_review.volume_id(create=True)`.
- `backend/app/api/v1/endpoints/narration.py`:
  - `GET /api/v1/tts/states` filters states to locally visible tasks.
  - `GET /api/v1/tts/{task_id}/{market_id}/audio` falls back to `narration.export_path(task, market)` (`data/<folder>/<stem>.<MARKET>.mp3`) when internal `.narration` MP3 is absent, and skips fingerprint validation when `draft` has no `"fingerprint"` (imported MP3).
- `backend/app/api/v1/endpoints/render.py` & `backend/app/services/video_renderer.py`:
  - `GET /api/v1/render/jobs` filters jobs to locally visible tasks.
  - `enqueue_render_job()` stamps `RenderJob.volume`; `process_next()` and `reclaim_expired_leases()` scope claims to `volume IS NULL OR volume == local_volume`.
  - Fixed `resolve_dubbed_audio_path()` null guard on `export_path`.
- `backend/app/worker/queue.py`:
  - `claim_next_task()` and `reclaim_expired_leases()` scope Step 1 claims/reclaims to `volume IS NULL OR volume == local_volume`.
- `backend/app/services/speaker_review.py`:
  - `volume_id(create=True)` falls back cleanly from `os.link()` to `Path.replace()` when hardlinks are restricted by OS policy.

---

## 2. Verification Results
- Backend pytest: 79/79 passed (`test_local_data_scanner.py`, `test_worker_benchmark.py`, `test_video_render.py`, `test_speaker_narration.py`, `test_phase3_worker_queue.py`, `test_phase3_media_pipeline.py`).

---

## 3. Tentative Branch Decisions (Promote to ADR on Merge)
- **Local `/data` Source of Truth for Video Visibility:** On multi-machine deployments sharing Supabase PostgreSQL, each machine displays only videos present in its local `MEDIA_DATA_DIR` (plus active jobs on its own `volume`), while auto-importing folders copied into `MEDIA_DATA_DIR` and isolating Step 1/3/4 worker claims by `volume`.
