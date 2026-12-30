# Shared Config Lock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline, one final reviewer). Commits only when the user asks.

**Goal:** Only admins change settings that affect the whole team; members keep only how a granted market is read aloud, which is stored per machine.

**Architecture:** The markets router refuses a member before any service runs. The markets page hides or disables the same things by role.

**Tech Stack:** FastAPI, React 19, pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-30-shared-config-lock-design.md`

## Global Constraints

- Branch `feat/shared-config-lock`, created from `dev` after `feat/activity-log` is merged.
- No migration, no Sheet or Edge Function change. The OpenAPI snapshot stays as it is: do not edit route docstrings.
- A request that contains one locked field is refused whole (403); nothing is saved.
- Natural Vietnamese UI text, no emoji, no note about what is shared or locked.
- Only affected tests run before the merge order.

## Scope

| | |
| --- | --- |
| Code, 5 files | `backend/app/modules/markets/router.py`, `backend/app/modules/translation/glossary_service.py` (one unused lookup removed), `src/client/features/markets/components/MarketsWorkspace.tsx`, `.../GlossaryManagerPanel.tsx`, `.../marketsWorkspace/MarketFormModal.tsx` |
| Tests, 2 files | `test_market_access_api.py`, `test_markets_api.py` |
| Docs, 4 files | `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/PRD.md` |
| Affected | the markets page for members. Translation, voices and rendering only read this data |
| Risk | low to medium: a wrong check could stop members from tuning their own voices |

Callers were found with Grep, because GitNexus does not connect. Run `GN impact` again if it is back.

## Review Focus

- A member changes only the speed, a voice or the climax settings of a granted market: still saved.
- A member sends translation notes together with the speed: refused, and the speed is not saved either.
- A member clears the notes (`langNotes: ""`): refused too, an empty value is still a change.
- A member opens the glossary: every listed term is readable, and nothing on the panel can only fail.
- A member reads long translation notes: the box still scrolls.

### Task 1: Server

**Files:** Modify `backend/app/modules/markets/router.py`, `backend/app/modules/translation/glossary_service.py`; Test `backend/tests/modules/markets/test_market_access_api.py`, `test_markets_api.py`

**Interfaces:**
- Produces: 403 for members on `PATCH /markets/config` and on `POST/PATCH/DELETE /markets/glossary` (existing `require_admin`), and on `PATCH /markets/{id}` with `code`, `name`, `target_language` or `lang_notes`.
- `SHARED_FIELDS_ADMIN_ONLY_DETAIL = "Chỉ quản trị viên được đổi mã, tên, ngôn ngữ đích và ghi chú dịch của thị trường."`

- [ ] **Step 1: Write the failing tests** in `test_market_access_api.py`. Add `"update_global_config"` to the mocked services, answering a valid `MarketGlobalConfigResponse`. Replace `test_shared_terms_stay_open_to_everyone`:

```python
@pytest.mark.parametrize("method, path, body", [
    ("POST", "/glossary", TERM),
    ("POST", "/glossary", {**TERM, "marketId": str(KR)}),
    ("PATCH", f"/glossary/{KR_TERM}", {"targetTerm": "c"}),
    ("DELETE", f"/glossary/{KR_TERM}", None),
])
def test_only_admins_change_the_glossary(send, method, path, body):
    assert (send(method, path, json=body).status_code, send.reached) == (403, [])
    assert send(method, path, role="admin", granted=(), json=body).is_success


@pytest.mark.parametrize("field, value", [
    ("code", "KO"), ("name", "x"), ("targetLanguage", "Tiếng Anh"), ("langNotes", "a"), ("langNotes", ""),
])
def test_only_admins_change_what_the_team_shares(send, field, value):
    body = {"ttsSpeakingRate": 1.1, field: value}
    refused = send("PATCH", f"/{KR}", json=body)
    assert (refused.status_code, send.reached) == (403, [])
    assert refused.json()["detail"] == (
        "Chỉ quản trị viên được đổi mã, tên, ngôn ngữ đích và ghi chú dịch của thị trường."
    )
    assert send("PATCH", f"/{KR}", role="admin", granted=(), json=body).status_code == 200


