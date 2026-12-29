# Phân quyền thị trường Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thành viên chỉ khởi chạy và sửa được phần việc của thị trường quản trị viên cấp; quyền và tài khoản quản lý bằng một file Google Sheet.

**Architecture:** Quyền nằm ở cột `profiles.allowed_market_ids` trên Supabase, đã được đọc sẵn ở mỗi yêu cầu. Mọi router hỏi quyền qua `shared/market_access.py`. Google Sheet gọi Edge Function `market-access`, hàm này giữ khóa toàn quyền và ghi `profiles`, `markets`, tài khoản đăng nhập.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, React 19 + TypeScript, Supabase Edge Function (Deno, không dùng thư viện), Google Apps Script. Test: pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-29-market-access-design.md`

## Phạm vi

Số file: 35 file code, nhiều hơn con số 24 trong thiết kế vì mỗi bước có nút chạy riêng trên giao diện. Hành vi không đổi so với thiết kế.

| Phần | File |
| --- | --- |
| Database, backend (17) | `alembic/versions/1002_market_access.py` (mới), `models/profile.py`, `core/database.py`, `worker/__main__.py` và `setup/launch.ps1` (câu báo "chưa nâng cấp" khi mở app; bổ sung lúc làm), `shared/market_access.py` (mới), `schemas/market.py`, `markets/router.py`, `translation/glossary_service.py`, `translation/srt_jobs_router.py`, `narration/router.py`, `render/router.py`, `pipeline/srt_router.py`, `pipeline/batches_router.py`, `pipeline/tasks_router.py`, `pipeline/transvoice_service.py`, `tests/contracts/snapshots/openapi.json` |
| Supabase, Sheet (2) | `supabase/functions/market-access/index.ts` (mới), `scripts/market_access_sheet.gs` (mới) |
| Giao diện (16) | `types/market.ts`, `utils/marketAccess.ts` (mới), `MarketCheckboxGroup.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `renderQueue/RenderQueueRow.tsx`, `NarrationPanel.tsx`, `narration/NarrationHeader.tsx`, `narration/NarrationCueRow.tsx`, `useTaskPipelineActions.ts`, `useTransVoiceWorkspaceData.ts`, `SrtJobTable.tsx`, `GlossaryManagerPanel.tsx`, `MarketsWorkspace.tsx`, `marketsWorkspace/MarketList.tsx`, `SettingsWorkspace.tsx` |

Ảnh hưởng: 4 bước, Dịch SRT, Thị trường, Cài đặt (thị trường mặc định), database chung. Rủi ro: trung bình. GitNexus không chạy được trên máy này, phạm vi được dò bằng Grep.

## Global Constraints

- Không dùng emoji. Chữ người dùng thấy là tiếng Việt; code và comment tiếng Anh. Không lộ thuật ngữ nội bộ trên giao diện.
- Câu báo 403: `Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên.`
- Quản trị viên luôn dùng được mọi thị trường. Thiếu dữ liệu quyền (`None`) thì coi là chưa được cấp.
- Không chạy migration, không gọi Supabase thật khi chưa được đồng ý riêng. Chạy test với `DATABASE_URL` giả.
- Không commit, không push: người dùng chưa yêu cầu.
- Chỉ chạy test của phần bị ảnh hưởng; toàn bộ để đến lúc merge.

## Review Focus

1. Video có thị trường không được cấp, thành viên bỏ tick hết: thị trường đó vẫn còn trên video (Task 3).
2. Thị trường vừa thêm, Sheet chưa tải lại, bấm Áp dụng: quyền của thị trường mới không đổi (Task 5, 6).
3. Đang sửa dở mà mở lại file: các ô chưa áp dụng không mất (Task 6).
4. Dòng quản trị viên bị sửa trong Sheet: bị từ chối, không khóa được chính mình (Task 5).
5. Máy cập nhật code trước khi nâng cấp database: app dừng với câu báo rõ, không lỗi đăng nhập khó hiểu (Task 1).

---

### Task 1: Cột quyền và kiểm tra phiên bản database

**Files:** Create `backend/alembic/versions/1002_market_access.py`. Modify `backend/app/models/profile.py`, `backend/app/core/database.py`. Test `backend/tests/contracts/test_alembic_baseline.py`, `backend/tests/core/test_schema_revision.py`.

**Interfaces — Produces:** `Profile.allowed_market_ids: Mapped[list[str]]` (JSON/JSONB, NOT NULL, mặc định `[]`); `database.REQUIRED_REVISION = "1002_market_access"`.

