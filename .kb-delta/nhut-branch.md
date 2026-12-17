# Branch KB Delta: `nhut-branch`

- **Branch:** `nhut-branch`
- **Merged / Inherited Parent Delta:** `.kb-delta/feat-faster-whisper-asr.md` (merged `feat/faster-whisper-asr` @ `0103202` onto `nhut-branch` @ `42b7f24`)
- **Status:** Local merge & verification in progress (not yet merged to `main`)

---

## Summary of Delta (Additive on top of `feat/faster-whisper-asr`)

Merged `feat/faster-whisper-asr` (Phase 3 Batch SRT Studio + Drive OAuth Option B + TUS upload + `faster-whisper` local ASR + overlapped concurrent AI SRT proofreader) into `nhut-branch`, removing all superseded prototype Redis/`arq` files and porting the **System Monitoring & Activity Logs** feature onto Phase 3 `DubTask` / `DubTaskChunk`.

---

## Affected Master KB Domain Sub-pages (For Post-Merge Sync)

### 1. Database Schema (`public.transvoice_event_logs`)
- Added Alembic migration `backend/alembic/versions/0003_create_transvoice_event_logs.py` (`down_revision = "0002_phase3_transvoice"`).
- Added ORM model `TransvoiceEventLog` in `backend/app/models/transvoice.py` (exported in `backend/app/models/__init__.py`):
  - Columns: `id` (UUID PK), `task_id` (UUID nullable FK -> `public.dub_tasks.id ON DELETE SET NULL`), `actor_id` (UUID nullable FK -> `public.profiles.id ON DELETE SET NULL`), `level` (`info|warning|error|success`), `event_type`, `message`, `metadata` (JSONB), `created_at`.
  - RLS enabled + `REVOKE ALL ON public.transvoice_event_logs FROM public, anon, authenticated` (backend-only access).

### 2. API & Worker (`TransVoice Monitoring & Logs`)
- Added `backend/app/services/monitoring_service.py`:
  - Thread-safe `collect_system_resources()` using `threading.Lock` + TTL cache (2s host metrics, 15s workspace + `data/` bytes) with optional `psutil>=6.0.0` (added to `backend/requirements.txt`).
  - Cross-process live telemetry (`MEDIA_WORKSPACE_DIR/.telemetry/{task_id}.json`, 25s freshness TTL) recording real upload speed/bytes/ETA (`tus_uploads.py`), Google Drive download speed/bytes/ETA (`srt_stage.py`), and SRT chunk throughput (`srt_stage.py`), with automatic cleanup in `runner.py`, `tus_uploads.py`, and `transvoice_service.py`.
  - `extract_active_job_metrics()` mapping active Phase 3 `DubTask` + `DubTaskChunk` + live telemetry to `MonitoringActiveJob`.
- Added `backend/app/services/transvoice_logs.py`:
  - `record_event_log()` and savepoint-protected `safe_record_event_log()` wired into `transvoice_service.py` (batch create, upload init, cancel, retry) and `worker/runner.py` (task completed, requeued, failed).
- Added endpoints in `backend/app/api/v1/endpoints/transvoice.py`:
  - `GET /api/v1/transvoice/logs` (paginated, filterable by `level`, `videoId`, `search`, RBAC-scoped: `admin` sees all, `member` sees own).
  - `GET /api/v1/transvoice/monitoring` (host CPU/RAM/Disk/Workspace + active `DubTask` summary/list, offloaded via `asyncio.to_thread`, RBAC-scoped).

### 3. Frontend Architecture
- Extended `src/client/types/transvoice.ts` and `src/client/services/transVoiceApi.ts` with `fetchTransvoiceLogs` and `fetchTransvoiceMonitoring` (eliminating the Windows case-insensitive `transvoiceApi.ts` vs `transVoiceApi.ts` collision).
- Ported `src/client/components/layout/GlobalMonitoringBar.tsx` and mounted it inside `src/client/components/layout/DashboardLayout.tsx`.
- Replaced stub `src/client/components/workspace/SystemLogsWorkspace.tsx` with the live paginated/filterable logs view.