def test_only_admins_change_the_shared_config(send):
    body = {"ttsProvider": "omnivoice"}
    assert (send("PATCH", "/config", json=body).status_code, send.reached) == (403, [])
    assert send("PATCH", "/config", role="admin", json=body).status_code == 200


def test_members_still_tune_how_a_granted_market_is_read(send):
    body = {
        "charsPerSecond": 9, "ttsSpeakingRate": 1.1, "ttsVoiceMale": "Puck", "ttsVoiceFemale": "Kore",
        "ttsRefTextMale": "a", "ttsRefTextFemale": "b", "ttsClimaxConfig": {"gainDb": 3},
    }
    assert send("PATCH", f"/{KR}", json=body).status_code == 200
```

- [ ] **Step 2: Run them, expect FAIL** with 200 or 201 where 403 is expected; the last test already passes, it guards against locking too much.

Run: `.venv/Scripts/python -m pytest backend/tests/modules/markets/test_market_access_api.py -q`

- [ ] **Step 3: Implement.** The config PATCH and the three glossary writes depend on `require_admin`. `update_market` refuses a member when any of the four fields is not None, next to the `is_active` check, whose own message stays. Remove `_editable_term` and `glossary_service.term_market_id`, which nothing uses any more. Voice sample routes keep their grant check.

- [ ] **Step 4: Move older tests to the new rule**, without weakening them:
  - `_writes`: `{"ttsSpeakingRate": 1.1}` instead of a name, and only the four market requests; the glossary has its own test now. The same body change in `test_only_admins_switch_a_market_on_or_off`.
  - `test_an_unknown_term_is_not_found`: calls the real `glossary_service.delete_term`, which answers the 404 itself.
  - `test_markets_global_config_and_daily_usage`: only the PATCH runs as an admin; the usage part stays a member, because it checks that members see their own cost.
  - `test_saving_shared_config_never_stores_keys`: as an admin.
  - `test_members_share_markets`: the owner renames the market and the member sees the new name.

- [ ] **Step 5: Run, expect PASS.**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/markets backend/tests/contracts -q`, then `.venv/Scripts/python -m pytest backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py -k glossary -q` and `.venv/Scripts/lint-imports`

### Task 2: Markets page

**Files:** Modify the three frontend files in Scope

**Interfaces:**
- `GlossaryManagerPanel` gets a new prop `isAdmin: boolean`.

- [ ] **Step 1: Implement.** These are only role conditions in the drawing code, so there is no new unit test: the server tests prove the rule, and Step 3 checks the drawing.
  - `MarketsWorkspace.tsx`: draw `SharedConfigSection` only for admins; pass `isAdmin` to the glossary panel.
  - `GlossaryManagerPanel.tsx`: for members no form and no "Thao tác" column, the status is text and not a button, and the button that opens the panel says "Xem bảng thuật ngữ". Search, filter and "Làm mới" stay.
  - `MarketFormModal.tsx`: the code, name and language inputs are `disabled={!isAdmin}`; the notes are `readOnly={!isAdmin}` with the same muted look, so that they still scroll. Only changed fields are sent already, so a member's save never contains them.

- [ ] **Step 2: Run, expect PASS:** `node --test tests/client/marketAccess.test.js tests/client/marketForm.test.js tests/client/uiCopyGuardrail.test.js`, then `npm run build`

- [ ] **Step 3: Look at the page** in a browser with the mocked API from `tests/e2e/helpers`, as a member with markets, a member without any, and an admin. As the member, change the speed and save: the request holds only the speed. Never against the real database.

### Task 3: Documents and review

- [ ] `docs/decisions.md`: the row "Nhà cung cấp và prompt dịch" now says that only admins edit, decided 2026-12-30, replacing 2026-12-24; the row about adding and switching markets now says that members change only how a market is read aloud.
- [ ] `docs/PRD.md`: the 2026-12-24 rule, the rule about members' settings, and the risk "Cấu hình chung do mọi thành viên sửa".
- [ ] `docs/STATUS.md`: machines without the new code still allow the edit. `CHANGELOG.md`: section for this branch.
- [ ] One independent review of the whole diff, with this plan's Review Focus. Fix what matters, run the affected tests again, then report. Commit, push and merge wait for the user's order; the full suites run at the merge.
