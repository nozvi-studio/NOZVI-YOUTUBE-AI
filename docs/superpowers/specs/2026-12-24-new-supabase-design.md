# Chuyển sang Supabase mới, cấu trúc gọn

Ngày: 2026-12-24. Nhánh: `feat/new-supabase` (tách từ `dev`). Trạng thái: **đã duyệt (2026-12-24)**.

## Mục đích

Dựng một Supabase mới với 9 bảng thay cho 16 bảng hiện tại, chép dữ liệu còn dùng sang, rồi chuyển
từng máy qua. Supabase cũ giữ nguyên để quay lui.

Vì sao: cấu trúc cũ còn bảng chết, thị trường trùng mã, khóa dịch vụ cũ và cột giọng đọc không còn dùng.

**Phải đạt**

- Mỗi mã thị trường chỉ có một dòng, database tự chặn trùng.
- Mọi người đăng nhập bằng email và mật khẩu cũ, không phải nối lại Google Drive.
- Video, lời đọc đã sửa tay và bản render trên từng máy còn nguyên.
- Quay lại Supabase cũ được bằng cách đổi lại `.env` và code.

**Không làm lần này**

- Không đổi cấu trúc SQLite trên máy (tách bảng video, hàng đợi chung). Đó là việc riêng, rủi ro cao hơn.
- Không đổi giao diện, không làm bộ điều phối nhiều máy, không thêm vai trò mới.
- Không xóa hay sửa gì trên Supabase cũ.

## Các cách đã xét

Người dùng đã chọn Supabase mới thay vì dọn Supabase hiện tại. Trong hướng này có hai cách chuyển tài khoản:

| | A. Chép tài khoản, giữ nguyên mã (chọn) | B. Tạo lại tài khoản |
| --- | --- | --- |
| Mật khẩu | Giữ mật khẩu cũ | Đặt lại cho từng người |
| Kết nối Drive | Vẫn dùng được | Mọi người phải nối lại, vì token được mã hóa kèm mã tài khoản |
| Video trên máy | Khớp ngay | Phải sửa mã người dùng trong SQLite của từng máy |
| Rủi ro | Phải chép đúng bảng hệ thống của Supabase, cần thử trước | Sót một máy là máy đó không thấy video |