- [ ] Test: `test_the_migrations_form_one_line` (danh sách file đúng `["1001_baseline.py", "1002_market_access.py"]`, `down_revision == "1001_baseline"`); so cột model với baseline cộng `ALTER TABLE ... ADD COLUMN`; `test_existing_members_keep_every_market` (SQL có `UPDATE public.profiles`, `jsonb_agg(id::text)`, `WHERE role = 'member'`).
- [ ] Test: revision `1001_baseline` bị từ chối với `Cơ sở dữ liệu chưa được nâng cấp cho phiên bản này. Hãy báo quản trị viên.`; `0028...` và trống vẫn báo câu cũ; `1002_market_access` và `1003_a_later_change` được nhận; `REQUIRED_REVISION` khớp file migration.
- [ ] Chạy hai file test, thấy lỗi. Cài đặt. Chạy lại, đạt.

### Task 2: Luật quyền dùng chung và trang Thị trường

**Files:** Create `backend/app/shared/market_access.py`, `backend/tests/shared/test_market_access.py`. Modify `schemas/market.py`, `markets/router.py`, `translation/glossary_service.py`. Test `backend/tests/modules/markets/test_market_access_api.py`.

**Interfaces — Produces:**
- `can_use(profile: Profile, market_id: UUID | str) -> bool`
- `ensure_can_use(profile: Profile, market_ids: Iterable[UUID | str]) -> None` (ném `HTTPException(403, MARKET_NOT_GRANTED_DETAIL)`)
- `usable(profile: Profile, market_ids: Iterable[T]) -> list[T]` (giữ thứ tự)
- `glossary_service.term_market_id(db, term_id: UUID) -> UUID | None` (404 nếu không có thuật ngữ)
- `MarketResponse.can_use: bool = True`, alias `canUse`

- [ ] Test luật: quản trị viên luôn đúng; thành viên đúng với id trong danh sách (UUID và chuỗi); `None` và `[]` là không.
- [ ] Test API (qua `TestClient`, giả `get_current_profile` và service): thành viên không được cấp nhận 403 ở PATCH thị trường, 3 API ghi giọng mẫu, thêm/sửa/xóa thuật ngữ của thị trường; được cấp thì qua; thuật ngữ chung (`market_id` None) luôn qua; POST thị trường 403 với thành viên; `GET /markets` trả đủ thị trường với `canUse` đúng.
- [ ] Thấy lỗi, cài đặt, đạt.

### Task 3: Chặn ở các bước của video và trang Dịch SRT

**Files:** Modify `narration/router.py`, `render/router.py`, `pipeline/{srt_router,batches_router,tasks_router,transvoice_service}.py`, `translation/srt_jobs_router.py`, `snapshots/openapi.json`. Test `backend/tests/integration/test_market_access_steps.py`.

**Interfaces — Consumes:** Task 2. **Produces:** `transvoice_service.update_task(profile: Profile, task_id, payload, db, *, background_tasks=None)`; `narration.router.editable_context`, `render.router._load_editable_context` (trả đúng giá trị của `context`, `_load_context`).

- [ ] Test 403 cho thành viên không được cấp và qua cho người được cấp: tạo lượt Drive, init tải lên, dịch đích danh, `voice`/`prepare`/`save`/`generate`, render, đặt lại render, dịch file SRT. Test vẫn mở: GET lời đọc, dừng, xem trước, tải.
- [ ] Test dịch không nêu thị trường trên video KR+JP, chỉ có KR: chỉ KR chạy; không còn thị trường nào thì 403. Render hàng loạt: chỉ KR.
- [ ] Test đổi thị trường của video (`update_task`): thêm JP không được cấp thì 403; gửi `[]` hoặc `[KR]` khi video có JP thì JP còn nguyên và việc dịch JP không bị dừng; quản trị viên bỏ được JP.
- [ ] Thấy lỗi, cài đặt, đạt. Cập nhật snapshot OpenAPI, xem diff chỉ có `canUse`.

### Task 4: Giao diện

**Files:** 16 file ở bảng Phạm vi. Test `tests/client/marketAccess.test.js`.

**Interfaces — Produces** (`src/client/utils/marketAccess.ts`):
- `canUseMarket(markets: Market[], id: string): boolean` (id lạ là không)
- `usableMarketIds(markets: Market[], ids: string[]): string[]`
- `selectableMarkets(markets: Market[], selectedIds: string[]): Market[]` (được cấp, hoặc đang được chọn)
- `clearSelection(markets: Market[], selectedIds: string[], idsToClear: string[]): string[]` (không bỏ thị trường bị khóa)

