# Branch KB Delta — `feat/phase0-fe-catchup`

- **Branch:** `feat/phase0-fe-catchup`
- **Parent Branch:** `feat/unify-video-list-ui` (inherits `.kb-delta/feat-unify-video-list-ui.md` and its ancestor chain back to `main`)
- **Date:** 2026-12-14
- **Status:** Implemented & verified locally (unmerged, uncommitted)
- **Scope:** Roadmap Phase 0 — expose already-built backend features in the frontend (tasks 0.1 to 0.7)

---

## 1. Summary of Changes

### 0.1 Render capabilities & 3-stem sidecar state
- `RenderQueueTable.tsx` now calls `fetchRenderCapabilities()` on mount (new optional `getAccessToken` prop, wired from `TransVoiceWorkspace.tsx`).
- `cinematic_3stem` option is disabled when `sep3Configured=false`; a data-driven badge `3 lớp: Sẵn sàng (GPU) / Sẵn sàng (CPU) / Chưa chạy / Chưa cài đặt` sits next to the separation select; an amber notice explains the automatic 2-stem fallback (matches `video_renderer` behavior) or CPU slowness when 3-stem is selected.
- `bundledFonts` is still not rendered (no approved UI spec; reserved for roadmap 1.1 font picker).

### 0.2 Quick 10s preview
- New `QuickRenderPreviewModal.tsx`: market picker (TTS-ready markets only), start second (clamped to video duration), MP4 10s / single PNG frame, uses the current render subtitle/aspect/mix config, calls `fetchQuickRenderPreview()` (`POST /api/v1/render/tasks/{task_id}/markets/{market_id}/preview`), revokes object URLs, ignores stale responses.
- Trigger: `Xem nhanh 10s` text button in the render status cell of every row with at least one TTS-ready market (keeps the 3-button row standard intact).

### 0.3 Video speed
- `videoSpeed` select now offers `0.95, 0.97, 0.98, 1.00, 1.02, 1.03, 1.05, 1.07, 1.08, 1.10x` (backend clamp `0.95..1.10`); a saved off-grid value is kept as an extra option.

### 0.4 TTS acoustic QC surfaced per cue
- `tts_qc.summarize_qc_outcome()` builds a JSON record: `status` (`ok` / `recovered` / `flagged`), `reason`, `finalReason`, `retried`, `deess`, `maxInternalSilenceMs`, `highBandRatio`, `medianF0Hz`, `speakerSimilarity`.
- `tts_engines.synthesize_omnivoice_batch_pcm` / `synthesize_omnivoice_cue_pcm` accept optional `qc_sink: dict[cue_index, record]` (the batch fallback path forwards it).
- `narration.render()` (OmniVoice path) stores each record next to the cue cache (`<cache_key>.qc.json`, so cached cues keep their QC on resume) and writes `<cue_cache_dir>/qc_report.json` (non-OK cues only + counts, keyed by split-cue `start`/`end`). Non-OmniVoice renders delete any stale report.
- `GET /api/v1/tts/{task_id}/{market_id}` (non-active states) attaches `line.qc` (most severe record whose start is inside the line) and `draft.qcSummary {checked, recovered, flagged}`. QC data is never written into `Narration.draft`; `Line` on save ignores the extra key.
- `NarrationPanel.tsx`: new filter tab `Kiểm tra chất lượng (N)` (only when N > 0) and a per-cue message (rose for still-flagged, emerald for auto-recovered).

### 0.5 Real SRT source engine (OCR fallback)
- New nullable column `dub_tasks.srt_source_engine` (`faster_whisper` | `groq` | `hardsub_ocr` | `hybrid_ocr` | `ocr_fallback_asr`):
  - ORM `DubTask.srt_source_engine`; Alembic `0024_dub_tasks_srt_source_engine`; local SQLite DDL + idempotent `_LOCAL_ADDED_COLUMNS` (`PRAGMA table_info` + `ALTER TABLE ADD COLUMN`) in `local_db.init_sqlite_schema` for existing `.nozvi_local.db` files.
  - `srt_stage.resolve_srt_source_engine()` sets it in the `uploading_output` fenced update (OCR requested but unavailable/0 cues, or hybrid without merge -> `ocr_fallback_asr`).
- `DubTaskResponse` now serializes `asrProvider` and `srtSourceEngine`; SSE `task_update` carries `srtSourceEngine`; FE `applyTransVoiceSseEvent` merges it.
- `VideoListShared.getSrtSourceEngineBadge()`; badge after `Đã có SRT` in `BatchQueueTable.tsx`; `SrtCompareModal.tsx` header badge `SRT gốc: ...` plus amber warning when `ocr_fallback_asr`.
- Tasks created before this change have `srtSourceEngine=null` and show no engine badge.

### 0.6 Local data folder scan
- `POST /api/v1/transvoice/local-data/scan`: forces `local_data_scanner.reconcile_local_data_for_user(force=True)` and returns `{scannedAt, totalFolders, folders[]}` (max 500, newest first) with `folderName, fileName, fileSize, hasSourceVideo, hasOriginalSrt, translatedMarkets, narrationMarkets, renderedMarkets, modifiedAt` — no absolute paths.
- FE: `services/localDataApi.ts`, `LocalDataScanCard.tsx` (full-width row under the Drive / upload cards), wired via `IntakeSourceCards` -> `BatchIntakePanel` -> `TransVoiceWorkspace.handleScanLocalData` (refreshes batches after scan).
- UI copy uses `folder` / `file` (required by `tests/client/phase3SecurityAudit.test.js`).

---

## 2. Verification Results
- `npm run build` (`tsc --noEmit && vite build`): **PASSED**.
- `npm test`: **56 / 56 PASSED** (incl. `uiCopyGuardrail.test.js`, `phase3SecurityAudit.test.js`).
- `pytest backend/tests/test_fe_catchup_backend.py`: **5 / 5 PASSED** (QC summary, QC report roundtrip + line mapping, SRT engine resolver, SQLite additive column migration, scan endpoint payload).
- Full `pytest backend/tests` (with `pytest-asyncio`, `asyncio_mode=auto`): **40 failed / 240 passed both before and after** this change — identical failing set, all pre-existing (not caused by this branch).

## 3. Known Debt / Findings
- `.gitignore` line `models/` also ignores `backend/app/models/job_run.py`, so that file is not in git; a fresh clone fails to import `backend.app.models.job_run`. Needs a `!backend/app/models/` exception (or anchoring `/models/`).
- Project `.venv` lacks `pytest-asyncio`; without it ~80 async backend tests fail at collection-run time.
- 40 pre-existing backend test failures on the parent branch (see section 2).

---

## 4. Master KB Pages to Sync Upon Merge to `main`
- `State` (Phase 0 FE catch-up complete; new test file; debt items above)
- `Frontend Architecture / UI Spec` (`QuickRenderPreviewModal`, `LocalDataScanCard`, 3-stem status badge, `videoSpeed` grid, NarrationPanel QC tab, SRT engine badges)
- `API Specification` (`POST /api/v1/transvoice/local-data/scan`; `asrProvider` / `srtSourceEngine` on task responses and SSE; `line.qc` + `draft.qcSummary` on `GET /api/v1/tts/{task_id}/{market_id}`)
- `Data Model` (`dub_tasks.srt_source_engine`, Alembic `0024`, SQLite additive-column mechanism; `qc_report.json` / `<key>.qc.json` cache sidecars)