### 4. Local Per-Video `data/` Storage (No Destination Folder Selection)
- Removed Google Drive destination folder selection (`Chọn folder đích`) from both Frontend (`BatchIntakePanel.tsx`, `StagedVideoList.tsx`, `BatchQueueTable.tsx`, `TransVoiceWorkspace.tsx`) and Backend request validation (`backend/app/schemas/transvoice.py`).
- Added `MEDIA_DATA_DIR` config setting in `backend/app/core/config.py` (default `./data`, gitignored via `data/` in `.gitignore`, overridable in `.env`).
- Added Windows-reserved-name & path-traversal-safe helpers (`sanitize_output_basename`, `sanitize_video_extension`, `resolve_video_data_dir`, `resolve_video_file_path`, `resolve_srt_file_path`) in `backend/app/services/media_processor.py`.
- Both Google Drive source videos and local TUS uploads are stored together with their generated `.srt` files inside `data/<video-name>/` (`<video-name><ext>` + `<video-name>.srt`). Source videos are retained inside `data/<video-name>/` while temporary audio segments in `MEDIA_WORKSPACE_DIR/tasks/<task_id>/` are cleaned up after completion.
- Local uploads no longer require an active Google Drive OAuth connection (`init_local_upload_batch`); Google Drive OAuth remains used for picking and downloading source videos.
- Added authenticated ownership-checked endpoint `GET /api/v1/transvoice/tasks/{task_id}/srt` and UI button `Tải phụ đề SRT` in `BatchQueueTable.tsx`.

### 5. Unified Single Video List, CRUD, Filter & Vietnamese Font Fix
- Fixed Vietnamese font fallback on `font-serif` headings (`Giám sát hệ thống`, `Nhật ký`, `ConfirmModal`) by mapping `fontFamily.serif` to `Plus Jakarta Sans` / `Inter` in `tailwind.config.js` and switching `GlobalMonitoringBar.tsx` heading to `font-display`.
- Added Backend task CRUD endpoints:
  - `PATCH /api/v1/transvoice/tasks/{task_id}` (`update_task`): renames non-running task and safely renames `data/<old>/` folder & `<old>.<ext>` / `<old>.srt` files on disk.
  - `DELETE /api/v1/transvoice/tasks/{task_id}` (`delete_task`): deletes non-running task, cleans up scratch and unshared `data/<video-name>/` folder, and removes empty parent `DubBatch` to satisfy `ck_dub_batches_total_files`.
- Unified Step 1 UI into a single flat video list in `BatchQueueTable.tsx` (merging staged draft items and persisted DB tasks) with search, status filter pills (`Tất cả`, `Chuẩn bị gửi`, `Đang xử lý`, `Hoàn thành`, `Lỗi`, `Đã hủy`), source filter (`Google Drive` / `Tải từ máy`), inline rename, `ConfirmModal`-protected delete, and a `Tách lại SRT` action on `completed` rows (re-queuing via `POST /tasks/{task_id}/retry` while reusing the local video in `data/<video-name>/`).
- Derived displayed `data/<video-name>` folder strictly via `sanitizeLocalFolderName(fileName)` in `transvoiceLabels.ts` (eliminating legacy Drive ID display on older rows) and enabled retry for local upload tasks.

### 6. Transfer Throughput & Polling Tuning
- Added parallel HTTP `Range` download (`_download_drive_file_parallel_ranges`) in `backend/app/services/drive_client.py` controlled by `DRIVE_DOWNLOAD_PARALLEL_STREAMS` (default `4`, range `1..8`, active for files `>= 50 MiB` with automatic single-stream fallback and atomic `.part` -> `os.replace`).
- Increased TUS chunk size (`TUS_CHUNK_SIZE_BYTES`) from `16 MiB` to `32 MiB` in `src/client/utils/transvoiceLabels.ts`.
- Adjusted `GlobalMonitoringBar.tsx` polling interval to `10s` (`10000 ms`).

