# Dọn bảng và cột chết trên Supabase (bước 1): plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thêm migration `0029` xóa `transvoice_videos`, `transvoice_upload_sessions`, cột `transvoice_event_logs.video_id`, cột `profiles.hardware_mode`, và bỏ cột đó khỏi model `Profile`.

**Architecture:** Một migration Alembic thuần (không đổi hành vi app). Test kiểm tra bằng cách sinh SQL ở chế độ offline, không kết nối Supabase. Sao lưu là script một lần ngoài repo, chạy khi triển khai.

**Tech Stack:** Alembic, SQLAlchemy 2, pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-supabase-drop-dead-tables-design.md`

## Global Constraints

- Không chạy `alembic upgrade/downgrade` trên Supabase và không ghi dữ liệu khi chưa được người dùng đồng ý riêng.
- Test migration không được mở kết nối cơ sở dữ liệu.
- `upgrade` dùng `IF EXISTS` cho mọi lệnh xóa.
- Không emoji. Comment và code tiếng Anh, tài liệu tiếng Việt.
- Không commit khi chưa được yêu cầu.

## Phạm vi ảnh hưởng

- **Số file: 7 sửa hoặc tạo** (không tính spec và plan):
  - Tạo `backend/alembic/versions/0029_drop_dead_tables.py`
  - Tạo `backend/tests/contracts/test_alembic_0029_drop_dead_tables.py`
  - Sửa `backend/app/models/profile.py`
  - Sửa `backend/tests/contracts/test_alembic_0001_profiles_contract.py`
  - Sửa `backend/tests/shared/test_hardware_policy.py`
  - Sửa `.gitignore` (thêm `backups/`)
  - Sửa tài liệu: `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`
- **Phần bị ảnh hưởng:** model `Profile` (đăng nhập, `get_current_profile`, mọi nơi đọc hồ sơ). Không code nào đọc `Profile.hardware_mode` (đã Grep `backend/app`). Không model nào có `transvoice_videos`, `transvoice_upload_sessions`, `TransvoiceEventLog.video_id`.
- **Rủi ro:** thấp trong code. Rủi ro triển khai: máy chạy code cũ sẽ lỗi khi đọc hồ sơ sau khi migration chạy (xem mục Triển khai).
- **Test sẽ chạy:** `backend/tests/contracts`, `backend/tests/shared/test_hardware_policy.py`, `backend/tests/modules/auth`.

## Review Focus

- Cơ sở dữ liệu mới dựng từ `0001` đến `0028` không có hai bảng `transvoice_*`: `upgrade` phải không lỗi (dùng `IF EXISTS`).
- Thứ tự xóa: khóa ngoại và cột `video_id` trước, `transvoice_upload_sessions` trước `transvoice_videos`, ràng buộc trước cột `hardware_mode`.
- `downgrade` dựng lại `hardware_mode` với `NOT NULL DEFAULT 'balanced'` để các dòng có sẵn hợp lệ.
- Chuỗi migration chỉ có một đầu (`0029`), không phân nhánh.

---

### Task 1: Bỏ `hardware_mode` khỏi model `Profile`

**Files:**
- Modify: `backend/app/models/profile.py`
- Modify: `backend/tests/contracts/test_alembic_0001_profiles_contract.py`
- Modify: `backend/tests/shared/test_hardware_policy.py`

- [ ] **Step 1: Sửa test hợp đồng cho thất bại**: trong `test_profile_orm_model_matches_contract_without_avatar_url`, bỏ `"hardware_mode"` khỏi `expected_columns` và thêm `assert "hardware_mode" not in column_names` cùng comment `# dropped by migration 0029_drop_dead_tables`.
- [ ] **Step 2: Chạy** `.venv/Scripts/python -m pytest backend/tests/contracts/test_alembic_0001_profiles_contract.py -q`. Expected: FAIL ở test trên.
- [ ] **Step 3: Sửa model**: xóa `CheckConstraint(... name="ck_profiles_hardware_mode")` và cột `hardware_mode` trong `Profile`. Bỏ import nào thành thừa (`text` nếu không còn dùng).
- [ ] **Step 4: Sửa `test_hardware_settings_api_get_and_put`**: bỏ `hardware_mode="balanced"` khỏi `fake_profile` và dòng `assert fake_profile.hardware_mode == "balanced"`. Giữ `assert commits["count"] == 0`.
- [ ] **Step 5: Chạy** `.venv/Scripts/python -m pytest backend/tests/contracts/test_alembic_0001_profiles_contract.py backend/tests/shared/test_hardware_policy.py -q`. Expected: PASS.

### Task 2: Migration `0029_drop_dead_tables`

**Files:**
- Create: `backend/tests/contracts/test_alembic_0029_drop_dead_tables.py`
- Create: `backend/alembic/versions/0029_drop_dead_tables.py`

**Interfaces:**
- Produces: `revision = "0029_drop_dead_tables"`, `down_revision = "0028_remove_edge_tts_default"`, `upgrade() -> None`, `downgrade() -> None`.

