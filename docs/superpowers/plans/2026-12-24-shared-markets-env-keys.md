# Dùng chung thị trường, khóa API chỉ trong `.env`: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mọi tài khoản dùng chung một bộ thị trường và thuật ngữ; khóa API chỉ đọc từ `.env`.

**Architecture:** Bỏ các bộ lọc `Market.user_id` / `TranslationGlossaryTerm.user_id`. Mỗi mã thị trường có một bản chuẩn do một hàm thuần chọn (bản đang bật, rồi bản sửa gần nhất); bộ quét `data/` và màn hình đối chiếu dùng hàm đó. Các hàm lấy khóa chỉ đọc `settings`.

**Tech Stack:** FastAPI, SQLAlchemy async, Pydantic, pytest; React 19, TypeScript.

**Spec:** [2026-12-24-shared-markets-env-keys-design.md](../specs/2026-12-24-shared-markets-env-keys-design.md)

## Global Constraints

- Không migration, không ghi lên Supabase. Tắt bản trùng và xóa khóa trên cloud là bước vận hành, hỏi người dùng riêng.
- Không đọc hay in `.env`. Không sửa `data/`, `voices/`, `models/`.
- Chữ trên giao diện là tiếng Việt, không nhắc `.env`, Supabase. Không emoji. Comment tiếng Anh.
- Test patch đúng module gọi hàm. Không thêm ngoại lệ `.importlinter`.
- Đang làm chỉ chạy test bị ảnh hưởng; toàn bộ test chỉ chạy khi có lệnh merge.
- Commit từng task chỉ khi người dùng đồng ý lúc chọn cách thực hiện.

## Review Focus

1. Thị trường chỉ có một bản và bản đó đang tạm tắt: quét `data/` không được gỡ thị trường khỏi video (Task 2).
2. Video đã chọn thị trường cũ nhưng chưa dịch, chưa có file: phải chuyển sang bản chuẩn, không mất lựa chọn (Task 2).
3. Bật lại bản cũ khi bản cùng mã đang bật: báo lỗi, không tạo hai bản (Task 1).
4. Người dùng tạo lại mã mà chính họ có bản tạm tắt: báo rõ là hãy bật lại, không báo lỗi DB (Task 1).
5. Cloud còn khóa cũ nhưng `.env` không có: app báo "Chưa có khóa", không dùng khóa cloud (Task 4).

## Phạm vi

**33 file:** 12 backend, 10 giao diện, 5 test, 6 tài liệu. Nhiều hơn thiết kế (26) vì ô nhập khóa đi qua thêm 3 file giao diện, một câu báo lỗi ở `narration_draft.py`, một file mới cho hàm chọn bản chuẩn.
**Ảnh hưởng:** Thị trường, dịch, tạo giọng, render, quét dữ liệu. **Rủi ro:** trung bình (`_find_market`: CRITICAL theo GitNexus, 6 API đi qua).

---

### Task 1: Thị trường dùng chung

**Files:**
- Modify: `backend/app/modules/markets/market_service.py`, `backend/app/modules/markets/router.py`
- Modify: `src/client/features/markets/components/marketsWorkspace/MarketList.tsx`
- Test: `backend/tests/modules/markets/test_markets_api.py`

**Interfaces:**
- Produces: `list_markets(db, *, search=None, is_active=None)`, `_find_market(market_id, db)`, `_ensure_code_free(db, code: str, *, exclude_id: UUID | None = None) -> None` (409 nếu có bản **đang bật** khác cùng mã). `create_market` giữ `user_id` (người tạo). Các hàm nhận `user_id, is_admin` chỉ để lọc thì bỏ hai tham số đó và sửa lời gọi trong router.

- [ ] **Step 1: Viết test.** Mở rộng `_InMemoryMarketSession` để hiểu lọc `is_active`, `code`, `id !=` nếu cần. Thêm:

```python
def test_members_share_markets():
    # A creates KR; B lists, edits it
    assert [m["code"] for m in list_as(b)] == ["KR"]
    assert patch_as(b, kr_id, {"name": "Han Quoc 2"}).status_code == 200

def test_only_admin_deletes_market():
    assert delete_as(member, kr_id).status_code == 403
    assert delete_as(admin, kr_id).status_code == 200

def test_one_active_market_per_code():
    # KR of A is active, KR of B is inactive
    assert create_as(c, "KR").status_code == 409
    assert patch_as(b, kr_b, {"isActive": True}).status_code == 409
    patch_as(a, kr_a, {"isActive": False})
    assert patch_as(b, kr_b, {"isActive": True}).status_code == 200

def test_recreating_own_paused_code_asks_to_reactivate():
    r = create_as(a, "KR")  # A's KR is paused, no other active KR
    assert r.status_code == 409 and "Kích hoạt" in r.json()["detail"]
```

`list_as/patch_as/create_as/delete_as` là helper trong file test, đổi người dùng qua `app.dependency_overrides[get_current_profile]`.

- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/modules/markets -q`. Expected: 4 test mới FAIL.
- [ ] **Step 3: Sửa service và router.** `update_market` gọi `_ensure_code_free` khi bản sau khi sửa đang bật và có đổi mã hoặc vừa bật lên. Xóa: router dùng `Depends(require_admin)`. Thông báo: `"Mã thị trường 'KR' đang được dùng."`; bản tạm tắt của chính họ: `"Bạn đã có thị trường 'KR' đang tạm tắt. Hãy bấm Kích hoạt để dùng lại."`
- [ ] **Step 4: Giao diện.** `MarketList.tsx` chỉ hiện nút "Xóa" khi `useAuth().profile?.role === "admin"`.
- [ ] **Step 5:** Chạy lại lệnh Step 2. Expected: PASS. `npx tsc --noEmit` không lỗi.
- [ ] **Step 6: Commit** `feat(markets): share markets across the team`

### Task 2: Video cũ chuyển sang bản chuẩn

**Files:**
- Create: `backend/app/shared/market_lookup.py`
- Modify: `backend/app/modules/pipeline/local_data_scanner.py` (khoảng 385-405 và 550-605), `backend/app/modules/translation/srt_compare.py` (khoảng 78-95)
- Test: `backend/tests/modules/pipeline/test_local_data_scanner.py`

**Interfaces:**
- Produces:

```python
def canonical_markets(markets: Iterable[Market]) -> dict[str, Market]:
    """One market per upper-cased code: active first, then latest updated_at."""

def replaced_market_ids(markets: Iterable[Market]) -> dict[str, str]:
    """str(id) of every non-canonical copy -> str(id) of the canonical market."""
```

- [ ] **Step 1: Viết test** cho hai hàm và cho `reconcile` (theo mẫu `test_local_reconcile_prunes_stale_foreign_market_ids`):

```python
def test_canonical_prefers_active_then_newest(): ...
    # paused-new vs active-old -> active-old; two paused -> newest
def test_reconcile_moves_task_to_canonical_market(): ...
    # task on paused KR with KR.srt, KR.mp3, KR.mp4 on disk
    assert task.target_market_ids == [str(active_kr.id)]
    assert set(task.market_translations) == {str(active_kr.id)}
    # ready narration and render job exist for active_kr.id
def test_reconcile_keeps_target_without_files(): ...
    # task targets paused KR, no translated file yet
    assert task.target_market_ids == [str(active_kr.id)]