### 7. ASR Anti-Repeat, Deterministic Cleanup & Two-Pass Global Glossary AI Proofread
- `backend/app/services/asr_provider.py`: Added `repetition_penalty=1.1`, `no_repeat_ngram_size=3`, default Simplified Chinese punctuation prompt when `FASTER_WHISPER_INITIAL_PROMPT` is unset and `language == "zh"`, and tighter pause/sentence-end splitting (`>= 0.35s` when `>= 6` chars).
- `backend/app/services/media_processor.py`: Added deterministic Whisper silence/outro hallucination filter (`is_whisper_hallucination`), within-cue verbatim phrase loop collapsing (`collapse_verbatim_phrase_loops`), and near-duplicate consecutive cue deduplication (`gap <= 1200ms`) inside `render_srt_from_chunks`.
- `backend/app/services/srt_proofreader.py`: Upgraded `GroqSrtProofreader` to 2-pass full-video proofreading — Pass 1 extracts a canonical Global Glossary (`extract_global_glossary`) for consistent proper nouns across the entire video; Pass 2 proofreads with glossary, supports multi-speaker cue splitting (`||` with proportional timestamp interpolation) and garbage cue deletion (`""`), parses Groq `Please try again in ...` delays, enforces shared `_cooldown_until` pacing, and fails fast via Circuit Breaker (`wait > 60s` or `>= 3` consecutive 429 failures) so tasks never hang.
- `backend/app/worker/stages/srt_stage.py`: Persists `DubTaskChunk` and emits SSE progress immediately after ASR (unblocked by proofreading), runs full-video 2-pass `proofread_srt_text` under a 300s timeout cap before atomic `.srt` write, and logs quota/timeout warnings to `transvoice_event_logs`.

### 8. Verification & Test Suite
- Updated impacted Phase 3 backend/frontend tests and added coverage in `backend/tests/test_monitoring_and_logs.py` for local `data/` sanitization, SRT download, `PATCH` rename, and `DELETE` task/batch cleanup.
- **Clean Frontend URL Routing & Settings Workspace (`/settings`):**
  - Added History API SPA router (`src/client/utils/router.ts`) mapping `/research`, `/srt`, `/translate`, `/tts`, `/render`, `/markets`, `/logs`, and `/settings` with browser Back/Forward (`popstate`) support and backwards-compatible Google Drive OAuth callback handling (`/?workspace=transvoice&drive_connected=1` -> `/srt`).
  - Added `Cài đặt` (`/settings`, `src/client/components/workspace/SettingsWorkspace.tsx`) under `Sidebar` -> `Cấu hình & Giám sát` for account overview, Google Drive connection (`DriveConnectionBar`), configurable `GlobalMonitoringBar` polling interval (`5s`/`10s`/`15s`/`30s`), and default target market preference (`src/client/utils/userSettings.ts`).
- **Target Markets CRUD (`/markets` & `/api/v1/markets`):**
  - Added DB table `public.markets` (`backend/alembic/versions/0004_create_markets_table.py`, `backend/app/models/market.py`) with per-user unique market code (`uq_markets_user_code`), speaking rate check (`0.5..2.0`), RLS + `REVOKE ALL`.
  - Added `GET /api/v1/markets`, `POST /api/v1/markets`, `PATCH /api/v1/markets/{market_id}`, `DELETE /api/v1/markets/{market_id}` (`backend/app/api/v1/endpoints/markets.py`, `backend/app/services/market_service.py`, `backend/app/schemas/market.py`).
  - Replaced `MarketsWorkspace.tsx` stub with full Vietnamese CRUD UI (search, status filter, create/edit modal for translation style, glossary notes, TTS provider/voice/rate, quick links to `/translate` & `/tts`, and `ConfirmModal`-protected delete).
  - Wired active target market selector into `TransVoiceWorkspace.tsx` Step 2 (`/translate`) and Step 3 (`/tts`).
- **Google Drive Link Scanner & Per-Video Pipeline Step Selection (`SRT` / `Dịch` / `TTS`):**
  - Upgraded Google Drive OAuth scopes to `drive.file` + `drive.readonly` (`backend/app/services/drive_client.py`, `backend/app/api/v1/endpoints/drive.py`), exposing `hasReadScope` on `GET /api/v1/drive/status` and prompting existing users to reconnect once when missing read scope.
  - Added `POST /api/v1/drive/scan-link` supporting direct Google Drive folder links (non-recursive video listing via `files.list` with `supportsAllDrives=true`, `includeItemsFromAllDrives=true`, `corpora=allDrives`, pagination up to 200 videos) and single video file links, with strict hostname + ID regex validation.
  - Added DB migration `0005_dub_task_pipeline_steps` (`pipeline_steps JSONB NOT NULL DEFAULT '["srt"]'` and `target_market_id UUID NULL REFERENCES public.markets(id) ON DELETE SET NULL` on `public.dub_tasks`), persisted on `POST /batches/drive`, `POST /batches/upload/init`, and editable via `PATCH /tasks/{task_id}`.
  - Added Drive link input + `Quét video` button inside `IntakeSourceCards.tsx` / `BatchIntakePanel.tsx`, staging scanned videos directly into `BatchQueueTable.tsx` with per-row checkboxes (`SRT`, `Dịch`, `TTS`), bulk quick-apply buttons for staged items, and an inline target Market selector when `Dịch` or `TTS` is checked.
