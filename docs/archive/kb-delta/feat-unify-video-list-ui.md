# Branch KB Delta — `feat/unify-video-list-ui`

- **Branch:** `feat/unify-video-list-ui`
- **Parent Branch:** `feat/universal-pipeline-speed` (inherits `.kb-delta/feat-universal-pipeline-speed.md` and ancestor chain back to `main`)
- **Date:** 2026-12-13
- **Status:** Implemented & verified locally (unmerged)

---

## 1. Summary of Changes

1. Unified the video list UI, column sizing, status presentation, and row action controls across all 4 TransVoice Pipeline stages (`/srt`, `/translate`, `/tts`, `/render`) using Option A (consistent 3-button row layout: `[Chạy / Hủy]`, `[Xem chi tiết]`, `[Xóa]`).
2. Upgraded `Xem chi tiết` (`SrtCompareModal`) with both full assigned-market tabs (with per-market live statuses & direct click from queue rows) and simultaneous side-by-side multi-market SRT comparison (`So sánh song song`).

### Frontend Architecture & UI Consistency
- **`src/client/components/workspace/transvoice/uiTokens.ts`**:
  - Added fixed 5-column table width constants (`VIDEO_TABLE_CLASS`, `VIDEO_TABLE_COLS`: `22% / 16% / 16% / 24% / 22%`), uniform action button min-widths (`BTN_ACTION_RUN`, `BTN_ACTION_DETAIL`, `BTN_ACTION_DELETE`), unified progress bar track (`PROGRESS_TRACK`: `bg-elevated`), unified error typography (`ERROR_TEXT_SM`: `text-rose-700`), and `EMPTY_STATE_CARD`.
- **`src/client/components/workspace/transvoice/VideoListShared.tsx`** (new):
  - Extracted shared components and helpers: `VideoTableColGroup`, `VideoTableHeader`, `VideoListToolbar`, `VideoInfoCell` (with inline rename support for `/srt`), `VideoSourceCell`, `PipelineStepsCell` (uniform 3 checkboxes `SRT`/`Dịch`/`TTS` + always-visible `MarketCheckboxGroup`), `MarketProgressRow`, `RowActionGroup`, `sortTasksNewestFirst`, `matchesMarketFilter`, `computeNextPipelineSteps`, and unified status badge resolvers (`getUnifiedTranslateStatusBadge`, `getUnifiedTtsStatusBadge`, `getUnifiedRenderStatusBadge`).