- [ ] **Step 1: Viết test**. Nạp module bằng `importlib.util.spec_from_file_location` (như test `0001`). Helper `_render_sql(fn) -> str`: tạo `MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": io.StringIO()})`, chạy `fn()` trong `Operations.context(ctx)`, trả nội dung buffer. Các test:
  - `test_0029_follows_0028_and_is_the_only_head`: `revision`, `down_revision` đúng; không file nào khác trong `versions/` có `down_revision = "0028_remove_edge_tts_default"` hoặc `"0029_drop_dead_tables"` (đọc text bằng Grep-like trên nguồn).
  - `test_0029_upgrade_drops_dead_objects_in_safe_order`: SQL chứa (không phân biệt hoa thường) `DROP COLUMN IF EXISTS video_id`, `DROP TABLE IF EXISTS public.transvoice_upload_sessions`, `DROP TABLE IF EXISTS public.transvoice_videos`, `DROP CONSTRAINT IF EXISTS ck_profiles_hardware_mode`, `DROP COLUMN IF EXISTS hardware_mode`; vị trí `video_id` < `transvoice_upload_sessions` < `transvoice_videos`, và ràng buộc < cột `hardware_mode`.
  - `test_0029_downgrade_restores_structure`: SQL chứa `CREATE TABLE public.transvoice_videos`, `CREATE TABLE public.transvoice_upload_sessions`, `ADD COLUMN video_id`, `ADD COLUMN hardware_mode`, `DEFAULT 'balanced'`, `ck_profiles_hardware_mode`; `transvoice_videos` được tạo trước `transvoice_upload_sessions`.
- [ ] **Step 2: Chạy** `.venv/Scripts/python -m pytest backend/tests/contracts/test_alembic_0029_drop_dead_tables.py -q`. Expected: FAIL (file migration chưa có).
- [ ] **Step 3: Viết migration**. `upgrade` dùng `op.execute` với SQL thô có `IF EXISTS` theo đúng thứ tự trên (cột `video_id` dùng `ALTER TABLE public.transvoice_event_logs DROP COLUMN IF EXISTS video_id`, khóa ngoại tự rơi theo cột). `downgrade` dựng lại theo cấu trúc trong spec, các cột lấy đúng kiểu đọc được ngày 2026-12-22:
  - `transvoice_videos`: `id uuid PK`, `created_by uuid FK profiles(id)`, `title text NOT NULL`, `source_type text NOT NULL`, `source_url text`, `gdrive_file_id text`, `storage_path text`, `file_size_bytes bigint`, `duration_seconds double precision`, `upload_status text NOT NULL`, `srt_status text NOT NULL`, `srt_progress smallint NOT NULL`, `srt_stage_label text`, `srt_language text`, `srt_content text`, `srt_file_path text`, `srt_segment_count integer NOT NULL`, `retry_count smallint NOT NULL`, `last_checkpoint jsonb`, `error_message text`, `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at timestamptz NOT NULL DEFAULT now()`.
  - `transvoice_upload_sessions`: `id uuid PK`, `video_id uuid NOT NULL FK transvoice_videos(id) ON DELETE CASCADE`, `filename text NOT NULL`, `total_size_bytes bigint NOT NULL`, `chunk_size_bytes integer NOT NULL`, `total_chunks integer NOT NULL`, `uploaded_chunks jsonb NOT NULL`, `status text NOT NULL`, `expires_at timestamptz NOT NULL`, `created_at`, `updated_at` như trên.
  - `transvoice_event_logs.video_id uuid` FK `transvoice_videos(id) ON DELETE SET NULL`.
  - `profiles.hardware_mode text NOT NULL DEFAULT 'balanced'` và ràng buộc `hardware_mode IN ('max', 'balanced', 'light')`.
  Docstring ghi: dữ liệu không tự về khi downgrade, xem file sao lưu.
- [ ] **Step 4: Chạy** lệnh ở Step 2. Expected: PASS.
- [ ] **Step 5: Chạy** `.venv/Scripts/python -m pytest backend/tests/contracts backend/tests/shared/test_hardware_policy.py backend/tests/modules/auth -q`. Expected: PASS.

### Task 3: Tài liệu và `.gitignore`

**Files:** `.gitignore`, `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`

- [ ] **Step 1:** thêm dòng `backups/` vào `.gitignore`.
- [ ] **Step 2:** CHANGELOG: mục `feat/supabase-drop-dead-tables`, trạng thái "Chờ merge", ghi phần đã xong, thứ tự triển khai, phần còn lại (bước 2: bỏ chế độ `postgres`).
- [ ] **Step 3:** STATUS: nhánh đang làm, và nợ kỹ thuật "5 bảng xử lý cũ trên Supabase, chờ bước 2".
- [ ] **Step 4:** decisions: một dòng "Xóa hẳn bảng chết, sao lưu JSON ngoài repo, thay vì dời sang schema `archive`".
- [ ] **Step 5:** `GN detect-changes --scope all`, so với danh sách file ở trên. Không commit khi chưa được yêu cầu.

## Triển khai (sau merge, từng bước hỏi người dùng)

1. Merge `feat/hardware-modes-local`, rồi nhánh này vào dev, push.
2. Mọi máy kéo dev và khởi động lại.
3. Chạy script sao lưu (chỉ đọc) ra `backups/2026-12-22-supabase-dead-tables.json`. Kiểm tra: 18 dòng `transvoice_videos`, 0 dòng `transvoice_upload_sessions`, 44 cặp `video_id`, 3 cặp `hardware_mode`.
4. Hỏi người dùng, rồi chạy `.venv/Scripts/alembic upgrade head`. Kiểm tra lại bằng truy vấn chỉ đọc: hai bảng và hai cột đã mất, `alembic_version` là `0029_drop_dead_tables`.
