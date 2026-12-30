# Activity log Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline, one final reviewer). Commits only when the user asks.

**Goal:** Admins see which account is signed in on which machine, who runs what, and sign-in history.

**Architecture:** The browser reports login, logout and "active" to the backend on the same machine, which knows the machine id and name and writes to Supabase. The existing Edge Function gets one read-only action, and the Sheet draws three read-only tabs from it.

**Spec:** `docs/superpowers/specs/2026-12-30-activity-log-design.md`

## Global Constraints

- A failed or slow report never delays or breaks sign-in, sign-out or work. Reports time out after 2 s.
- Members read only their own events; the server filters.
- `service_role` gets SELECT only, column by column; no cost or error columns.
- `auth_login`, `auth_logout` in `transvoice_event_logs`; "active" writes no event.
- Active every 5 minutes, only while the page is visible. "Đang mở app" means seen within 10 minutes.
- No migration on the shared database without the user's approval.

## Scope

| | |
| --- | --- |
| Code, new | `1003_activity_log.py`, `models/user_activity.py`, `modules/auth/activity.py`, `src/client/services/activityApi.ts` |
| Code, changed | `core/database.py`, `models/__init__.py`, `shared/machine_identity.py`, `modules/pipeline/job_tracker.py`, `modules/auth/router.py`, `modules/pipeline/monitoring_router.py`, `authLifecycle.ts`, `AuthContext.tsx`, `SystemLogsWorkspace.tsx`, `transVoiceApi.ts`, `market-access/index.ts`, `market_access_sheet.gs` |
| Tests | `test_alembic_baseline.py`, `test_schema_revision.py`, `test_user_activity.py` (new), `test_monitoring_and_logs.py`, OpenAPI snapshot, `activityReports.test.js` (new), `marketAccessFunction.test.js`, `marketAccessSheet.test.js` |
| Affected | sign-in and sign-out, log page, job tracker's machine name (same value), the Sheet |
| Risk | medium |

## Review Focus

- The database fails during a report: the endpoint still answers 204, and sign-in works.
- A report that never ends: sign-out does not wait for it.
- Two machines with one Windows name: labels must not be mixed up.
- A label typed on one of several rows of a machine, or cleared, survives a reload.
- An old function with the new script: permissions still load, with a clear message about the rest.

### Task 1: Database

- [ ] Tests: migrations form one line ending in `1003_activity_log`; the new table matches its model, has RLS on and is revoked from the browser roles; exact grants, all SELECT; `REQUIRED_REVISION`. Run, expect FAIL.
- [ ] `user_activity(user_id uuid -> profiles ON DELETE CASCADE, machine_id uuid, machine_name text, signed_in boolean, last_seen_at timestamptz, PRIMARY KEY (user_id, machine_id))`, model `UserActivity`.
- [ ] Run `backend/tests/contracts/test_alembic_baseline.py backend/tests/core/test_schema_revision.py`, expect PASS.

### Task 2: Backend

- Produces: `POST /api/v1/auth/me/activity` with `{"event": "login"|"logout"|"active"}` -> 204; `machine_identity.machine_name() -> str`; `activity.record(db, profile, event) -> None`; log filter `step=auth`.
- [ ] Tests: each event's `signed_in` and logged event with `machineId` and `machineName`; unknown event 422; database failure still 204; `step=auth` keeps only `auth_%` and `step=srt` excludes it. Run, expect FAIL.
- [ ] Implement; update the OpenAPI snapshot. Run auth, system, contracts, `lint-imports`, expect PASS.

### Task 3: Frontend

- Produces: `reportActivity(event, accessToken, fetchFn?) -> Promise<void>` that never rejects; `startActivityReports(send, page?) -> stop`; optional controller callback `reportActivity(event, accessToken)`.
- [ ] Tests: login reports once after the profile is verified, reopening does not; logout reports with the old token and does not wait; an account error reports nothing; hidden page sends nothing; becoming visible sends when 5 minutes have passed. Run, expect FAIL.
- [ ] Implement, add the "Đăng nhập" filter and event labels. Run the auth tests and `npm run build`, expect PASS.

### Task 4: Edge Function

- Produces: `{"action": "activity"}` -> `{machines: [{machineId, machineName, email, signedIn, lastSeenAt}], jobs: [{email, machineName, videoName, marketCodes, stage, status, progress, startedAt, updatedAt, finishedAt}], logins: [{at, email, event, machineId, machineName}]}`; jobs and logins at most 200, newest first.
- [ ] Tests: the reply; only GET; every named column is granted; wrong secret refused. Run, expect FAIL. Implement, expect PASS.

### Task 5: Sheet

- Tabs "Máy", "Công việc", "Đăng nhập"; menu "Tải theo dõi" -> `loadActivity`; `autoLoad` loads permissions first, then this. "Máy" has two hidden columns: machine id and the last saved label. A cell that differs from the saved label is the edit that wins.
- [ ] Tests from the spec and Review Focus. Run, expect FAIL. Implement, expect PASS.

### Task 6: Finish

- [ ] Docs, reviewer on the whole diff, one fix pass, then ask about migration `1003`.
