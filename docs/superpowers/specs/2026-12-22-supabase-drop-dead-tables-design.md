# Dọn bảng và cột chết trên Supabase (bước 1)

Ngày: 2026-12-22. Nhánh: `feat/supabase-drop-dead-tables` (tách từ `feat/hardware-modes-local`).

## Mục đích

Supabase còn bảng và cột từ thiết kế cũ, không code nào đọc hay ghi. Chúng làm rối khi đọc cấu trúc
và dễ khiến người sau tưởng còn dùng. Bước này chỉ dọn phần chết hẳn, không đổi hành vi app.

Bước 2 (bỏ chế độ `LOCAL_STATE_MODE=postgres` và 5 bảng xử lý cũ trên Supabase) là nhánh riêng, làm sau.

## Phạm vi

| Đối tượng | Hiện trạng (đọc ngày 2026-12-22) | Xử lý |
| --- | --- | --- |
| Bảng `transvoice_videos` | 18 dòng, cùng thời điểm tạo 2026-11-23 (nhập hàng loạt). Không model, không code | Xóa |
| Bảng `transvoice_upload_sessions` | 0 dòng, khóa ngoại tới `transvoice_videos`. Không model, không code | Xóa |
| Cột `transvoice_event_logs.video_id` | 44/451 dòng có giá trị, mới nhất 2026-11-26. Model không có cột này | Xóa cột và khóa ngoại, giữ nguyên các dòng log |
| Cột `profiles.hardware_mode` và ràng buộc `ck_profiles_hardware_mode` | 3 dòng, đều `balanced`. Thôi dùng từ khi chế độ phần cứng lưu theo máy | Xóa cột, ràng buộc và khỏi model `Profile` |

Không thuộc phạm vi: các bảng đang dùng, 28 migration cũ, SQLite trên máy, 5 bảng xử lý cũ.

## Các hướng đã cân nhắc

| | Xóa hẳn, sao lưu ra file (chọn) | Chuyển sang schema `archive` |
| --- | --- | --- |
| Cách làm | Migration xóa bảng và cột. Trước đó xuất dữ liệu ra file JSON | Migration dời bảng sang schema `archive`, chép cột sang bảng phụ |
| Ưu | Supabase sạch thật, đúng mục đích dọn | Đảo ngược dễ, không cần file |
| Nhược | Muốn lấy lại dữ liệu phải nhập tay từ file | Rác vẫn nằm trên Supabase, chỉ đổi chỗ |

Chọn xóa hẳn: dữ liệu bị xóa nhỏ (18 video đã ngừng, 44 liên kết log, 3 giá trị `balanced`) và không còn
giá trị dùng, nên giữ lại trên cloud không đáng.

## Thiết kế

1. **Migration `0029_drop_dead_tables`** (`backend/alembic/versions/`):
   - `upgrade`: xóa khóa ngoại và cột `transvoice_event_logs.video_id`; xóa `transvoice_upload_sessions`
     rồi `transvoice_videos`; xóa ràng buộc `ck_profiles_hardware_mode` rồi cột `profiles.hardware_mode`.
     Dùng `IF EXISTS` để chạy được trên cơ sở dữ liệu mới dựng từ đầu (không có hai bảng kia).
   - `downgrade`: dựng lại cấu trúc rỗng: hai bảng theo cấu trúc đọc được hôm nay, cột `video_id` kèm
     khóa ngoại, cột `hardware_mode` với mặc định `'balanced'` và ràng buộc. Dữ liệu không tự về.
2. **Model `Profile`** (`backend/app/models/profile.py`): bỏ cột `hardware_mode` và ràng buộc.
3. **Test**:
   - `backend/tests/contracts/test_alembic_0001_profiles_contract.py`: bỏ `hardware_mode` khỏi danh sách cột.
   - `backend/tests/shared/test_hardware_policy.py`: bỏ phần giả lập và kiểm tra `hardware_mode` trên profile,
     giữ kiểm tra "lưu chế độ không ghi gì lên cloud".
   - Test mới cho migration: chuỗi migration nối đúng (`0029` sau `0028`), `upgrade` và `downgrade`
     sinh đúng lệnh khi chạy ở chế độ xuất SQL (`alembic upgrade --sql`, không kết nối Supabase).
4. **Sao lưu**: một script dùng một lần, chỉ đọc, xuất 2 bảng, cột `video_id` (cặp `id`, `video_id`)
   và cột `hardware_mode` (cặp `id`, `hardware_mode`) ra JSON. Lưu ở `backups/2026-12-22-supabase-dead-tables.json`
   tại thư mục gốc, thêm `backups/` vào `.gitignore`. Script để ở thư mục tạm, không đưa vào repo.
5. **Tài liệu**: CHANGELOG (mục của nhánh), STATUS, `decisions.md` (lý do xóa hẳn), `architecture.md`
   (bảng Supabase nếu có liệt kê).

## Thứ tự triển khai và an toàn

1. Merge `feat/hardware-modes-local` rồi nhánh này vào dev.
2. **Mọi máy** kéo dev và khởi động lại. Máy chạy code cũ sẽ lỗi khi đọc `profiles` sau khi mất cột
   `hardware_mode`, vì model cũ vẫn chọn cột đó.
3. Chạy script sao lưu, kiểm tra file có đủ 18 + 0 dòng, 44 cặp `video_id`, 3 cặp `hardware_mode`.
4. Chạy `alembic upgrade head` trên Supabase. **Chỉ chạy khi người dùng đồng ý riêng ở bước này.**

## Rủi ro

- Máy chưa cập nhật mà migration đã chạy: lỗi đăng nhập và tải hồ sơ. Giảm bằng thứ tự ở trên.
- Có nơi ngoài repo (bảng điều khiển Supabase, script cũ) còn dùng hai bảng: chưa thấy, không có view
  hay policy nào trỏ tới. Có file sao lưu để khôi phục.

## Phần để người làm tự quyết

Tên hàm và cách viết test xuất SQL; định dạng chi tiết của file JSON.