def test_reconcile_keeps_only_paused_market(): ...
    assert task.target_market_ids == [str(paused_vi.id)]
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/modules/pipeline/test_local_data_scanner.py -q`. Expected: test mới FAIL (chưa có module, còn giữ mã cũ).
- [ ] **Step 3: Sửa.** Bộ quét đọc mọi thị trường, `market_by_code = canonical_markets(...)`, `valid_market_ids` chỉ gồm bản chuẩn. **Trước** bước bỏ mã lạ, đổi khóa trong `target_market_ids`, `market_translations`, `target_market_id` theo `replaced_market_ids`; nếu bản chuẩn đã có mục dịch thì giữ mục của bản chuẩn. Mục đang `queued`/`translating` giữ nguyên như hiện nay. `srt_compare` nạp mọi thị trường: `markets_by_id` đủ mọi bản, `markets_by_code` dùng `canonical_markets`.
- [ ] **Step 4:** Chạy Step 2 cùng `test_translation_chain_glossary_and_disk_cleaner.py`, `test_qc_report_srt_engine_and_local_scan.py`, `backend/tests/core/test_local_sqlite_and_job_runs.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(pipeline): map videos to the shared market of each code`

### Task 3: Thuật ngữ, tạo giọng và render không lọc theo người tạo

**Files:**
- Modify: `backend/app/modules/translation/glossary_service.py`, `backend/app/modules/translation/srt_translator.py` (lời gọi khoảng dòng 288), `backend/app/modules/markets/router.py` (4 API glossary), `backend/app/modules/narration/router.py` (`context`), `backend/app/modules/render/router.py` (`_load_context`, danh sách job)
- Test: `backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py`

**Interfaces:**
- Produces: `build_glossary_prompt_block(db, *, market_id, source_text)`; `list_terms(db, *, market_id=None, scope="all", search=None)`; `create_term(db, user_id, payload)`; `update_term(db, term_id, payload)`; `delete_term(db, term_id)`.

- [ ] **Step 1: Viết test** với SQLite tạm (theo cách các test cùng file đang dựng DB):

```python
def test_glossary_is_shared_between_members(): ...
    # A creates global 林动 -> Lam Dong; B lists, edits, cannot add a duplicate (409)
def test_prompt_uses_terms_from_every_member(): ...
    block, count = await build_glossary_prompt_block(db, market_id=kr.id, source_text="林动")
    assert count == 1 and "Lam Dong" in block
def test_member_opens_narration_and_render_of_shared_market(): ...
    # market.user_id = A, profile = B -> both contexts return the market, no 404
```

- [ ] **Step 2:** Chạy file test. Expected: test mới FAIL.
- [ ] **Step 3: Sửa.** Bỏ mọi điều kiện `user_id` khi đọc, sửa, kiểm tra trùng; `user_id` của thuật ngữ mới là người tạo. Hai context chỉ còn báo 404 khi không có video hoặc thị trường (giữ điều kiện `not is_sqlite and task.user_id != profile.id`). Danh sách job render lấy mọi `Market.id`.
- [ ] **Step 4:** Chạy file test cùng `backend/tests/modules/{narration,render,translation}`. Expected: PASS.
- [ ] **Step 5:** `grep -rnE "Market\.user_id|market\.user_id|GlossaryTerm\.user_id" backend/app --include=*.py`. Expected: chỉ còn chỗ kiểm tra bản tạm tắt của chính người tạo trong `create_market`.
- [ ] **Step 6: Commit** `feat(glossary): share glossary, narration and render across members`

### Task 4: Khóa API chỉ từ `.env`

**Files:**
- Modify: `backend/app/modules/markets/market_service.py`, `backend/app/modules/markets/router.py`, `backend/app/schemas/market.py`, `backend/app/modules/narration/narration.py` (188-196), `backend/app/modules/narration/narration_draft.py` (134-138)
- Modify giao diện: `GeminiTtsConnectionFields.tsx`, `OmnivoiceConnectionFields.tsx`, `TranslationProviderChain.tsx`, `SharedConfigSection.tsx`, `MarketsWorkspace.tsx`, `hooks/useGlobalConfigActions.ts`, `hooks/useMarketsWorkspaceState.ts`, `services/marketApi.ts`, `types/market.ts`
- Test: `backend/tests/modules/markets/test_markets_api.py`, `backend/tests/modules/narration/test_speaker_narration.py` (nếu test cũ dựa vào khóa cloud), snapshot `openapi.json`

**Interfaces:**
- Produces: `resolve_openai_api_key() -> str`, `resolve_gemini_api_key() -> str`, `resolve_omnivoice_api_key() -> str`, đều trả `settings.*`. `resolve_translation_provider_configs(config)` giữ nguyên chữ ký. API bỏ `omnivoiceApiKey`, `geminiApiKey`, `openaiApiKey` ở request; giữ `has*ApiKey` ở response.

- [ ] **Step 1: Viết test**

```python
def test_cloud_keys_are_ignored(monkeypatch):
    # config row holds keys, settings.* are ""
    body = get_config()
    assert body["hasOmnivoiceApiKey"] is body["hasGeminiApiKey"] is body["hasOpenaiApiKey"] is False