- **System Logs UX & Requester Attribution (`/logs` & `GET /api/v1/transvoice/logs`):**
  - Updated `GET /api/v1/transvoice/logs` (`backend/app/api/v1/endpoints/transvoice.py`) to `outerjoin(Profile)` on `coalesce(actor_id, task.user_id)`, returning `actorEmail` and `actorName` and expanding search across message, video title, actor email, and actor full name.
  - Upgraded `SystemLogsWorkspace.tsx` with a `Người dùng` column, locked column widths (`table-fixed` + `<colgroup>` + single-line `truncate`), and WCAG-accessible expandable detail sub-rows (`aria-expanded`, `aria-controls`) displaying full untruncated message, requester details, full timestamp, event type, video title, and formatted JSON metadata.
- **Translate Video List (`/translate`) & Uniform 20-Item Pagination:**
  - Added reusable `PaginationBar.tsx` (`DEFAULT_LIST_PAGE_SIZE = 20`) and wired 20-item pagination across `BatchQueueTable.tsx` (`/srt`), `TranslateQueueTable.tsx` (`/translate`), and `MarketsWorkspace.tsx` (`/markets`), matching `SystemLogsWorkspace.tsx` (`/logs`, server-side `pageSize = 20`).
  - Replaced Step 2 (`/translate`) empty-state card in `TransVoiceWorkspace.tsx` with `TranslateQueueTable.tsx`, loading all user videos (including those without SRT yet) with SRT-readiness filter tabs (`Tất cả`, `Đã có SRT`, `Chưa có SRT`, `Đang tách SRT`, `Lỗi`), source filter, target market filter, search, inline market assignment, and quick link back to `/srt`.
  - Updated `TransVoiceUploadContext.tsx` `refreshState` to request `listBatches(token, 50, 0)` matching the SSE snapshot limit.
- **Markets Redesign (Shared TTS Provider, 2 Male/Female Voices, Shared Dubbing Prompt & Daily API Cost):**
  - Added Claude translation env config in `backend/app/core/config.py` (`ANTHROPIC_API_KEY`, `CLAUDE_TRANSLATION_MODEL`, `CLAUDE_INPUT_COST_PER_MTOK`, `CLAUDE_OUTPUT_COST_PER_MTOK`) and appended entries to local `.env` (`.env.example` unchanged).
  - Added DB migration `0006_markets_shared_config` (`backend/alembic/versions/0006_redesign_markets_shared_config_and_voices.py`, applied to live DB):
    - Created singleton `public.market_global_config` (`id = 1`, `CheckConstraint("id = 1")`, RLS enabled) storing shared `tts_provider` and `translation_prompt_template` (pre-seeded with the standardized Vietnamese dubbing prompt using `{lang}`, `{K}`, `{budget_table}`, `{lang_notes}`).
    - Created `public.api_usage_logs` (RLS enabled) to record per-request API usage (`service_type`, `provider`, `model_name`, `input_tokens`, `output_tokens`, `characters_count`, `cost_usd`).
    - Redesigned `public.markets` to store `chars_per_second` (`{K}`), `lang_notes` (`{lang_notes}`), `tts_voice_male`, `tts_voice_female`, and `tts_speaking_rate`, dropping per-market `tts_provider`, `tts_voice_id`, `translation_style`, and `glossary_notes` (with data backfill & full `downgrade()`).
  - Added safe whitelist prompt renderer `backend/app/services/translation_prompt.py` (`build_budget_table`, `render_market_translation_prompt`, `estimate_claude_cost_usd`) and mirrored frontend helper `src/client/utils/translationPrompt.ts`.
  - Added `GET /api/v1/markets/config`, `PATCH /api/v1/markets/config`, and `GET /api/v1/markets/usage/daily` in `backend/app/api/v1/endpoints/markets.py` and `backend/app/services/market_service.py`.
  - Redesigned `MarketsWorkspace.tsx` and updated `TransVoiceWorkspace.tsx` Steps 2 & 3 with daily API cost breakdown (collapsed by default behind `Xem bảng theo ngày`) + active Claude model card (`claude-haiku-5-5`, $0.10/$0.50 per MTok), shared TTS provider + shared dubbing prompt editor, live `{budget_table}` & rendered prompt preview, and 2-voice (Male/Female) market cards/forms.
