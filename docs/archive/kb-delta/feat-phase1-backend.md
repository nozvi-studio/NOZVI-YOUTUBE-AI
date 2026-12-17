# Branch KB Delta — `feat/phase1-backend`

- **Branch:** `feat/phase1-backend`
- **Parent Branch:** `feat/phase0-fe-catchup` (inherits `.kb-delta/feat-phase0-fe-catchup.md`; Phase 0 changes are still uncommitted in the same working tree)
- **Date:** 2026-12-14
- **Status:** Implemented & verified locally (unmerged, uncommitted)
- **Scope:** Roadmap Phase 1 full stack (1.1 BE/Assets + FE, 1.2 BE + FE, 1.3 BE/Ops + FE).

---

## 1. Summary of Changes

### 1.1 Bundled subtitle fonts
- 10 bold fonts in `backend/assets/fonts/` (~25 MB, SIL OFL 1.1, licenses in `backend/assets/fonts/licenses/`):
  `BeVietnamPro-Bold.ttf`, `NotoSans-Bold.ttf`, `NotoSansThai-Bold.ttf`, `NotoSansKhmer-Bold.ttf`, `NotoSansArabic-Bold.ttf`, `NotoSansDevanagari-Bold.ttf`, `NotoSansKR-Bold.otf`, `NotoSansJP-Bold.otf`, `NotoSansSC-Bold.otf`, `NotoSansTC-Bold.otf` (CJK = official SubsetOTF).
- `render_fonts.py`: `BUNDLED_FONT_MANIFEST` (family, file, languages, pinned SHA-256, source URL); `read_font_family_names()` (pure `struct` sfnt `name` table parser, IDs 1/16); `installed_font_families()`; `describe_font_coverage()`. New market mappings: `HK` -> Noto Sans TC, `KH`/`KM`/`khmer`/`campuchia` -> Noto Sans Khmer.
- `GET /api/v1/render/capabilities` adds `fontCoverage: [{family, languages, installed, fileName}]`.
- `scripts/fetch_fonts.py [--check] [--force]`: re-download/verify fonts from the manifest by SHA-256.
- `test_phase3_render_and_sep3.py::test_render_fonts_market_mapping_and_dir_discovery` updated: an empty `RENDER_FONTS_DIR` override now (correctly) falls back to the populated bundled dir.
- `RenderSubtitleConfig` (`schemas/render.py`) & `normalize_subtitle_config()` / `write_ass_subtitle_file()` (`services/video_renderer.py`): added optional `fontName` override (max 80 chars), honored in both full render and quick 10s preview.
- FE (`src/client/types/render.ts`, `RenderQueueTable.tsx`): added `RenderFontCoverageItem` + `fontCoverage` on `RenderCapabilitiesResponse`, `fontName` on `RenderSubtitleConfig`, `Font chữ` override dropdown (`Tự động theo thị trường` + installed `bundledFonts`), and `Font: X/Y` coverage status badge with missing-font tooltip.
- `.gitignore`: ignores `backend/assets/fonts/*.ttf` and `backend/assets/fonts/*.otf` (fetched via `setup/bootstrap.ps1` / `scripts/fetch_fonts.py`) while keeping `README.md` and `licenses/`. Also fixed `models/` -> `/models/` so `backend/app/models/job_run.py` is tracked.

