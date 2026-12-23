# Dark mode mặc định và TransVoice làm tab chính: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/` mở TransVoice, TransVoice đứng đầu thanh bên; giao diện mặc định tối, có nút Sáng/Tối trong Cài đặt, nhớ theo máy.

**Architecture:** Chế độ được biểu diễn bằng class `dark` trên `<html>`. Biến màu chung (`--bg-canvas`...) có bộ giá trị tối trong `html.dark`. Các họ màu cố định của Tailwind được thay bằng biến `--c-<họ>-<độ đậm>` (dạng `R G B`, hỗ trợ `/opacity`); `html.dark` đảo thang. Một module nhỏ `theme.ts` đọc/ghi localStorage và đặt class; một đoạn script inline trong `index.html` đặt class trước khi React chạy.

**Tech Stack:** React 19, Tailwind 3.4, Vite, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-23-dark-mode-transvoice-home-design.md`

## Phạm vi

| | |
| --- | --- |
| Số file sửa | Khoảng 14: 2 tạo mới (`src/client/utils/theme.ts`, `tests/client/theme.test.js`), sửa `router.ts`, `router.test.js`, `Sidebar.tsx`, `tailwind.config.js`, `styles/index.css`, `index.html`, `SettingsWorkspace.tsx`, khoảng 6 component dùng màu trung tính sáng (danh sách ở Task 3), `CHANGELOG.md`, `docs/STATUS.md` |
| Phần bị ảnh hưởng | Chỉ giao diện: điều hướng mặc định, màu toàn app. Backend không đổi |
| Rủi ro | Trung bình thấp. Màu một số chỗ có thể trông lạ ở chế độ tối (cần nhìn bằng mắt). Đổi `/` ảnh hưởng ai đang đánh dấu địa chỉ gốc để vào Research (vẫn có `/research`) |
| Test | `node --test tests/client/router.test.js tests/client/theme.test.js tests/client/uiCopyGuardrail.test.js`, `npm run build`. Xem bằng trình duyệt cả hai chế độ (bước 4, 4 bước TransVoice, Cài đặt, Thị trường, Nhật ký) |

## Global Constraints

- Lần đầu (chưa có lựa chọn lưu): tối. Khóa localStorage: `nozvi.theme`, giá trị `"dark"` hoặc `"light"`. Giá trị khác hoặc lỗi đọc localStorage: coi như chưa chọn (tối).
- Không theo chế độ của hệ điều hành. Không lưu lên cloud.
- Chữ giao diện tiếng Việt tự nhiên, không emoji, không thuật ngữ nội bộ.
- Không thêm `dark:` vào component. Giao diện sáng giữ nguyên màu hiện tại.
- Họ màu chuyển thành biến: `emerald, amber, red, rose, indigo, sky, blue, teal, violet`. Không chuyển `slate, gray, white, black` (đang dùng cho khung tối cố định như khung video, console).

## Review Focus

1. localStorage bị chặn hoặc ném lỗi: app vẫn mở được ở chế độ tối, nút chuyển vẫn đổi được trong phiên. (Test ở Task 2.)
2. Class có độ mờ như `bg-indigo-500/10`, `border-emerald-200/60`: vẫn có màu sau khi đổi sang biến. (Kiểm tra bằng build ở Task 3: grep CSS đầu ra.)
3. Địa chỉ cũ `/?workspace=research` và `/research`: vẫn vào Research. (Test ở Task 1.)
4. Nút màu có chữ trắng (`bg-indigo-600 text-white`, `bg-emerald-500`): vẫn đủ tương phản ở chế độ tối, vì 500/600 không bị đảo. (Xem bằng mắt ở Task 4.)
5. Script inline trong `index.html` và `theme.ts` dùng cùng khóa và cùng quy tắc mặc định. (Test ở Task 2 kiểm tra `index.html` chứa đúng khóa `nozvi.theme`.)

---

### Task 1: TransVoice làm tab chính

**Files:**
- Modify: `src/client/utils/router.ts`, `src/client/components/layout/Sidebar.tsx`
- Test: `tests/client/router.test.js`

- [ ] **Step 1: Sửa test** `router.test.js` dòng `parseAppRoute("/")` thành `{ workspace: "transvoice", pipelineStep: 1 }`; thêm assert `parseAppRoute("/research")` là research và `parseAppRoute("/", "?workspace=research")` là research. Nếu có test `buildRoutePath("transvoice", 1)` thì giữ `/srt`.
- [ ] **Step 2:** `node --test tests/client/router.test.js`. Expected: fail ở assert `/`.
- [ ] **Step 3:** Trong `PATH_TO_ROUTE`, `"/"` thành `{ workspace: "transvoice", pipelineStep: 1 }`. `resolveInitialRoute` trong `AuthContext.tsx` đã mặc định transvoice, không đổi. Trong `Sidebar.tsx`, đưa mục `transvoice` lên trước `research`.
- [ ] **Step 4:** `node --test tests/client/router.test.js`. Expected: pass.
- [ ] **Step 5: Commit** `feat(ui): open TransVoice by default`.

### Task 2: Module chế độ sáng/tối

**Files:**
- Create: `src/client/utils/theme.ts`, `tests/client/theme.test.js`
- Modify: `src/client/index.html`

**Interfaces:**
- Produces (trong `theme.ts`):
  - `export type ThemeMode = "dark" | "light"`
  - `export const THEME_STORAGE_KEY = "nozvi.theme"`
  - `export function readStoredTheme(storage?: Pick<Storage, "getItem"> | null): ThemeMode` (mặc định `"dark"`, bắt lỗi)
  - `export function applyTheme(mode: ThemeMode, root?: { classList: DOMTokenList-like }): void` (thêm/bỏ class `dark`, đặt `style.colorScheme`)
  - `export function saveTheme(mode: ThemeMode, storage?: Pick<Storage, "setItem"> | null): void` (bắt lỗi, không ném)
  - `export function useTheme(): [ThemeMode, (mode: ThemeMode) => void]` (state khởi tạo từ `readStoredTheme()`, setter gọi `applyTheme` + `saveTheme`)

- [ ] **Step 1: Viết test** `tests/client/theme.test.js` (import `../../src/client/utils/theme.ts` như các test khác):
  - `readStoredTheme` với storage rỗng là `"dark"`; với `"light"` là `"light"`; với `"blue"` là `"dark"`; với storage ném lỗi là `"dark"`; với `null` là `"dark"`.
  - `applyTheme("dark", fakeRoot)` thêm `dark`, `applyTheme("light", fakeRoot)` bỏ `dark` (fake root có `classList.add/remove/toggle` và `style`).
  - `saveTheme` với storage ném lỗi không ném.
  - `index.html` (đọc file) chứa chuỗi `nozvi.theme` và chuỗi `classList.add("dark")`.
- [ ] **Step 2:** `node --test tests/client/theme.test.js`. Expected: fail (module chưa có).
- [ ] **Step 3:** Viết `theme.ts` theo Interfaces. Trong `index.html`, thêm vào `<head>` trước stylesheet một `<script>` inline: đọc `localStorage.getItem("nozvi.theme")` trong `try`, nếu khác `"light"` thì `document.documentElement.classList.add("dark")` và `colorScheme = "dark"`. Đổi `selection:bg-indigo-100 selection:text-indigo-900` của `<body>` giữ nguyên (indigo sẽ là biến ở Task 3).
- [ ] **Step 4:** `node --test tests/client/theme.test.js`. Expected: pass.
- [ ] **Step 5: Commit** `feat(ui): theme mode helper, dark by default before first paint`.

### Task 3: Bảng màu tối

**Files:**
- Modify: `tailwind.config.js`, `src/client/styles/index.css`
- Modify (màu trung tính sáng sang biến chung): `HardwareSettingsField.tsx:197` (`bg-white` thành `bg-surface`), `SrtCompareModal.tsx:752` (`bg-white`), `SystemLogsWorkspace.tsx:125`, `MarketList.tsx:140`, `VoiceSampleEditor.tsx:418`, `narrationModel.ts:171` (`border-slate-200` thành `border-subtle`), `avatarUtils.ts:33-35` (`bg-slate-200`/`border-slate-300` thành `bg-elevated`/`border-strong`). Chỉ đổi khi chỗ đó là nền/viền sáng trên nền trang, không đổi khung tối cố định.

- [ ] **Step 1: `tailwind.config.js`:** `darkMode: "class"`. Với mỗi họ trong Global Constraints, `colors.<họ>.<độ>` = `` `rgb(var(--c-<họ>-<độ>) / <alpha-value>)` `` cho các độ 50,100,...,900,950 (tạo bằng vòng lặp). Thêm plugin `addBase` sinh `:root` với giá trị `R G B` lấy từ `tailwindcss/colors` và `html.dark` với thang đảo: độ `n` nhận màu của độ đối xứng (50 nhận 950, 100 nhận 900, 200 nhận 800, 300 nhận 700, 400 nhận 400, 500 nhận 500, 600 nhận 600, 700 nhận 300, 800 nhận 200, 900 nhận 100, 950 nhận 50). Giữ 400/500/600 để nút có chữ trắng vẫn rõ.
- [ ] **Step 2: `index.css`:** thêm khối `html.dark { ... }` cho mọi biến trong `:root` hiện có. Giá trị đề xuất: canvas `#0F1115`, surface `#171A21`, elevated `#1F232C`, selected `#262B4A`, text-primary `#E5E7EB`, text-secondary `#A1A8B3`, text-muted `#7C8490`, border-subtle `#2A2F3A`, border-strong `#3A4050`, border-focus và accent `#818CF8`, accent-hover `#A5B4FC`; các cặp metric/badge dùng nền tối của cùng tông (ví dụ velocity bg `#052E24`, text `#6EE7B7`, border `#065F46`), highlight `#854D0E`. Thêm `html { color-scheme: light; } html.dark { color-scheme: dark; }`.
- [ ] **Step 3: Đổi màu trung tính sáng** ở các file liệt kê.
- [ ] **Step 4: Build và kiểm tra CSS đầu ra**
  Run: `npm run build`
  Expected: thành công. `grep -o "html.dark{[^}]*--c-emerald-50:[^;]*" dist/**/*.css` có kết quả, và class có độ mờ (ví dụ `bg-indigo-500\/10`) xuất hiện với `rgb(var(--c-indigo-500) / .1)`.
