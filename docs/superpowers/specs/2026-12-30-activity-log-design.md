# Theo dõi hoạt động: thiết kế

Ngày: 2026-12-30. Nhánh: `feat/activity-log`. Trạng thái: đã duyệt 2026-12-30.

## Mục tiêu

Quản trị viên biết tài khoản nào đang đăng nhập trên máy nào, máy đó của ai, ai đang làm video gì, và lần cuối dùng app. Xem được trong app và trong Google Sheet đang dùng để phân quyền.

**Không làm:** chặn hay cảnh báo tự động, tính giờ làm, ghi từng thao tác, lưu địa chỉ IP, xóa nhật ký.

## Đang có

- Bảng `job_runs` trên cloud có người, máy, video, thị trường, giai đoạn, trạng thái, tiến độ. Trang Nhật ký đã hiện; thành viên chỉ thấy của mình, quản trị viên thấy hết.
- Bảng `transvoice_event_logs` có `actor_id`, `event_type`, `metadata`, cùng quy tắc xem. Chưa có sự kiện đăng nhập.

## Các hướng đã cân nhắc

| Hướng | Được | Mất | Kết quả |
| --- | --- | --- | --- |
| Chỉ trong app | Tự cập nhật, không cài lại gì | Phải mở app mới xem được | Người dùng muốn thêm Sheet |
| Chỉ trong Sheet | Một chỗ quản lý | Trễ, thành viên không xem được phần của mình | Loại |
| **Cả hai** | Mỗi nơi đúng việc của nó | Mở thêm quyền đọc cho khóa của hàm | **Người dùng chọn 2026-12-30** |

## Quy tắc

1. **Đăng nhập** ghi khi người dùng bấm Đăng nhập và vào được app. Mở lại app bằng phiên cũ không tính.
2. **Đăng xuất** ghi khi người dùng bấm Đăng xuất. Hết phiên hoặc bị khóa thì không ghi.
3. **Hoạt động lần cuối**: app đang mở và đang hiện trên màn hình thì báo 5 phút một lần. Mỗi người trên mỗi máy giữ một dòng, ghi đè.
4. Ghi lỗi hoặc chậm thì bỏ qua sau 2 giây. Không bao giờ chặn đăng nhập, đăng xuất hay công việc.
5. Trong app: thành viên chỉ thấy của mình, quản trị viên thấy hết. Máy chủ lọc, không phải giao diện.
6. Trong Sheet: ai mở được file thì thấy hết. File chỉ chia sẻ cho quản trị viên.

## Nhận biết và đặt tên máy

Người dùng chốt 2026-12-30: mỗi người vẫn dùng một máy riêng.

- Mỗi máy có sẵn một mã riêng ở `data/.worker-machine-id` (`shared/machine_identity.py`). Dùng mã này để nhận ra máy, không dùng tên Windows vì có thể trùng hoặc bị đổi. Máy chưa có mã thì tạo.
- Quản trị viên đặt **Tên gọi** cho từng máy trong Sheet, ví dụ "Máy Lan, bàn 3". Tên gọi lưu trong file Sheet (thuộc tính của file), đi theo mã máy, giữ nguyên khi tải lại, giống cột Ghi chú của trang Tài khoản. Không cần bấm Áp dụng.
- Trạng thái của mỗi người trên mỗi máy:

| Trạng thái | Khi nào |
| --- | --- |
| Đang mở app | Đã đăng nhập, báo hoạt động trong 10 phút gần đây |
| Đã đăng nhập, không mở app | Chưa đăng xuất, hơn 10 phút không báo |
| Đã đăng xuất | Lần cuối là bấm Đăng xuất |

Giới hạn: xóa thư mục `data/` thì máy có mã mới và hiện thành máy mới. Chép nguyên `data/` sang máy khác thì hai máy bị coi là một. Mở app của máy khác qua tên miền thì tính là máy đang chạy app. Phiên hết hạn mà không bấm Đăng xuất vẫn hiện "Đã đăng nhập, không mở app".

