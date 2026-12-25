# Chọn file khi xóa video, nút dọn cache: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Popup "Xóa" cho chọn từng file, trạng thái các bước luôn đúng với file còn lại, và một nút dọn cache trong Cài đặt.

**Architecture:** Module mới `pipeline/video_files.py` liệt kê và xóa file, cập nhật trạng thái trong SQLite trên máy. Luồng xóa toàn bộ giữ nguyên. Một popup dùng chung thay hộp xác nhận ở 4 bảng. Nút dọn cache gọi một endpoint riêng, dùng lại `disk_cleaner.run_cleanup`.

**Tech Stack:** FastAPI, SQLAlchemy async (SQLite), React 19, pytest, node:test, Playwright.

**Spec:** [2026-12-25-delete-video-files-design.md](../specs/2026-12-25-delete-video-files-design.md)

## Global Constraints

- Không migration, không ghi lên Supabase. Test chỉ dùng thư mục tạm, không đụng `data/` thật.
- Chữ giao diện tiếng Việt tự nhiên, không emoji, không thuật ngữ nội bộ. Code và comment tiếng Anh.
- Không commit cho đến khi người dùng yêu cầu. Chỉ chạy test bị ảnh hưởng.

## Phạm vi

20 file, chưa tính spec và plan này:

- **Backend, mới (2):** `modules/pipeline/video_files.py`, `shared/video_activity.py`
- **Backend, sửa (5):** `modules/pipeline/tasks_router.py`, `modules/pipeline/local_data_scanner.py`, `modules/storage/disk_cleaner.py`, `modules/storage/router.py`, `schemas/transvoice.py`
- **Frontend, mới (2):** `features/transvoice/components/DeleteVideoModal.tsx`, `features/transvoice/deleteVideoFiles.ts`
- **Frontend, sửa (7):** `BatchQueueTable.tsx`, `TranslateQueueTable.tsx`, `TtsQueueTable.tsx`, `RenderQueueTable.tsx`, `services/transVoiceApi.ts`, `features/settings/services/storageApi.ts`, `StorageCleanerSection.tsx`
- **Tài liệu (4):** `CHANGELOG.md`, `docs/STATUS.md`, `docs/PRD.md`, `docs/architecture.md`

Test (5, tính riêng): mới `modules/pipeline/test_video_files.py`, `tests/client/deleteVideoFiles.test.js`; sửa `test_local_data_scanner.py`, `integration/test_translation_chain_glossary_and_disk_cleaner.py`, `contracts/snapshots/openapi.json`.

**Phần bị ảnh hưởng:** danh sách video (bộ quét chạy mỗi lần mở danh sách), 4 bảng ở TransVoice, Cài đặt.
**Rủi ro:** trung bình. Cao nhất là bộ quét, vì sai ở đó có thể làm mất dòng video khỏi danh sách. Task 1 khóa bằng test trước.
Chạy `GN impact scan_local_data_folders --include-tests` trước khi sửa.

## Review Focus

- Tên file có dấu, khoảng trắng, dấu chấm trong tên (`Tập 1.5.KR.mp4`): đúng loại, đúng mã.
- Video chỉ còn `<tên>.KR.mp4`: vẫn hiện, không bị coi là video gốc.
- Lời đọc đã sửa tay: còn nguyên sau khi xóa file giọng đọc.
- File đang mở trên Windows: báo tên, trạng thái không đổi.
- Popup mở lâu, file đã đổi trên ổ đĩa: tên không còn thì trả 409, không xóa gì.

---

### Task 1: Bộ quét đúng khi thiếu video gốc

**Files:** Modify `local_data_scanner.py`; Test `test_local_data_scanner.py`

**Interfaces:** `scan_local_data_folders(...)` giữ nguyên chữ ký.

- [ ] Test `test_rendered_file_is_never_taken_for_the_missing_source`: thư mục `demo` có `demo.srt`, `demo.VN.srt`, `demo.VN.mp4`, `known_market_codes={"VN"}`. Mong đợi `source_video is None`, `original_srt` là `demo.srt`, `translated_srts == {"VN": ...}`, `rendered_mp4s == {"VN": ...}`.
- [ ] Test `test_folder_with_only_finished_files_stays_listed`: chỉ có `demo.VN.mp4`. Mong đợi có khóa `demo`, `source_video is None`, `original_srt is None`, `rendered_mp4s` có VN.
- [ ] Test qua `reconcile_local_data_for_user`: video đã có trong SQLite, trên đĩa chỉ còn `demo.VN.mp4`. Mong đợi dòng video còn, `file_name` không đổi.
- [ ] Chạy, thấy đỏ. Sửa: phần chọn video gốc cuối cùng bỏ qua file có đuôi `.<mã đã biết>`; chỉ bỏ thư mục khi không còn video gốc, phụ đề gốc, và không có file nào theo mã. Lần quét đầu không truyền mã thì giữ cách cũ.
- [ ] Chạy cả file test, xanh hết.

### Task 2: Biết video nào đang bận

**Files:** Create `shared/video_activity.py`; Test trong `test_video_files.py`

**Interfaces:** Produces `async busy_task_ids(db: AsyncSession, task_id: UUID | None = None) -> set[UUID]`. Bận khi: `DubTask.status` thuộc `queued, uploading, downloading, extracting, transcribing, uploading_output`; có mục dịch `queued/translating`; `Narration.state` thuộc `queued, preparing, running`; `RenderJob.state` thuộc `queued, separating, mixing`. Chuyển các hằng trạng thái từ `local_data_scanner.py` sang đây để chỉ có một nơi định nghĩa.

- [ ] Test `test_busy_task_ids` có tham số cho từng loại bận, và một video rảnh trả tập rỗng. Đỏ, viết, xanh.

### Task 3: Liệt kê và xóa file