- **Step 2 SRT Translation (Claude Haiku 5.5), PH/KR Markets & Side-by-Side SRT Compare Table:**
  - Updated default Claude translation config in `backend/app/core/config.py` and `.env` to `claude-haiku-5-5` ($0.10 input / $0.50 output per 1M tokens).
  - Added DB migration `0007_step2_translate_and_markets` (`backend/alembic/versions/0007_add_translation_fields_and_seed_markets.py`, applied to live DB): added `translate_status`, `translate_progress_pct`, `translated_srt_path`, `translate_error_message` on `public.dub_tasks` and idempotently seeded `PH` (Philippines — Tagalog/Filipino, K=15) and `KR` (Hàn Quốc — Tiếng Hàn, K=8) markets.
  - Added `backend/app/services/srt_translator.py` calling Anthropic Messages API (`POST /v1/messages`) via `httpx.AsyncClient` with Forced Tool Use (`submit_srt_translations`), Anthropic prompt caching (`cache_control: ephemeral`), parallel batching (`TRANSLATION_BATCH_SIZE=50`, `CLAUDE_TRANSLATION_CONCURRENCY=4`), enforcing per-cue character budget (`K * T`), writing `<basename>.<MARKET_CODE>.srt` atomically into `./data/<video-folder>/`, and logging token usage & USD cost to `public.api_usage_logs`.
  - Auto-chained Step 2 translation at the end of `backend/app/worker/stages/srt_stage.py` whenever `"translate"` is checked in `task.pipeline_steps` and `target_market_id` is set.
  - Added `POST /api/v1/transvoice/tasks/{task_id}/translate`, `GET /api/v1/transvoice/tasks/{task_id}/srt-compare`, and `GET /api/v1/transvoice/tasks/{task_id}/srt/translated` in `backend/app/api/v1/endpoints/transvoice.py` and extended SSE `task_update` frames (`batch_state.py`, `transvoiceLabels.ts`, emitted before `db.commit()`).
  - Unified the 4-column video table layout (`Video | Bước xử lý | Trạng thái | Thao tác`) across `BatchQueueTable.tsx` (`/srt`) and `TranslateQueueTable.tsx` (`/translate`), added `SrtCompareModal.tsx` (opened by clicking any row on `/translate`, with multi-translation market tabs when a video has translations in multiple markets via `?marketCode=`), locked `Dịch ngay` with live progress bar while translating, removed redundant Step 2 `Thị trường mục tiêu cho Dịch thuật` card, aligned `MarketsWorkspace.tsx` outer container (`max-w-7xl mx-auto w-full`), and added daily API cost summary bar on `/translate`.
  - Added in-process active translation tracking (`_ACTIVE_TRANSLATION_TASK_IDS`, `is_translation_active`) and startup orphan recovery (`recover_orphaned_translations` invoked in `backend/app/main.py` lifespan) so backend crashes/restarts never leave tasks stuck in `queued`/`translating` or blocked by HTTP `409 Conflict`, and serialized DB progress commits inside `progress_lock` to prevent concurrent `asyncpg` session errors.
- All backend pytest tests (`test_markets_api.py` + `test_translation_step2.py`: 5/5 passed), frontend `npm test` (`51 passed` incl. `router.test.js`, `phase3SecurityAudit.test.js`, & `uiCopyGuardrail.test.js`), live Alembic migration (`0007_step2_translate_and_markets`), and Vite TypeScript production build verified on `nhut-branch`.
