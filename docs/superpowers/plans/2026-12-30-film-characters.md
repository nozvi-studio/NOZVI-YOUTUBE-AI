# Film Characters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline, one final reviewer). Commits only when the user asks.

**Goal:** AI builds one table of names and forms of address per film and market, the user approves it at the first episode, and every batch of every episode is translated with it.

**Architecture:** A gate in `srt_translator.run_task_translation` decides for each episode: translate as today, build the table, or wait. The table lives in the machine's SQLite, where a claim with a time limit keeps the worker and the API process from building it twice. The approved rows become a block in the system prompt, just before the glossary. A CSV copy is written into the folder of every episode.

**Tech Stack:** FastAPI, SQLAlchemy async on SQLite, the existing translation provider chain, React 19.

**Spec:** `docs/superpowers/specs/2026-12-30-film-characters-design.md`

## Global Constraints

- Branch `feat/film-characters` from `dev`, after `feat/activity-log` and `feat/shared-config-lock` are merged. No cloud migration.
- A video without a film: the system prompt, and with it the cache key, is byte for byte what it is today.
- AI only adds rows to a `ready` table. It never changes or removes one.
- Order of authority: glossary, then the table, then the model.
- Every route checks the market grant with `market_access.ensure_can_use`.
- CSV copy: `data/<video>/<video>.<CODE>.csv`, named like the translated SRT, UTF-8 with BOM, the whole table in each episode's folder. It is written only into folders that exist: no new folder is ever made. Failing to write it never fails a save.
- Limits: film name 1 to 120 characters, 300 rows, 120 characters for a name, 300 for the form of address.
- Natural Vietnamese UI text, no emoji. Only affected tests before the merge order.

## Scope

| | |
| --- | --- |
| Backend, new (6) | `models/film.py`, `schemas/film.py`, `modules/translation/film_characters.py` (store, claim, prompt block), `film_extraction.py` (AI call), `film_files.py` (CSV), `films_router.py` |
| Backend, changed (12) | `core/local_db.py`, `models/transvoice.py`, `schemas/transvoice.py`, `api/v1/router.py`, `main.py`, `modules/translation/{srt_translator,translation_state,translation_providers,claude_client}.py`, `modules/pipeline/{srt_router,transvoice_service,batch_state}.py` |
| Frontend, new (3) | `services/filmApi.ts`, `features/transvoice/components/FilmPicker.tsx`, `FilmCharactersModal.tsx` |
| Frontend, changed (14) | `types/transvoice.ts`, `services/transVoiceApi.ts`, `utils/transvoiceLabels.ts`, `contexts/TransVoiceUploadContext.tsx`, `contexts/transVoiceUpload/{types,useTransVoiceBatchSubmission}.ts`, `features/transvoice/hooks/useStagedItemActions.ts`, `components/{StagedVideoList,BatchIntakePanel,BatchQueueTable,TranslateQueueTable,VideoListShared,SrtCompareModal,TransVoiceWorkspace}.tsx` |
| Tests | new `test_film_characters.py`, `test_film_files.py`, `test_films_api.py`, `tests/client/filmCharacters.test.js`; extended `test_srt_translation.py`, `test_local_data_scanner.py`, `test_video_files.py`, `test_stage_cancel_endpoints.py`, OpenAPI snapshot |
| Affected | step 1 and 2 of the video pipeline. Dịch SRT shares `translate_text_for_market` and the provider chain, so its tests run too |
| Risk | medium to high: a mistake in the gate leaves videos waiting for ever, or builds a table twice |

If more files are needed, stop and report. Run `GN impact run_task_translation --include-tests` first if GitNexus connects.

## Review Focus

- The app is closed while a table is being built, or right after approval: after the restart no episode waits for something that will never happen.
- Twenty episodes finish step 1 while the first table is built: one AI call for the table, nineteen waiting, one approval starts them all.
- A waiting episode is stopped, deleted, or moved to another film.
- The user saves the table while a later episode adds a new character: neither change is lost.
- A film of twenty episodes: one episode's file is open in Excel, one episode has no folder any more, one was renamed. The save works and the other files are written.