## Dữ liệu: migration `1003_activity_log`

- Bảng `user_activity`: `user_id` (xóa theo tài khoản), `machine_id`, `machine_name` (tên Windows), `signed_in`, `last_seen_at`. Khóa chính là hai cột đầu. Bật RLS, thu quyền của `anon` và `authenticated` như các bảng khác.
- Đăng nhập, đăng xuất dùng bảng `transvoice_event_logs` sẵn có, `event_type` là `auth_login` và `auth_logout`, mã máy và tên máy nằm trong `metadata`.
- `service_role` chỉ được **đọc**: `user_activity`; các cột người, máy, video, thị trường, giai đoạn, trạng thái, tiến độ, thời gian của `job_runs`; các cột loại, người, thời gian, `metadata` của `transvoice_event_logs`. Không mở cột chi phí và lỗi.
- Có `lock_timeout` như `1002`. Code cũ vẫn chạy với database mới. Code mới cần `1003`.

## App

| Phần | Thay đổi |
| --- | --- |
| `POST /api/v1/auth/me/activity` | Nhận `login`, `logout` hoặc `active`. Người lấy từ phiên đăng nhập, máy do backend trên máy đó tự xác định |
| Giao diện, đăng nhập | Gửi `login` sau khi hồ sơ được xác nhận; gửi `logout` trước khi hủy phiên; gửi `active` theo quy tắc 3 |
| Trang Nhật ký | Thêm bộ lọc "Đăng nhập". Bộ lọc "Bước 1" hiện nhận mọi sự kiện lạ, phải loại sự kiện đăng nhập ra |

Danh sách máy và tên gọi chỉ có trong Sheet.

## Google Sheet

Hàm trên Supabase thêm hành động `activity`, chỉ đọc. Menu thêm **Tải theo dõi**; mở file cũng tự tải.

| Trang | Cột |
| --- | --- |
| Máy | Tên gọi (sửa được), Tên Windows, Tài khoản, Trạng thái, Hoạt động lần cuối, mã máy (cột ẩn). Máy có nhiều tài khoản thì mỗi tài khoản một dòng |
| Công việc (200 dòng mới nhất) | Người, Máy, Video, Thị trường, Giai đoạn, Trạng thái, % xong, Bắt đầu, Cập nhật cuối, Xong lúc |
| Đăng nhập (200 dòng mới nhất) | Thời gian, Tài khoản, Đăng nhập hay đăng xuất, Máy |

Cột Máy hiện Tên gọi nếu có, không thì tên Windows. `job_runs` chỉ lưu tên Windows, nên hai máy trùng tên Windows thì trang Công việc hiện tên Windows.

Ba trang vẽ lại mỗi lần tải, chỉ giữ Tên gọi. Không đụng tới các trang phân quyền và ô chưa áp dụng. Tải theo dõi lỗi thì không ảnh hưởng tải phân quyền.

Máy tắt ngang thì việc vẫn ghi "đang chạy". Cột "Cập nhật cuối" giúp nhận ra.

## Rủi ro

| Rủi ro | Xử lý |
| --- | --- |
| Lộ mã bí mật của Sheet | Lộ thêm email, tên video, tên máy. Không lộ mật khẩu, chi phí |
| Đụng luồng đăng nhập | Quy tắc 4, có test cho trường hợp ghi lỗi và ghi chậm |
| Người dùng chưa biết bị ghi | Quản trị viên báo trước cho nhóm |

## Triển khai

1. Người dùng đồng ý, chạy migration `1003`.
2. Dán lại hàm Supabase và script Sheet.
3. Merge, cập nhật code trên các máy.

## Phạm vi

- Khoảng 12 file code, 6 file test, 1 migration. Rủi ro trung bình.
- Test: `auth`, `pipeline` (nhật ký), `contracts`, `core`, và test frontend của đăng nhập, hàm, Sheet.
- Tài liệu: `CHANGELOG`, `STATUS`, `architecture`, `decisions`, `PRD`, `README`.