- **Refactored all 4 queue tables** (`BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `RenderQueueTable.tsx`):
  - Identical `table-fixed` `<colgroup>` sizing, `align-middle`, `createdAt DESC` sorting (fixing unsorted `/render`), multi-market filter matching (fixing single-market-only filter bug on `/translate` and `/tts`), unified status/progress tokens (eliminating hardcoded `bg-slate-200` and `red-*` drift), direct market-row clicks opening the targeted market, and consistent 3-button row actions (`[Chạy / Hủy]`, `[Xem chi tiết]`, `[Xóa]` + `ConfirmModal`).
- **Detail Modals (`SrtCompareModal.tsx`, `RenderPreviewModal.tsx`)**:
  - Added `Tải phụ đề SRT` download action inside `SrtCompareModal` (used by both `/srt` and `/translate`).
  - Upgraded `SrtCompareModal` with BOTH:
    - **All-market Tab mode (`Từng thị trường`):** displays tabs for every assigned `target_market_ids` (plus any extra translated `.CODE.srt` on disk) with per-market status dots (`completed`/`translating`/`queued`/`failed`/`idle`), direct market click from `/srt` & `/translate` `MarketProgressRow`, and automatic refresh when another market finishes translating.
    - **Parallel multi-market comparison mode (`So sánh song song`):** side-by-side table with sticky left `# / Thời gian` and `SRT trước dịch (Gốc)` columns (`z-30`/`z-20`/`z-10`), per-market toggle chips, per-column budget indicator + quick `Tải SRT` button, and cross-market search & over-budget filtering.
  - Added multi-market switcher tabs inside `RenderPreviewModal` so users can inspect and download all rendered market outputs from `Xem chi tiết`.
- **Workspace & API Clients (`TransVoiceWorkspace.tsx`, `transVoiceApi.ts`, `renderApi.ts`)**:
  - Wired `onOpenSrtCompare(task, marketCode)`, `compareViewMode` (`single` | `parallel`), `allMarkets` query param, `onDeleteTask`, and `onCancelTranslate` / `onCancelTts` / `onCancelRender` uniformly across all 4 steps.
- **Vite Dev & Preview Server (`vite.config.ts`)**:
  - Configured `server.host: true`, explicit `server.allowedHosts: ["yt.nozvi.com"]` and `preview.allowedHosts: ["yt.nozvi.com"]`, and `server.proxy["/api"].xfwd: true` so the Vite server accepts reverse-proxy traffic for `yt.nozvi.com` while preserving DNS-rebinding protection.
- **Windows One-Click Local Launcher (`start-nozvi.bat`)**:
  - Added root batch launcher (`CRLF`, UTF-8 no BOM, zero emoji) with preflight checks (`.venv`, `node_modules`, `npm.cmd`, `.env`), port/process duplicate guards (`8000`, `5173`, `8880`, `8882`, `backend.app.worker`), `--check` dry-run mode, and separate titled CMD windows for Backend API, Media Worker, OmniVoice Server (`--preload` when installed), optional Audio 3-Stem Sidecar (when `AUDIO_SEP3_API_URL` is configured in `.env`), and Frontend Vite.

### Backend Multi-Market SRT Compare & Idempotent Cooperative Cancellation
- **`GET /api/v1/transvoice/tasks/{task_id}/srt-compare?marketCode=...&allMarkets=true`** (`backend/app/schemas/transvoice.py`, `backend/app/services/srt_translator.py`, `backend/app/api/v1/endpoints/transvoice.py`):
  - Backward-compatible schema extensions: `CueMarketTranslation`, `SrtCompareCueResponse.translations_by_market`, and per-market status metadata on `AvailableTranslationItem` (`market_id`, `has_translated_srt`, `translate_status`, `translate_progress_pct`, `error_message`).
  - `build_task_srt_compare` returns the ordered union of `task.target_market_ids` (including shared/admin markets via `or_(Market.user_id == task.user_id, Market.id.in_(assigned_uuids))`) and on-disk translated files, and populates `translations_by_market` when `include_all_markets=True`.
- **`POST /api/v1/transvoice/tasks/{task_id}/translate/cancel`** (`backend/app/api/v1/endpoints/transvoice.py`, `get_local_db`): signals `srt_translator.request_pause_translation`, resets active `queued`/`translating` market entries to `idle`, recomputes aggregate translation state, emits SSE `task_update`, and returns `200 OK` idempotently.
- **`POST /api/v1/tts/{task_id}/cancel`** (`backend/app/api/v1/endpoints/narration.py`, `get_local_db`): increments `Narration.version` (cooperative version fencing for `media-worker`), clears lease locks, preserves reviewed drafts/progress as `review` (or removes empty `preparing` rows back to `new`), emits SSE `narration_update`, and returns `200 OK` idempotently.
- **`POST /api/v1/render/tasks/{task_id}/cancel`** (`backend/app/api/v1/endpoints/render.py`, `get_local_db` + `local_db.with_for_update_safe`) + pre-mixing cooperative liveness check in `backend/app/services/video_renderer.py`: deletes active `queued`/`separating`/`mixing` `RenderJob` rows, emits SSE `render_update(state="deleted")`, and returns `200 OK` idempotently.

---

## 2. Verification Results
- `npm run build` (`tsc --noEmit && vite build`): **PASSED** (0 TS errors, production bundle built cleanly).
- `npm test`: **56 / 56 PASSED** (including `uiCopyGuardrail.test.js`, `phase3SecurityAudit.test.js`, `authWorkflow.test.js`, `roadmapV15Refactor.test.js`, `phase3VpsReadiness.test.js`).
- `pytest backend/tests/test_stage_cancel_endpoints.py backend/tests/test_translation_step2.py`: **9 / 9 PASSED**.

---

## 3. Master KB Pages to Sync Upon Merge to `main`
- `State` (UI unification readiness + multi-market parallel SRT compare + 3 new cancel endpoints + backend test file)
- `Frontend Architecture / UI Spec` (shared `VideoListShared.tsx`, 5-column fixed table spec, 3-button row standard, `SrtCompareModal` single & parallel modes)
- `API Specification` (`GET /api/v1/transvoice/tasks/{task_id}/srt-compare?allMarkets=true`, `POST /api/v1/transvoice/tasks/{task_id}/translate/cancel`, `POST /api/v1/tts/{task_id}/cancel`, `POST /api/v1/render/tasks/{task_id}/cancel`)