### Task 1: Storage and claim

**Files:** Create `models/film.py`, `modules/translation/film_characters.py`; Modify `core/local_db.py`, `models/transvoice.py`; Test `backend/tests/modules/translation/test_film_characters.py`

**Interfaces:**
- SQLite: `films(id, name, name_key UNIQUE, created_at)`; `film_characters(film_id -> films ON DELETE CASCADE, market_id, market_code, status 'none'|'review'|'ready', rows JSON, removed JSON, version INTEGER, scanned JSON, claim_id, claim_until, updated_at, PRIMARY KEY(film_id, market_id))`; `dub_tasks.film_id CHAR(32)` through `_LOCAL_ADDED_COLUMNS`. Like `srt_job.py`, the new models are not exported from `models/__init__.py`.
- `Character = {"source": str, "target": str, "gender": "male"|"female"|"unknown", "address": str, "isNew": bool}`
- `name_key` is the name with single spaces and without case, so that "Võ Động" and "võ  động" are one film.
- Produces:
  - `create_film(db, name) -> Film` returns the existing film when the key matches; `rename_film(db, film_id, name) -> Film` raises 409 on a clash.
  - `try_claim(film_id, market) -> UUID | None`: one `UPDATE ... WHERE claim_id IS NULL OR claim_until < now`. `renew_claim`, `release_claim(film_id, market_id, claim_id)`. A claim lasts 5 minutes.
  - `load_table(film_id, market_id) -> Table | None`
  - `save_table(film_id, market, rows, version, *, approve) -> Table`: raises `TableChanged` when the version is old; clears `isNew`; remembers the sources the user took out in `removed`; `approve`, or a table still at `none`, becomes `ready`.
  - `add_found(film_id, market, found, *, task_id, srt_hash, claim_id) -> Table`: appends only sources that are neither in the table nor in `removed` (compared with `casefold`), marks them `isNew` when the table is `ready`, moves `none` to `review`, or to `ready` when nothing was found; raises the version.
  - `render_block(rows, source_text) -> str`: `""` when no source occurs in the text.

- [ ] **Step 1: Tests.** Two claims at once: exactly one wins; an expired claim can be taken; releasing with an old claim id does nothing. `add_found` leaves an approved row unchanged, does not add it twice, marks the new one, does not bring back a row the user removed, and sets `ready` for an empty first result. `save_table` with an old version raises and changes nothing. The same film name in another case or spacing gives the same film. `render_block` names only characters that occur in the text. An existing database file without the new column is upgraded. Run, expect FAIL.
- [ ] **Step 2: Implement.** The block's text is fixed:

```
BẢNG NHÂN VẬT CỦA PHIM:
Luôn dịch tên bên trái đúng bằng tên bên phải và giữ cách xưng hô đã ghi. Nếu trái với BẢNG THUẬT NGỮ BẮT BUỘC thì theo bảng thuật ngữ.
- "林动" => "Lâm Động" (nam; xưng hô: Gọi 青竹 là "muội", xưng "huynh")
```

- [ ] **Step 3: Run, expect PASS:** `test_film_characters.py`, `backend/tests/core/test_local_sqlite_and_job_runs.py`, `backend/tests/contracts`.

### Task 2: Reading the characters with AI

**Files:** Create `film_extraction.py`; Modify `translation_providers.py`, `claude_client.py`; Test `test_film_characters.py`, `test_srt_translation.py`

**Interfaces:**
- `ToolSpec(name, description, parameters)` in `translation_providers.py`, default `TRANSLATION_TOOL`. `call_openai_chat`, `call_gemini_generate`, `_call_claude_messages` and `TranslationProviderChain.call` take `tool: ToolSpec = TRANSLATION_TOOL`. The chain passes it on only when it is not the default, so that existing fakes keep working.
- `CHARACTER_TOOL`: name `submit_characters`, `{"items": [{"source", "target", "gender", "address"}]}`, all required, gender an enum.
- `extract_characters(cues, *, market, known, glossary, chain, on_part) -> list[Character]`: 400 lines per part, one part after another; each part gets the rows known so far; `on_part` renews the claim and may stop the work.