def test_config_patch_does_not_store_keys():
    patch_config({"omnivoiceApiKey": "x", "geminiApiKey": "y", "openaiApiKey": "z"})
    assert (row.omnivoice_api_key, row.gemini_api_key_encrypted, row.openai_api_key_encrypted) == ("", "", "")
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/modules/markets -q`. Expected: 2 test mới FAIL.
- [ ] **Step 3: Sửa backend.** Xóa `*_AAD`, đoạn mã hóa và giải mã khóa, tham số `override_api_key`, `override_gemini_api_key`. Cột trong `models/market.py` để nguyên. Câu lỗi mới: `"Máy này chưa có khóa Gemini. Liên hệ quản trị viên để được cấp khóa."`
- [ ] **Step 4: Sửa giao diện.** Bỏ ba ô nhập, nút "Xóa khóa đã lưu", "Hoàn tác" và state `draft*Key`, `clearOpenaiKey`. `isConfigured` chỉ còn `provider.configured`. Phần OmniVoice và Gemini TTS còn địa chỉ, mô hình và nút kiểm tra kết nối.
- [ ] **Step 5:** `grep -rnE "draft(Omnivoice|Gemini|Openai)Key|clearOpenaiKey" src/client`. Expected: rỗng.
- [ ] **Step 6:** Chạy `backend/tests/contracts` một lần để xem khác biệt chỉ gồm các trường khóa, rồi cập nhật snapshot với `UPDATE_OPENAPI_SNAPSHOT=1`.
- [ ] **Step 7:** Chạy song song: `pytest backend/tests/modules/{markets,narration,translation} backend/tests/contracts -q`; `lint-imports`; `npm run build` rồi `node --test tests/client/uiCopyGuardrail.test.js`. Expected: đạt hết.
- [ ] **Step 8: Commit** `feat(config): read API keys from the environment only`

### Task 5: Tài liệu và kiểm tra cuối

**Files:** `CHANGELOG.md`, `docs/PRD.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/architecture.md`, `.env.example`

- [ ] **Step 1:** PRD: thị trường và thuật ngữ là "đã dùng chung", khóa API nằm trên từng máy, chỉ quản trị viên xóa thị trường. STATUS: bỏ dòng "Đã chốt, chưa làm", thêm hai việc vận hành còn chờ (tắt bản trùng, xóa khóa trên cloud). decisions: khóa chỉ trong `.env`, một bản đang bật mỗi mã. `.env.example`: ghi `OMNIVOICE_API_KEY` phải giống khóa của máy chủ OmniVoice, sửa chú thích "admin setting". CHANGELOG: mục `feat/shared-markets`, có bước triển khai.
- [ ] **Step 2:** Chạy toàn bộ test bị ảnh hưởng của Task 1-4 một lần nữa, chia nhóm chạy song song. So `GN detect-changes --scope all` với danh sách file của plan.
- [ ] **Step 3:** Review độc lập cả nhánh (Opus), sửa lỗi quan trọng.
- [ ] **Step 4: Commit** `docs: record shared markets and env-only keys`

## Sau khi merge (cần người dùng)

1. Mỗi máy: `.env` có `OMNIVOICE_API_KEY` nếu máy chủ OmniVoice đặt khóa. Pull `dev`, khởi động lại.
2. Tạo giọng xong các video đang duyệt dở.
3. Tắt 4 bản KR, PH cũ (hỏi riêng).
4. Từng máy bấm quét lại thư mục dữ liệu.
5. Xóa khóa OmniVoice trên cloud (hỏi riêng).
