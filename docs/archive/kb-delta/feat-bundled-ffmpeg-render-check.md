# KB Delta: `feat/bundled-ffmpeg-render-check`

- **Branch:** `feat/bundled-ffmpeg-render-check`
- **Parent Branch:** `nhut-branch` (inherits `.kb-delta/nhut-branch.md` and its ancestor deltas through `.kb-delta/feat-omnivoice-tts-cloning.md`)
- **Status:** Implemented & verified locally (unmerged)
- **Target Notion Master KB Pages (on merge into `main`):**
  - `State`
  - `API Endpoints & Contracts`
  - `Database Schema`
  - `Worker & Media Pipeline`
  - `Decision Log (ADR)`

---

## 1. Summary of Changes

### A. Project-Local `ffmpeg` & `ffprobe` Resolution (`tools/ffmpeg/`)
- Added `tools/ffmpeg/README.md` and updated `.gitignore` to ignore heavy binaries (`tools/ffmpeg/*.exe`, `tools/ffmpeg/ffmpeg`, `tools/ffmpeg/ffprobe`, `*.zip`, `*.dll`).
- Added `scripts/setup_ffmpeg.py`:
  - Default mode copies `ffmpeg`/`ffprobe` from host `PATH` into `tools/ffmpeg/`.
  - `--download` mode (Windows) downloads `gyan.dev` `ffmpeg-release-essentials.zip`, verifies SHA-256 against `.sha256`, and safely extracts only `ffmpeg.exe` and `ffprobe.exe` into `tools/ffmpeg/`.
- Added `backend/app/core/ffmpeg_bin.py`:
  - `resolve_ffmpeg_bin()`, `resolve_ffprobe_bin()`, `get_ffmpeg_source()`, `get_ffprobe_source()`.
  - Deterministic lookup priority: explicit `FFMPEG_PATH`/`FFPROBE_PATH` -> `tools/ffmpeg/` -> OS `PATH` fallback.
- Wired all 15 backend subprocess call sites (`endpoints/narration.py`, `media_processor.py`, `services/narration.py`, `speaker_review.py`, `tts_engines.py`, `video_renderer.py`, `vocal_separator.py`, `voice_roles.py`, `worker/benchmark.py`) to use `resolve_ffmpeg_bin()` / `resolve_ffprobe_bin()`.
- Added `FFMPEG_DIR`, `FFMPEG_PATH`, `FFPROBE_PATH` to `backend/app/core/config.py` and documented in `.env.example`.

### B. Multi-Encoder Render Benchmark & Per-Machine Auto-Apply
- Expanded shared H.264 encoder registry in `backend/app/services/video_renderer.py` and `config.py` (`ALLOWED_RENDER_VIDEO_ENCODERS` now includes `amf`):
  - `h264_nvenc`: `-preset p4 -rc vbr -cq 22 -b:v 0 -pix_fmt yuv420p`
  - `h264_qsv`: `-preset veryfast -global_quality 22 -pix_fmt nv12`
  - `h264_amf`: `-quality balanced -rc qvbr -qvbr_quality_level 22 -pix_fmt yuv420p`
  - `libx264`: `-preset veryfast -crf 20 -pix_fmt yuv420p`
- Upgraded `backend/app/worker/benchmark.py`:
  - Probes all 4 candidate encoders (`h264_nvenc`, `h264_qsv`, `h264_amf`, `libx264`) and runs 1-stream 1080p subtitle burn-in timing (2 runs) on every working encoder to compare actual throughput side-by-side.
  - Selects the fastest working encoder (`recommendedRender`), reuses its level-1 timing, and scales concurrency `2..4` with that encoder.
  - Publishes `ffmpegSource`, `renderEncoders`, and `recommendedRender` in `WorkerMachine.result`.
- Database Schema Delta (`backend/alembic/versions/0019_worker_machine_render_encoder.py`):
  - Added nullable `render_encoder VARCHAR(32)` column to `public.worker_machines`.
- API Delta (`backend/app/api/v1/endpoints/machine.py`):
  - `GET /api/v1/machine` now includes `"renderEncoder"`.
  - Added `PATCH /api/v1/machine/render-config` (`{ "encoder": "auto" | "h264_nvenc" | "h264_qsv" | "h264_amf" | "libx264" | null }`).
- Worker & Step 4 Wiring (`backend/app/worker/machine.py`, `backend/app/worker/runner.py`, `backend/app/services/video_renderer.py`):
  - On successful benchmark completion, auto-applies `recommendedRender.encoder` to `WorkerMachine.render_encoder` if unset or `"auto"`.
  - Fixed pre-existing `runner.py` bug querying `WorkerMachine.machine_id == machine.machine_id` (changed to `machine.identity`).
  - `runner.py` passes `preferred_encoder=machine.render_encoder` into `video_renderer.process_next()` -> `_run_ffmpeg_remux()` -> `detect_video_encoder(preferred_encoder)`.
  - Step 4 encoder resolution priority: `RENDER_VIDEO_ENCODER` env override -> `WorkerMachine.render_encoder` -> auto-probe -> runtime `libx264` fallback.
- Frontend UI (`src/client/components/workspace/MachineSettings.tsx`):
  - Displays live encoder probe progress, `"So sánh bộ mã hóa xuất video"` comparison list with speed/time/RAM and `Nhanh nhất` highlight, and 1-click `"Áp dụng"` / `"Đang áp dụng"` button per available encoder.

---

## 2. Verification Results
- `python scripts/setup_ffmpeg.py`: Copied `ffmpeg.exe` and `ffprobe.exe` into `tools/ffmpeg/`.
- Backend pytest: 72/72 passed (`test_worker_benchmark.py`, `test_video_render.py`, `test_phase3_media_pipeline.py`, `test_speaker_narration.py`).
- Frontend build: `npm run build` passed (0 TypeScript/Vite errors).
- Frontend & guardrail tests: `npm test` passed 56/56 (including `uiCopyGuardrail.test.js` and Zero Emoji enforcement).

---

## 3. Tentative Branch Decisions (Promote to ADR on Merge)
- **Project-Local FFmpeg Packaging:** Store `ffmpeg`/`ffprobe` in git-ignored `tools/ffmpeg/` populated via `scripts/setup_ffmpeg.py` (copy from PATH or SHA-256 verified Windows download) with resolution priority `env -> project -> PATH`, keeping git lightweight while eliminating host PATH drift.
- **Per-Machine Render Encoder Selection:** Persist `render_encoder` as a dedicated column on `public.worker_machines` (separate from ephemeral `result` JSONB) and select the winner via real 1080p burn-in throughput comparison rather than fixed hardware priority.