- [ ] **Step 1: Tests.** Each provider sends the given tool and reads its reply; without `tool` the request body is what it was. A film of 900 lines makes 3 calls and the second one contains the first one's names. A glossary term's translation is used for the same source, whatever the model says. Rows whose source is not in the subtitles, empty, too long or repeated are dropped. Run, expect FAIL.
- [ ] **Step 2: Implement.** System prompt, fixed: list people, sects, places and ranks that are named and occur in the lines; `source` copied exactly as written in the subtitles; `target` in the market's language with its usual way of writing Chinese names; `address` in one short sentence saying who calls whom what, in the target language; leave `address` empty and gender `unknown` when the lines do not show it; do not guess.
- [ ] **Step 3: Run, expect PASS:** both files and `test_srt_jobs.py`.

### Task 3: The gate

**Files:** Modify `srt_translator.py`, `translation_state.py`, `srt_router.py`, `transvoice_service.py`, `main.py`; Test `test_film_characters.py`, `test_stage_cancel_endpoints.py`

**Interfaces:**
- New per-market status `waiting_names`. In `_derive_aggregate_translation_state` it comes after `translating` and `queued` and before `completed`.
- `translate_text_for_market(..., characters_block: str = "")`: added to the system prompt before the glossary block; nothing is added when it is empty.
- `resume_waiting(film_id, market_id)`: marks the waiting episodes `queued`, then translates them one after another. `resume_all_waiting()` runs at start-up after `recover_orphaned_translations` and skips tables in `review`.

What an episode with a film does:

| Table | Claim | Action |
| --- | --- | --- |
| `none` | won | build; then `review` and `waiting_names`, or translate when nothing was found |
| `none` | held by another | `waiting_names` |
| `review` | any | `waiting_names` |
| `ready`, this subtitle already read | any | translate |
| `ready`, not read yet | won | read, add new rows, release, translate |
| `ready`, not read yet | held by another | wait for the claim, load the table again, repeat |

- [ ] **Step 1: Tests**, with the AI and the translation replaced by fakes, on a real temporary SQLite file: every row above; twenty episodes at once give one build; a failed first build marks that episode failed and lets the next waiting one try; a failed later read logs a warning and translates with the table as it is; the claim is always released; a stop during the build leaves `idle`; stop, delete and a changed film work while waiting; the restart cases from Review Focus; no film gives today's prompt and no claim. Run, expect FAIL.
- [ ] **Step 2: Implement.** Changing the film of a waiting video sets its waiting markets to `queued` and runs them again. Usage goes through `record_translation_usage` with the video and market.
- [ ] **Step 3: Run, expect PASS:** `backend/tests/modules/translation`, `backend/tests/modules/pipeline`, `backend/tests/worker/test_media_pipeline.py`.

### Task 4: CSV copy

**Files:** Create `film_files.py`; Modify `transvoice_service.py` (renaming a video); Test `test_film_files.py`, `test_local_data_scanner.py`, `test_video_files.py`

**Interfaces:**
- `write_copies(tasks, table) -> list[str]`: for every episode of the film with that market, writes a temporary file in `transvoice_service.video_dir(task)` and replaces the old one; skips a missing folder; returns the names it could not write, with a warning. Called after every change of a table and when a video joins a film, outside the database transaction.
- Renaming a video renames its `<old>.<CODE>.csv` too. Taking a video out of a film leaves its file.
- `parse_copy(data: bytes) -> list[Character]`: raises `CsvError` with a message for the user. At most 1 MB.
- Header: `Tên gốc, Tên dịch, Giới tính, Xưng hô`; genders `Nam`, `Nữ`, `Chưa rõ`.

- [ ] **Step 1: Tests.** Written and read back unchanged, with Vietnamese, Chinese, quotes and line breaks; the same file saved with `;`, with tabs, and as UTF-16; cells starting with `=`, `+`, `-`, `@` get a leading `'` and lose it on import; a wrong header or encoding gives `CsvError`; a locked file is named in the result, keeps its old content, and does not stop the other episodes; a missing folder is not created; a renamed video keeps one file under its new name; the scanner takes the file neither for a video nor for a subtitle; the window that deletes a video's files lists it and can delete it. Run, expect FAIL. Implement, expect PASS.

