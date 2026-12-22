# Chọn tách âm riêng cho từng video: plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cho phép mỗi video chọn riêng tách âm 2 lớp hoặc 3 lớp, lưu trong `render_overrides`.

**Architecture:** Thêm khóa `separationMode` vào danh sách chỉnh riêng ở backend (chuẩn hóa, schema). Frontend thêm ô chọn theo mẫu ô "Che chữ gốc", với hàm dựng lựa chọn tách riêng để test được.

**Tech Stack:** FastAPI, Pydantic, React 19, TypeScript, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-22-per-video-separation-design.md`

## Global Constraints

- Giá trị hợp lệ: `fast_2stem`, `cinematic_3stem`. Giá trị khác bị bỏ khi chuẩn hóa.
- Nhãn: `Theo Cài đặt (2 lớp)` hoặc `Theo Cài đặt (3 lớp)`, `2 lớp`, `3 lớp`. Ô có `aria-label` `Tách âm cho <tên file>`.
- Không đổi DB. Đổi API có chủ ý: cập nhật snapshot OpenAPI.
- Không commit khi chưa được yêu cầu.

## Phạm vi ảnh hưởng

- **Số file: 10** (7 code, 1 file mới, 2 test) cộng tài liệu:
  - Sửa `backend/app/modules/render/render_config.py`, `backend/app/schemas/render.py`, `backend/tests/contracts/snapshots/openapi.json`
  - Sửa `src/client/types/render.ts`, `src/client/features/transvoice/hooks/useRenderQueueOverrides.ts`, `src/client/features/transvoice/components/renderQueue/RenderQueueOverrideControls.tsx`, `src/client/features/transvoice/components/RenderQueueTable.tsx` (truyền cờ cảnh báo)
  - Tạo `src/client/utils/renderSeparationOptions.ts`, `tests/client/renderSeparationOptions.test.js`
  - Sửa test `backend/tests/modules/render/test_render_quality.py`
  - Tài liệu: `CHANGELOG.md`, `docs/STATUS.md`, `docs/nozvi-pipeline.md`
- **Phần bị ảnh hưởng:** API chỉnh riêng (`GET/PUT/DELETE` overrides), render đầy đủ và bản xem trước (đều đi qua `apply_task_render_overrides`), hàng đợi render ở bước 4.
- **Rủi ro:** thấp. Lõi render đã đọc `separationMode` sau khi đè (`video_renderer.py:273`).
- **Test sẽ chạy:** `backend/tests/modules/render`, `backend/tests/contracts`, `node --test tests/client/renderSeparationOptions.test.js tests/client/renderMaskOptions.test.js tests/client/sep3Status.test.js tests/client/uiCopyGuardrail.test.js`, `npm run build`.

## Review Focus

- Video có override `separationMode` nhưng dịch vụ 3 lớp đã tắt: lựa chọn hiện tại vẫn hiển thị (không bị khóa mất), render tự dùng 2 lớp như hiện nay.
- Xóa hết lựa chọn riêng (mọi ô về "Theo Cài đặt") phải gọi DELETE, không lưu `{}`.
- Đổi một ô không làm mất giá trị các ô khác (`separationMode` phải đi qua `cleaned` trong `saveTaskOverrides`).
- Override 3 lớp làm render chọn 3 lớp dù job chung là 2 lớp.

---

### Task 1: Backend nhận `separationMode` riêng từng video

**Files:** `backend/app/modules/render/render_config.py`, `backend/app/schemas/render.py`, `backend/tests/modules/render/test_render_quality.py`, `backend/tests/contracts/snapshots/openapi.json`

- [ ] **Step 1: Viết test thất bại** trong `test_render_quality.py`:
  - `test_task_override_separation_mode_wins_over_job_config`: `apply_task_render_overrides({"separationMode": "fast_2stem"}, {"separationMode": "cinematic_3stem"})["separationMode"] == "cinematic_3stem"`; `normalize_task_render_overrides({"separationMode": "demucs"}) == {}`; `normalize_task_render_overrides({"separation_mode": "fast_2stem"}) == {"separationMode": "fast_2stem"}`; `TaskRenderOverrides(separation_mode="cinematic_3stem").to_storage() == {"separationMode": "cinematic_3stem"}`.
  - Trong `test_task_overrides_endpoints_roundtrip`, thêm một PUT với `separation_mode="cinematic_3stem"` và kiểm `task.render_overrides["separationMode"] == "cinematic_3stem"`.
- [ ] **Step 2: Chạy** `.venv/Scripts/python -m pytest backend/tests/modules/render/test_render_quality.py -q`. Expected: FAIL ở 2 test trên.
- [ ] **Step 3: Sửa code.** Thêm `"separationMode"` vào `TASK_RENDER_OVERRIDE_KEYS`; trong `normalize_task_render_overrides` nhận `separationMode` hoặc `separation_mode` thuộc `("fast_2stem", "cinematic_3stem")`. Trong `TaskRenderOverrides` thêm `separation_mode: SeparationMode | None` (alias `separationMode`/`separation_mode`, serialization `separationMode`).
- [ ] **Step 4: Chạy** lệnh ở Step 2. Expected: PASS.
- [ ] **Step 5: Cập nhật snapshot**: `UPDATE_OPENAPI_SNAPSHOT=1 .venv/Scripts/python -m pytest backend/tests/contracts/test_openapi_snapshot.py -q`, rồi `git diff --stat backend/tests/contracts/snapshots/openapi.json`. Expected: chỉ thêm trường `separationMode` trong `TaskRenderOverrides`.
- [ ] **Step 6: Chạy** `.venv/Scripts/python -m pytest backend/tests/modules/render backend/tests/contracts -q`. Expected: PASS.

### Task 2: Hàm dựng lựa chọn tách âm

**Files:** Create `src/client/utils/renderSeparationOptions.ts`, `tests/client/renderSeparationOptions.test.js`

**Interfaces:**
- Produces: `buildSeparationOptions(globalMode: SeparationMode, opts: { sep3Selectable: boolean; current: SeparationMode | null }): SeparationOption[]` với `SeparationOption = { value: SeparationMode | ""; label: string; disabled: boolean }`; `separationOverrideFromSelect(value: string): SeparationMode | null`.

- [ ] **Step 1: Viết test** (mẫu `renderMaskOptions.test.js`):
  - `buildSeparationOptions("fast_2stem", { sep3Selectable: true, current: null })` trả đúng 3 mục, nhãn `Theo Cài đặt (2 lớp)`, `2 lớp`, `3 lớp`, không mục nào bị khóa.
  - `sep3Selectable: false, current: null`: mục `cinematic_3stem` có `disabled: true`.
  - `sep3Selectable: false, current: "cinematic_3stem"`: mục đó `disabled: false`.
  - `globalMode: "cinematic_3stem"` cho nhãn đầu `Theo Cài đặt (3 lớp)`.
  - `separationOverrideFromSelect("")` là `null`, `("cinematic_3stem")` trả chính nó, `("x")` là `null`.
- [ ] **Step 2: Chạy** `node --test tests/client/renderSeparationOptions.test.js`. Expected: FAIL (chưa có module).
- [ ] **Step 3: Viết** `renderSeparationOptions.ts` theo mẫu `renderMaskOptions.ts`.
- [ ] **Step 4: Chạy** lệnh ở Step 2. Expected: PASS.

### Task 3: Ô chọn trên hàng đợi render và cảnh báo

**Files:** `src/client/types/render.ts`, `useRenderQueueOverrides.ts`, `RenderQueueOverrideControls.tsx`, `RenderQueueTable.tsx`

- [ ] **Step 1:** `TaskRenderOverrides` thêm `separationMode?: SeparationMode | null`.
- [ ] **Step 2:** `saveTaskOverrides`: thêm `separationMode: next.separationMode ?? null` vào `cleaned` và vào điều kiện `isEmpty`.
- [ ] **Step 3:** `RenderQueueOverrideControls`: thêm prop `sep3Selectable: boolean`; ô `<select>` `aria-label="Tách âm cho {task.fileName}"`, `title="Cách tách âm nền của video này khi render"`, giá trị `taskOverrides?.separationMode ?? ""`, khóa khi `isSavingOverride || hasAnyActive`, lựa chọn từ `buildSeparationOptions(subtitleConfig.separationMode ?? "fast_2stem", {...})`, khi đổi gọi `saveTaskOverrides(task, {...(taskOverrides ?? {}), separationMode: separationOverrideFromSelect(value)})`. Đặt ngay sau ô "Che chữ gốc". Truyền `sep3Selectable` từ nơi đang có `sep3Status` (qua `RenderQueueRow` nếu cần).
- [ ] **Step 4:** Cảnh báo: thêm prop cho `RenderQueueConfigNotices` (vd. `anyTaskUses3Stem: boolean`), tính trong `RenderQueueTable` từ các task đang hiển thị qua `getTaskEffectiveOverrides`; cảnh báo hiện khi Cài đặt là 3 lớp hoặc cờ này đúng.
- [ ] **Step 5: Chạy** `npm run build` và `node --test tests/client/renderSeparationOptions.test.js tests/client/renderMaskOptions.test.js tests/client/sep3Status.test.js tests/client/uiCopyGuardrail.test.js`. Expected: build 0 lỗi, test PASS.
- [ ] **Step 6: Thử trên trình duyệt** nếu app đang chạy: chọn 3 lớp cho một video, tải lại trang, lựa chọn còn đó; về "Theo Cài đặt" thì xóa lựa chọn riêng.

### Task 4: Tài liệu và kiểm tra cuối

- [ ] CHANGELOG mục `feat/per-video-separation` (Chờ merge); STATUS dòng nhánh và ghi chú tính năng; `nozvi-pipeline.md` mục tách âm nền: chọn riêng từng video ở bước 4.
- [ ] `GN detect-changes --scope all`, so với danh sách file. Nếu phải sửa thêm file (vd. `RenderQueueRow.tsx`, `RenderQueueSections.tsx`), ghi vào CHANGELOG.
- [ ] Review độc lập toàn nhánh. Không commit khi chưa được yêu cầu.