- [ ] Test 4 hàm: id bị khóa không mất khi bỏ chọn; thị trường không được cấp chỉ hiện khi đang được chọn.
- [ ] Ô chọn dùng `selectableMarkets`, khóa dòng không được cấp; "Chọn tất cả" chỉ thêm thị trường được cấp. Không có gì để chọn thì ghi `Bạn chưa được cấp thị trường nào.`
- [ ] Bước 2, 3, 4: nút chạy theo thị trường được cấp đầu tiên, không có thì khóa với tooltip là câu báo 403. Nút "Dịch" của cả video chỉ gửi thị trường được cấp.
- [ ] Bảng duyệt lời đọc: khóa phân tích, lưu, tạo giọng và ô sửa; nghe vẫn dùng được.
- [ ] Trang Thị trường: nút thêm chỉ hiện với quản trị viên, dòng không được cấp không mở được. Thuật ngữ và thị trường mặc định ở Cài đặt chỉ cho chọn thị trường được cấp.
- [ ] Chạy test, `uiCopyGuardrail`, `srtJobs`, `marketForm` và build.

### Task 5: Hàm trên Supabase

**Files:** Create `supabase/functions/market-access/index.ts`. Test `tests/client/marketAccessFunction.test.js`.

**Interfaces — Produces:** `handle(req: Request, env: Env, fetchFn: typeof fetch): Promise<Response>`, với `Env = { url, secretKey, accessSecret }`. Một file, không import, để dán được vào trang Supabase. POST, header `x-access-secret`.
- `{action:"list"}` trả `{accounts:[{email,fullName,role,isActive,createdAt,marketIds}], markets:[{id,code,name,targetLanguage,isActive}]}`
- `{action:"apply", accounts:[{email,fullName?,password?,isActive?}], grants:[{email,columns,granted}], markets:[{id,isActive}]}` trả `{accounts,grants,markets}`, mỗi dòng `{key,ok,message}`

- [ ] Test (fetch giả): sai mã, thiếu mã, mã ngắn hơn 32 ký tự thì 401 và không gọi ra ngoài; tạo tài khoản gửi `email_confirm: true` và không bao giờ gửi vai trò; mật khẩu dưới 8 ký tự bị từ chối tại chỗ; dòng quản trị viên bị từ chối cả ba loại sửa; quyền mới giữ thị trường ngoài `columns`; id thị trường lạ bị từ chối; một dòng lỗi không chặn dòng sau; phản hồi và log không chứa mật khẩu hay khóa.
- [ ] Thấy lỗi, cài đặt, đạt.

### Task 6: Google Sheet

**Files:** Create `scripts/market_access_sheet.gs`. Test `tests/client/marketAccessSheet.test.js` (nạp file bằng `node:vm`).

**Interfaces — Consumes:** Task 5. **Produces** các hàm thuần:
- `computeChanges_(current, snapshot)` trả `{payload, log}`, chỉ gồm ô khác bản đã tải; quyền gửi `columns` là các cột đã đổi
- `mergeState_(server, snapshot, current)` trả bảng để vẽ, giữ ô sửa dở, ghi chú và dòng mới chưa áp dụng

Trang Phân quyền: hàng 1 ẩn chứa id thị trường, hàng 2 là tiêu đề. Bản đã tải nằm ở trang ẩn `_dulieu`, không chứa mật khẩu.

- [ ] Test: không sửa gì thì không gửi gì; cột mới không bị tính là thay đổi; ô sửa dở còn nguyên sau khi tải lại; đổi mã giữ quyền; xóa thị trường thì mất cột; `log` không có mật khẩu; tên bắt đầu bằng `=` được ghi dạng chữ.
- [ ] Viết menu Thiết lập, Tải danh sách, Áp dụng (khóa chạy trùng bằng `LockService`, hỏi xác nhận kèm tóm tắt, xóa ô mật khẩu khi thành công).

### Task 7: Tài liệu và kiểm tra cuối

**Files:** `README.md` (cách cài), `CHANGELOG.md`, `docs/{STATUS,architecture,decisions,PRD}.md`, spec (số file).

- [ ] Cập nhật tài liệu. Chạy lại test phần bị ảnh hưởng, `lint-imports`, build. Một reviewer độc lập đọc toàn bộ diff, sửa lỗi quan trọng.