### 1.2 Multi-provider translation + structured glossary
- New `services/translation_providers.py`:
  - Providers `anthropic` | `openai` | `gemini`, all using the same forced tool `submit_srt_translations` (`items[{index,text}]`).
  - OpenAI: Chat Completions, `tool_choice {"type":"function","function":{"name":...}}`, `max_completion_tokens`, cached prompt tokens reported as cache-read.
  - Gemini: `v1beta/models/{model}:generateContent`, `x-goog-api-key`, `toolConfig.functionCallingConfig {mode: ANY, allowedFunctionNames}`; thinking tokens counted as output.
  - `TranslationProviderChain`: ordered fallback; a provider that raises is disabled for the remainder of the job; per-provider `ProviderUsage` (tokens, calls, cost via `estimate_claude_cost_usd` with that provider's rates).
- `srt_translator.translate_srt_cues_with_claude(..., provider_chain=None)`: all 3 LLM call sites (pass 1, missing fill, condense) go through the chain. Without a chain it builds a single-Anthropic chain (old behavior, old `ANTHROPIC_API_KEY` error, `_call_claude_messages` still monkeypatchable). `TranslationExecutionResult.provider_usage` added; `model_name` = models actually used joined with ` + `.
- `_execute_task_translation`: chain from `market_global_config.translation_provider_chain` (empty -> env `TRANSLATION_PROVIDER_CHAIN`, default `anthropic`), keys from encrypted config or env. Chain signature is part of the translation cache hash. `api_usage_logs` gets one row per provider actually used (provider/model/cost). Event log carries `providerChain`, `providers`, `glossaryTerms`.
- `condense_single_cue_text` uses the env default chain.
- `MarketGlobalConfig`: `translation_provider_chain` (JSONB, default `[]`), `openai_api_key_encrypted` (AES-GCM, AAD `market_global_config:openai_api_key`).
- `GET/PATCH /api/v1/markets/config`: response adds `translationProviderChain`, `translationProviders [{id,label,model,configured}]`, `hasOpenaiApiKey`; `translationProvider`/`translationModel` now reflect the chain head. Request accepts `translationProviderChain` (1-3 unique of the 3 ids) and `openaiApiKey` (empty string clears it).
- Glossary: model `TranslationGlossaryTerm` (`public.translation_glossary_terms`: owner `user_id`, nullable `market_id` = global, `source_term`, `target_term`, `note`, `case_sensitive`, `is_active`). Unique per (owner, scope, lower(source_term)). RLS enabled + revoked from anon/authenticated.
  - Endpoints: `GET /api/v1/markets/glossary?marketId=&scope=all|global|market&search=`, `POST /api/v1/markets/glossary`, `PATCH|DELETE /api/v1/markets/glossary/{term_id}` (owner or admin).
  - Prompt injection (`glossary_service.build_glossary_prompt_block`): only active terms that occur in the source SRT (word-boundary match for ASCII terms, substring for CJK/Thai etc., optional case-sensitive), market term overrides global term, longest first, capped by `GLOSSARY_MAX_TERMS_PER_PROMPT` (200). Block appended to the rendered system prompt; glossary lookup failures are logged and skipped (translation continues).
- Alembic `0025_translation_glossary` (down_revision `0024_dub_tasks_srt_source_engine`).
- FE (`src/client/types/market.ts`, `src/client/services/marketApi.ts`, `MarketsWorkspace.tsx`, new `GlossaryManagerPanel.tsx`):
  - Replaced hardcoded `"Model dịch thuật (Claude)"` card with active provider chain summary (`Chuỗi dịch thuật`).
  - Added multi-provider fallback chain controls (toggle Anthropic / OpenAI / Gemini, reorder priority up/down, live configured status badges) + OpenAI API key input/clear + Gemini key fallback visibility inside Shared Config.
  - Added `GlossaryManagerPanel.tsx` for full CRUD on `GET/POST/PATCH/DELETE /api/v1/markets/glossary` with scope filter (`Tất cả` / `Toàn cục` / per-market), search, `caseSensitive`, and active toggle.

### 1.3 Bootstrap + disk cleaner
- `setup/bootstrap.ps1` (PS 5.1 compatible): downloads the official CPython NuGet package (`python/3.12.10`, SHA-256 pinned `0eb85c2d...de3b8`) into `.runtime\python-<ver>` (no installer, no registry, no PATH), verifies the hash before extracting, creates the venv, installs `backend/requirements.txt` + optional `-Extras ocr,diarization,omnivoice,sep3` (uses `--require-hashes` when a `<req>.lock.txt` exists, warns otherwise), runs `scripts/fetch_fonts.py`, checks ffmpeg, writes `setup/bootstrap-manifest.json`. Flags: `-RecreateVenv`, `-Offline`, `-SkipFonts`, `-NoBackendRequirements`, `-PythonSha256`.
- `.gitignore`: `.runtime/`, `setup/bootstrap-manifest.json`.
- New `services/disk_cleaner.py`:
  - Categories: `tts_cue_cache` (`.narration/<task>/.cache/<market>/*`, keeps `qc_report.json`), `translation_cache` (`.translation-cache/<task>`), `separation_stems` (`*.instrumental|music|sfx.m4a`, manual only), `workspace_scratch` (`MEDIA_WORKSPACE_DIR/tasks/*`, `uploads/*`), `temp_files` (`*.tmp`/`*.part`, min age 6h), `render_previews` (`<tmp>/nozvi_preview_*`).
  - Never touches source videos, `.srt`, exported mp3/mp4, `.narration/<task>/<market>.mp3`, speaker files, the SQLite DB.
  - Selection: age >= retention, then oldest-first eviction while total > `max_intermediate_gb`; anything modified in the last hour is protected.
  - Items under `MEDIA_DATA_DIR` move to `MEDIA_DATA_DIR/.trash/<id>/` with `entry.json` (restore / delete / purge); workspace and temp items are deleted directly.
  - Policy: env defaults, overridable per machine in `MEDIA_DATA_DIR/.nozvi_disk_policy.json`.
  - Background loop started in the FastAPI lifespan when `DISK_CLEANER_ENABLED` (first pass after 2 min, then every `DISK_CLEANER_INTERVAL_MINUTES`; also purges trash older than `DISK_CLEANER_TRASH_RETENTION_HOURS`).
- New admin-only endpoints (`endpoints/storage.py`): `GET /api/v1/storage/report`, `GET /api/v1/storage/runtime`, `GET|PUT /api/v1/storage/policy`, `POST /api/v1/storage/cleanup {categories?, dryRun?, useTrash?, ignoreAge?}`, `GET /api/v1/storage/trash`, `POST /api/v1/storage/trash/{id}/restore`, `DELETE /api/v1/storage/trash/{id}`, `POST /api/v1/storage/trash/purge {olderThanHours?}`.
- New `services/runtime_status.py`: non-blocking live runtime snapshot (Python/venv, `setup/bootstrap-manifest.json` with PS 5.1 BOM & scalar-array normalization, FFmpeg/FFprobe binaries, CPU/RAM/GPU/CUDA, OCR, 3-stem sidecar, OmniVoice, bundled font coverage).
- `start-nozvi.bat`: updated missing-`.venv` hint to point to `powershell -ExecutionPolicy Bypass -File setup\bootstrap.ps1`.
- FE (new `src/client/types/storage.ts`, `src/client/services/storageApi.ts`, `StorageCleanerSection.tsx`, wired into `SettingsWorkspace.tsx` as 7th admin-only accordion section `"storage"`): live Runtime Environment Status table (`Tình trạng môi trường chạy` + refresh), disk/intermediate/trash summary cards, 6-category table with dry-run & manual cleanup (`useTrash`/`ignoreAge`), auto-cleanup policy form, and trash restore/delete/purge table.

### Local `/data` SQLite stale-market deduplication fix
- `local_data_scanner.py`: in shared SQLite mode, when the current user's Cloud `Market`s are available, `reconcile_local_data_for_user` now prunes foreign/stale `market_id` UUIDs from `DubTask.target_market_ids`, `DubTask.market_translations`, `DubTask.target_market_id`, inactive `Narration`, and inactive `RenderJob` rows (preventing duplicate `?` render rows with identical file size when switching accounts or recreating markets).
- `endpoints/render.py` (`GET /api/v1/render/jobs`): filters SQLite render jobs to the active user's valid `Market.id` set.
- FE (`VideoListShared.tsx`, `RenderQueueTable.tsx`, `TtsQueueTable.tsx`, `TranslateQueueTable.tsx`, `BatchQueueTable.tsx`): added `filterKnownMarketIds` / `knownMarkets` guard on `getTaskEffectiveMarketIds` so deleted/foreign market IDs never render as `?`.

### New settings (`core/config.py`, documented in `.env.example`)
`TRANSLATION_PROVIDER_CHAIN`, `OPENAI_API_KEY`, `OPENAI_TRANSLATION_MODEL` (gpt-5.6), `OPENAI_INPUT/OUTPUT_COST_PER_MTOK` (1.25/10.00), `GEMINI_TRANSLATION_MODEL` (gemini-2.5-flash), `GEMINI_TRANSLATION_INPUT/OUTPUT_COST_PER_MTOK` (0.30/2.50), `GLOSSARY_MAX_TERMS_PER_PROMPT`, `DISK_CLEANER_ENABLED`, `DISK_CLEANER_INTERVAL_MINUTES`, `DISK_CLEANER_RETENTION_HOURS`, `DISK_CLEANER_TRASH_RETENTION_HOURS`, `DISK_CLEANER_MAX_INTERMEDIATE_GB`.

### Fix: quick preview 500 on Windows dev server
- `POST /api/v1/render/tasks/{task}/markets/{market}/preview` raised `NotImplementedError` from `asyncio.create_subprocess_exec`: `uvicorn --reload` on Windows runs a `SelectorEventLoop`, which has no subprocess support.
- New `services/subprocess_compat.run_process()`: native asyncio subprocess first, falls back to `subprocess.Popen` + `asyncio.to_thread` (timeout/cancel kill the child). Used by `video_renderer.render_quick_preview`, `video_renderer.probe_video_dimensions` (previously silently returned 1920x1080 in the API), `media_processor.run_media_subprocess` (fallback on `NotImplementedError`), `speaker_review.command`. The full render progress stream (worker only) is unchanged.

## 2. Verification
- `backend/tests/test_phase1_backend.py`: 17 tests (16 previous + `test_render_subtitle_config_font_name_override`; 11 sync tests pass in `.venv`, 6 async tests require `pytest-asyncio`).
- `backend/tests/test_phase3_render_and_sep3.py`: 5/5 passed.
- `npm test` 56/56 passed (including `uiCopyGuardrail.test.js` and `phase3SecurityAudit.test.js`), `npm run build` (`tsc --noEmit && vite build`) OK.
- `bootstrap.ps1` run against scratch dirs: runtime + venv created; wrong `-PythonSha256` rejected.
- Alembic head: `0025_translation_glossary`.

- 2026-12-14: Alembic `0024_dub_tasks_srt_source_engine` + `0025_translation_glossary` applied to the shared Supabase DB (was at `0023`; before that every `dub_tasks` / `market_global_config` query returned 500). Other environments must run `alembic upgrade head` before deploying this branch.

## 3. Open Points
- Model ids and per-MTok rates for OpenAI/Gemini are env defaults; confirm against current pricing before production.
- Cached-token cost for OpenAI/Gemini is approximated with the Claude cache-read multiplier.
- Revision `0019_worker_machine_render_encoder` is 34 chars (> default `alembic_version` varchar(32)); pre-existing.