**Files:** Create `video_files.py`; Modify `tasks_router.py`, `schemas/transvoice.py`; Test `test_video_files.py`, snapshot OpenAPI

**Interfaces:**
- Consumes `busy_task_ids`, `media_processor.resolve_video_data_dir`, `srt_translator._derive_aggregate_translation_state`, `narration_draft.output_path`.
- `GET /api/v1/transvoice/tasks/{task_id}/files` trả `VideoFilesResponse{files: [VideoFile{name, kind, marketCode, sizeBytes}], totalBytes}`; `kind` thuộc `source, srt, translation, narration, render, stem, other`. Xếp theo đúng thứ tự đó.
- `POST /api/v1/transvoice/tasks/{task_id}/files/delete`, body `{names: string[]}` (1 đến 200), trả `DeleteVideoFilesResponse{deleted: string[], failed: string[], freedBytes, task: DubTaskResponse}`.
- `list_files(task, market_codes) -> list[VideoFile]`, `async delete_files(user_id, task_id, names, db) -> DeleteVideoFilesResponse`.

- [ ] Test liệt kê: đủ 7 loại với tên `Tập 1.5`, bỏ qua `.tmp`, `.part`, file ẩn, thư mục con.
- [ ] Test có tham số cho từng dòng trong bảng "Xóa từng file" của spec, kiểm tra file trên đĩa và trạng thái. Giọng đọc: `draft["lines"]` còn nguyên, `state == "review"`, bản nội bộ đã mất.
- [ ] Test sau khi xóa bản dịch, giọng đọc, video: chạy `reconcile_local_data_for_user(force=True)`, trạng thái không quay lại "đã xong".
- [ ] Test từ chối: `../x`, `a/b`, tên không có thật trả 409 và không xóa file nào; video đang bận trả 409.
- [ ] Test một file báo `PermissionError`: nằm trong `failed`, trạng thái của nó giữ nguyên, file còn lại vẫn xóa.
- [ ] Đỏ, viết, xanh. Kiểm tra mọi tên trước khi xóa file đầu tiên. Xong thì gọi `clear_scan_cache()`, `emit_task_update`, ghi nhật ký `task_files_deleted`.
- [ ] Cập nhật snapshot: `UPDATE_OPENAPI_SNAPSHOT=1`, chỉ thêm endpoint mới.

### Task 4: Endpoint dọn cache

**Files:** Modify `disk_cleaner.py`, `storage/router.py`; Test file integration về disk cleaner

**Interfaces:** `CACHE_CATEGORIES` = 5 nhóm trong spec. `POST /api/v1/storage/cache/clear`, chỉ quản trị viên, trả kết quả như `/storage/cleanup`.

- [ ] Test: xóa đủ 5 nhóm mới 2 giờ tuổi, không vào thùng rác; giữ âm thanh đã tách, video đã xóa chữ, `qc_report.json`, file dưới 1 giờ, và mọi file kết quả.
- [ ] Test: có video bận trả 409, không xóa gì. Tài khoản thường trả 403.
- [ ] Đỏ, viết (`run_cleanup(categories=CACHE_CATEGORIES, use_trash=False, ignore_age=True, reason="cache")`), xanh. Cập nhật snapshot.

### Task 5: Popup xóa video

**Files:** Create `DeleteVideoModal.tsx`, `deleteVideoFiles.ts`; Modify 4 bảng, `transVoiceApi.ts`; Test `deleteVideoFiles.test.js`

**Interfaces:**
- `deleteVideoFiles.ts` (hàm thuần): `fileKindLabel(file)`, `describeDeleteAction(files, selected: Set<string>) -> {mode: "all" | "some", label: string}`, `formatFileSize(bytes)`.
- `<DeleteVideoModal task={DubTask | null} onClose={() => void} />` tự lấy `deleteTask`, `refreshState`, token từ context TransVoice. Bảng nào chưa có context thì truyền qua prop sẵn có.

- [ ] Test hàm thuần: không chọn và chọn hết cho `mode: "all"`; chọn 2 file cho "Xóa 2 file đã chọn (208 MB)"; nhãn "Giọng đọc KR".
- [ ] Đỏ, viết, xanh. Thay `ConfirmModal` ở 4 bảng, bỏ `isDeleting` và `handleConfirmDelete` không còn dùng.
- [ ] Bấm được bằng bàn phím, Escape để đóng, danh sách dài thì cuộn bên trong, đọc tốt ở nền tối và sáng.
- [ ] Chạy `authWorkflow`, `uiCopyGuardrail`, `phase3TransVoiceContract`, build.

### Task 6: Nút dọn cache

**Files:** Modify `storageApi.ts`, `StorageCleanerSection.tsx`

- [ ] Nút "Dọn cache" ở đầu phần dọn dẹp, mở `ConfirmModal`: "Xóa file tạm và bộ nhớ đệm? Video, phụ đề, giọng đọc và nhạc đã tách vẫn giữ nguyên." Xong thì báo số mục và dung lượng, tải lại báo cáo. Lỗi 409 hiện nguyên văn.
- [ ] Chạy `uiCopyGuardrail`, build.

### Task 7: Thử thật và tài liệu

- [ ] Mở app với thư mục dữ liệu tạm và một video giả, chụp popup ở nền tối và sáng, thử xóa 1 file rồi xóa hết. Không thử xóa trên `data/` thật.
- [ ] Cập nhật 4 tài liệu. Chạy test bị ảnh hưởng: `modules/pipeline`, `modules/system`, `contracts`, file integration ở trên, `lint-imports`, 4 file test frontend, build.
- [ ] Một lượt review độc lập (Opus) toàn nhánh, vì đây là chức năng xóa dữ liệu. Sửa lỗi quan trọng rồi báo người dùng.