### Task 5: API

**Files:** Create `schemas/film.py`, `films_router.py`; Modify `api/v1/router.py`, `schemas/transvoice.py`, `transvoice_service.py`, `batch_state.py`; Test `test_films_api.py`, OpenAPI snapshot

**Interfaces:**
- `GET /films`, `POST /films {name}`, `PATCH /films/{id} {name}`
- `GET /films/{id}/characters/{market_id}` -> `{filmId, marketId, status, version, rows, waitingCount}`; an empty table with `status: "none"` when there is none
- `PUT` on the same path `{version, rows, approve}` -> the table and `unsavedFiles: string[]`; 409 "Bảng vừa có thay đổi. Hãy tải lại." when the version is old. Resuming runs in the background.
- `POST /films/{id}/characters/{market_id}/import` (file) -> `{rows}`; saves nothing
- `filmId` in both intake requests, `UpdateTaskRequest` (null clears it), `DubTaskResponse` and the `task_update` event. An unknown film is 404.

- [ ] **Step 1: Tests.** A market that was not granted gives 403 on every table route, and the store is not reached; approving starts the waiting episodes once, also when the button is pressed twice; an old version gives 409; import saves nothing; `filmId` is kept through intake, update and event. Run, expect FAIL. Implement, update the snapshot, expect PASS with `backend/tests/contracts` and `lint-imports`.

### Task 6: Interface

**Files:** the frontend files in Scope; Test `tests/client/filmCharacters.test.js`

**Interfaces:**
- `FilmPicker({ filmId, films, disabled, onChange, onCreate })` goes into `PipelineStepsCell` through its existing `extraControls`, in step 1 and step 2, and into the bar that applies steps to all waiting videos.
- `FilmCharactersModal({ film, markets, initialMarketId, onClose })`: one tab per granted market of the video, a table with editable cells, "Thêm dòng", "Xóa", "Nhập bảng", "Lưu", and "Duyệt và dịch" when `waitingCount > 0`. Closing with unsaved changes asks first. After a 409 it loads the table again and keeps the user's edits, adding only the rows that are new on the server.
- Pure helpers in `filmApi.ts`: `mergeImported(rows, imported)` (the file wins for the same source, other rows stay), `mergeNewer(edited, loaded, server)` (the edits win, rows unknown to `loaded` are added) and `tableProblem(rows): string | null` (empty or repeated source, empty target, too long).
- Status `waiting_names`: "Chờ duyệt nhân vật", amber, in the badge, the market row and the comparison window. Clicking such a market row opens the table instead of the comparison. A waiting video can be stopped and is not counted as translating.

- [ ] **Step 1: Tests** for the three helpers, the badge label, and `filmId` in the upload request. Run, expect FAIL. Implement, expect PASS with `uiCopyGuardrail.test.js`, `srtJobs.test.js`, `phase3UploadContext.test.js`, then `npm run build`.
- [ ] **Step 2: Look at it** in a browser with the mocked API: choose a film, a waiting episode, edit, import, approve, a new character. When `unsavedFiles` is not empty: "Đã lưu bảng nhưng chưa ghi được file <tên file>. Hãy đóng file nếu đang mở bằng Excel."

### Task 7: Documents, review, real trial

- [ ] `CHANGELOG.md`, `STATUS.md`, `architecture.md`, `decisions.md`, `nozvi-pipeline.md` (step 2), `PRD.md` (US-11), `README.md` (how to use it; send the first episode alone, approve, then the rest).
- [ ] One independent review of the whole diff with this plan's Review Focus. Fix what matters, run the affected tests again, report.
- [ ] Real trial by the user on the machine that runs the app: one film, two episodes, one market. Compare the names between batches and note the extra cost from the log. This costs API money, so it is the user's to start. Commit, push and merge wait for the user's order.