Chọn A. Supabase có hướng dẫn chính thức cho việc chuyển người dùng giữa hai project mà không phải đặt lại
mật khẩu ([tài liệu](https://supabase.com/docs/guides/troubleshooting/migrating-auth-users-between-projects)).
Khóa ký phiên của project mới khác project cũ, nên **mỗi người phải đăng nhập lại một lần**.

## Cấu trúc 9 bảng

Giữ tên bảng cũ để ít phải sửa code. Chỉ ghi phần khác hiện tại.

| Bảng | Thay đổi |
| --- | --- |
| `profiles` | Không có `hardware_mode` |
| `user_drive_credentials` | Không đổi |
| `worker_machines` | Khóa chính là `machine_id` (hiện là `user_id`). Một tài khoản có nhiều máy, mỗi máy một dòng |
| `markets` | `code` là duy nhất và luôn viết hoa. Bỏ 7 cột: 2 giọng Gemini, 4 cột file và câu mẫu, 1 cột cao trào. Thêm `previous_ids` |
| `translation_glossary_terms` | Không đổi cột |
| `market_global_config` | Bỏ 3 cột khóa OmniVoice, Gemini, OpenAI |
| `api_usage_logs` | Không đổi cột |
| `job_runs` | Không đổi |
| `transvoice_event_logs` | Không có `video_id` |

Bỏ hẳn: `dub_batches`, `dub_tasks`, `dub_task_chunks`, `narrations`, `render_jobs` (đã nằm trong SQLite của
từng máy), `transvoice_videos`, `transvoice_upload_sessions` (bảng chết).

**Ba điểm cần giải thích**

1. **`markets.previous_ids`** (mảng mã, mặc định rỗng): mã của các bản trùng đã bị gộp. Máy chưa kịp chuyển
   video sang bản dùng chung vẫn tìm được đúng thị trường. Không có cột này thì video còn gắn mã cũ sẽ mất
   liên kết khi 4 bản KR, PH cũ không được chép sang.
2. **`chars_per_second` và `tts_speaking_rate` ở lại `markets`** làm số ban đầu cho máy chưa chỉnh. Các cột
   giọng thì bỏ: máy chưa chọn giọng sẽ dùng giọng khuyên dùng. API vẫn trả đủ trường như cũ.
3. **Xóa tài khoản không kéo theo thị trường.** Hiện khóa ngoại là `CASCADE`: xóa một người thì mất luôn thị
   trường, thuật ngữ và chi phí người đó tạo, dù cả nhóm đang dùng. Đổi thành `RESTRICT`: database từ chối
   xóa. Người nghỉ thì tắt tài khoản bằng `is_active`.

**Quyền truy cập:** app chỉ dùng thư viện Supabase để đăng nhập, mọi dữ liệu đi qua backend. Nên cả 9 bảng bật
RLS, không có policy nào và thu hồi quyền của `anon`, `authenticated`. Khóa công khai trong trình duyệt không
đọc được bảng nào. Giữ 3 trigger của `profiles` (tạo hồ sơ khi có tài khoản mới, đồng bộ email, `updated_at`).

## Migration

- Một migration gốc mới `1001_baseline` tạo đủ 9 bảng. 29 migration cũ bỏ khỏi thư mục, còn trong git.
- Thay 3 file test của migration cũ (`0001`, `0002`, `0029`) bằng test cho `1001_baseline`. Migration `0029`
  không cần chạy nữa.
- **Chặn nhầm database:** khi khởi động, backend và worker đọc phiên bản cấu trúc. Nếu code mới trỏ vào
  Supabase cũ thì dừng với thông báo "Máy này đang kết nối cơ sở dữ liệu cũ. Hãy cập nhật file cấu hình theo
  hướng dẫn." Không tự chạy migration.

## Thay đổi trong code

| Phần | File | Việc |
| --- | --- | --- |
| Migration | `alembic/versions/1001_baseline.py` | Tạo mới, bỏ 29 file cũ |
| Model | `models/market.py`, `models/worker_machine.py` | Theo cấu trúc mới |
| Thị trường | `shared/market_lookup.py`, `shared/market_machine_settings.py`, `modules/markets/market_service.py`, `modules/pipeline/local_data_scanner.py` | Đọc `previous_ids`, giá trị mặc định cho 7 trường đã bỏ, bỏ phần xử lý nhiều bản trùng |
| Máy | `worker/machine.py`, `modules/system/machine_router.py`, `shared/machine_identity.py` (mới) | Tìm theo máy đang chạy thay vì theo tài khoản |
| Chế độ cũ | `core/config_defaults.py` | Tắt `LOCAL_STATE_MODE=postgres` trong cấu hình, vì 5 bảng của nó không còn. Các nhánh code cũ gỡ ở nhánh riêng, vì nhiều bộ test còn mô phỏng chế độ này |
| Chặn nhầm | `core/database.py`, nơi khởi động backend và worker | Kiểm tra phiên bản cấu trúc |
| Công cụ | `scripts/copy_to_new_supabase.py` (mới) | Chép dữ liệu |

15 file backend và 1 script. Frontend không đổi. Danh sách đầy đủ và test nằm trong
plan. Mức rủi ro: **cao**, vì đụng đăng nhập và mọi máy phải đổi cùng đợt.

## Chép dữ liệu

Script đọc Supabase cũ ở chế độ chỉ đọc và ghi sang Supabase mới trong **một giao dịch**: lỗi giữa chừng thì
bên mới vẫn trắng.

| Dữ liệu | Cách chép |
| --- | --- |
| Tài khoản đăng nhập (`auth.users`, `auth.identities`) | Nguyên mã và mật khẩu đã mã hóa |
| Hồ sơ, vai trò, trạng thái | Ghi đè lên hồ sơ mà trigger vừa tạo |
| Kết nối Drive | Nguyên văn, giữ `TOKEN_ENCRYPTION_KEY` |
| Thị trường | Mỗi mã lấy bản cả nhóm đang dùng: KR và PH bản 1.05x, VI. Giữ mã của bản đó, ghi mã các bản kia vào `previous_ids` |
| Thuật ngữ, chi phí | Chép hết, đổi mã thị trường cũ sang bản được giữ |
| Cấu hình chung | Chép, trừ 3 cột khóa |
| Lịch sử chạy (`job_runs`) | Chép hết |
| Máy xử lý | Chép các dòng đã ghép máy |
| Nhật ký sự kiện | **Không chép**, bắt đầu mới. Bản cũ vẫn xem được trên Supabase cũ |

Script từ chối chạy khi: bên mới không trắng, hai địa chỉ trùng nhau, hoặc một thị trường được giữ đang có dữ
liệu trong 7 cột sắp bỏ (lúc đó báo tên cột để người dùng quyết định, không lặng lẽ bỏ).

Có chế độ chạy thử chỉ in số dòng sẽ chép. Chạy xong, script so số dòng hai bên và mã tài khoản. Không in
email, token hay mật khẩu.

## Thứ tự chuyển

1. Bạn tạo project Supabase mới: cùng khu vực với bản cũ, **tắt đăng ký công khai**.
2. Code mới chỉ chạy với Supabase mới, nên nhánh này **chưa merge vào `dev` trước ngày chuyển**. Tôi chạy migration và script trên project mới để **thử**, đăng nhập thử, mở app trên máy này.
3. Hẹn một giờ mọi người ngừng dùng app. Các máy chạy hết việc đang dở rồi tắt app.
4. Làm trắng project mới, chép lại lần cuối, so số dòng.
5. Trên từng máy: lấy code mới **trước**, rồi đổi `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`,
   `DATABASE_URL` trong `.env` (và `SUPABASE_URL`, `SUPABASE_JWT_SECRET` nếu máy có đặt). Giữ nguyên
   `TOKEN_ENCRYPTION_KEY`. Mở app, đăng nhập lại.
6. Kiểm tra trên mỗi máy: thấy 3 thị trường, thấy đủ video, Drive còn kết nối, tạo giọng một đoạn ngắn.
7. Giữ Supabase cũ ít nhất 30 ngày rồi mới xét xóa.

Bước 2, 4 và 7 ghi hoặc xóa dữ liệu cloud, nên tôi hỏi riêng trước mỗi bước.

**Thay cho kế hoạch cũ:** không cần tạm tắt 4 bản KR, PH và không chạy migration `0029` trên Supabase cũ.

## Quay lui

Đổi lại các dòng `.env` và quay về bản code trước đó. Supabase cũ không bị sửa nên chạy tiếp được. Những gì
thay đổi trên Supabase mới sau khi chuyển (thị trường, thuật ngữ, chi phí) sẽ không có ở bản cũ. Video trên máy
không ảnh hưởng, vì mã tài khoản và mã thị trường được giữ nguyên.

## Rủi ro

| Rủi ro | Cách giảm |
| --- | --- |
| Chép tài khoản sai, không ai đăng nhập được | Thử trọn vẹn ở bước 2. Supabase cũ vẫn dùng được |
| Máy quên cập nhật vẫn ghi vào Supabase cũ | Dữ liệu ghi thêm sẽ lạc. Lập danh sách máy, đánh dấu từng máy ở bước 5 |
| Đổi `.env` trước khi lấy code mới | Code cũ báo lỗi vì thiếu cột. Hướng dẫn ghi rõ thứ tự |
| Đổi nhầm `TOKEN_ENCRYPTION_KEY` | Drive phải nối lại. Hướng dẫn ghi rõ giữ nguyên |
| Gói Free chỉ cho 2 project hoạt động mỗi người quản trị, và tự tạm dừng khi ít dùng trong một tuần ([bảng giá](https://supabase.com/pricing)) | Kiểm tra gói trước bước 1. Tạm dừng không mất dữ liệu |

## Kiểm tra

- Test cho migration mới, script chép (gộp thị trường, đổi mã, từ chối khi có vấn đề), chặn nhầm database, tra
  `previous_ids`, một tài khoản nhiều máy.
- Migration và script phải chạy trên Postgres thật, không phải SQLite: dùng chính project mới ở bước 2.
- Trước khi merge: toàn bộ test, theo quy định của dự án.

## Tôi tự quyết, bạn xem lại

- Không chép nhật ký sự kiện cũ.
- Giữ tên bảng cũ, kể cả `transvoice_event_logs`.
- Đổi `CASCADE` thành `RESTRICT` khi xóa tài khoản.
- Giữ Supabase cũ 30 ngày.

## Bổ sung sau review (2026-12-24)

- Mở app lúc mất mạng thì kiểm tra lại mỗi 30 giây. Có mạng mà thấy cơ sở dữ liệu cũ thì backend và worker tự dừng.
- Script chép có cờ `--drop-market-columns`: chỉ dùng khi người dùng đã xem và đồng ý bỏ các giá trị giọng cũ còn trong bảng thị trường.
