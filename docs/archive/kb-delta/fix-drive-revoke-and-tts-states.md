# Branch KB Delta — `fix/drive-revoke-and-tts-states`

- **Branch:** `fix/drive-revoke-and-tts-states`
- **Parent Branch:** `feat/phase3-backend` (`5ff5fee`)
- **Date:** 2026-12-14
- **Status:** Fixed and verified locally; merged into `refactor/modular`; not merged into `feat/phase3-backend`; unpushed.
- **Scope:** Two one-line backend bug fixes found during the refactor test cleanup.

---

## 1. Fixes

- **Drive revoked task stuck (`backend/app/worker/runner.py`, failure path):** the `drive_revoked` branch opened `AsyncSessionLocal()`, a name never imported in the module (introduced in f9881fb). The `NameError` was swallowed by `suppress(Exception)`, so the task stayed `downloading` with its lock until the lease janitor reclaimed it, the Drive credential was never marked `revoked`, and no batch sync, SSE update, event log or `job_runs` failure record was emitted. Now `database.AsyncSessionLocal()` (cloud DB, where Drive credentials live).
- **`GET /api/v1/tts/states` on Postgres state mode (`backend/app/api/v1/endpoints/narration.py`, `list_states`):** `Narration.draft` became `JSON().with_variant(JSONB, "postgresql")` in f9881fb; the generic JSON comparator has no `.astext`, so building the query raised `AttributeError` whenever `LOCAL_STATE_MODE=postgres`. Now `.as_string()` (Postgres: `CAST(draft ->> 'provider' AS VARCHAR)`; SQLite: `JSON_EXTRACT`). SQLite mode was not affected before.

## 2. Verification

- Covered by `test_phase3_vps_readiness.py::test_drive_401_refreshes_token_once_without_marking_account_revoked_unlike_invalid_grant` and `test_speaker_narration.py::test_list_states_returns_user_narration_map` (strict xfail on `refactor/modular` before the fix; pass after, markers removed there).
- Full backend suite on `refactor/modular` after merge: 343 passed.