- [ ] **Step 5:** `node --test tests/client/uiCopyGuardrail.test.js tests/client/userAvatar.test.js`. Expected: pass.
- [ ] **Step 6: Commit** `feat(ui): dark palette through CSS variables`.

### Task 4: Nút Sáng/Tối trong Cài đặt, xem bằng mắt

**Files:**
- Modify: `src/client/features/settings/components/SettingsWorkspace.tsx`

**Interfaces:**
- Consumes: `useTheme()` từ Task 2.

- [ ] **Step 1:** Trong phần mở của mục "Tùy chọn vận hành", thêm hàng đầu tiên: nhãn "Giao diện", nhóm 2 nút "Tối" / "Sáng" (`role="radiogroup"`, mỗi nút `role="radio"` và `aria-checked`), nút đang chọn dùng kiểu nút chính hiện có trong file. Bấm gọi setter của `useTheme()`. Không thêm chú thích giải thích.
- [ ] **Step 2:** `npm run build` và `node --test tests/client/uiCopyGuardrail.test.js`. Expected: pass.
- [ ] **Step 3: Xem bằng trình duyệt** (`npm run dev` hoặc app đang chạy): lần đầu mở (xóa `nozvi.theme`) là tối, không nháy trắng; `/` mở bước 1 TransVoice; chuyển Sáng/Tối trong Cài đặt đổi ngay và giữ sau khi tải lại. Xem ở chế độ tối: 4 bước TransVoice, Cài đặt, Thị trường, Nhật ký, một hộp cảnh báo amber, một badge emerald, nút chính. Chỗ nào khó đọc thì sửa màu trong `index.css`/bảng đảo, không thêm `dark:`. Ghi lại chỗ đã chỉnh.
- [ ] **Step 4: Commit** `feat(ui): light/dark switch in settings`.

### Task 5: Tài liệu

- [ ] **Step 1:** `CHANGELOG.md` mục `feat/dark-mode-transvoice-home` (đã xong, còn lại, phạm vi, kiểm tra). `docs/STATUS.md`: ghi giao diện mặc định tối, có nút Sáng/Tối trong Cài đặt, lưu theo máy; `/` mở TransVoice. Nếu `docs/architecture.md` có mục giao diện hoặc điều hướng thì cập nhật dòng tương ứng.
- [ ] **Step 2: Commit** `docs: dark mode and TransVoice home changelog and status`.

## Kiểm tra cuối

- `node --test tests/client/router.test.js tests/client/theme.test.js tests/client/uiCopyGuardrail.test.js tests/client/userAvatar.test.js`: pass.
- `npm run build`: thành công.
- `GN detect-changes --scope all` khớp danh sách file.
