# Phân quyền thị trường theo tài khoản, quản lý bằng Google Sheet

Ngày: 2026-12-29. Nhánh: `feat/market-access`. Trạng thái: chờ duyệt.

## Mục đích

Quản trị viên quyết định mỗi thành viên được làm việc với thị trường nào. Thành viên không khởi chạy hay sửa được phần việc của thị trường không được cấp.

**Người dùng đã chốt:**
- Chỉ chặn thao tác. Không ẩn video và kết quả trên máy.
- Quản lý quyền bằng Google Sheet, không làm màn hình quản lý trong app.
- Hướng 1: Sheet gửi quyền lên database chung, app đọc quyền từ database.
- Một file Sheet nhiều trang: tài khoản, phân quyền, thị trường, nhật ký.
- Thêm tài khoản trong Sheet thì tự tạo trên Supabase. Mật khẩu ban đầu gõ vào cột "Mật khẩu" (đã biết nó còn trong lịch sử phiên bản của Sheet).
- Trang Thị trường có ô bật tắt.
- Nút tác động lên cả video: để mở (quy tắc 10).
- Mỗi người dùng một máy riêng (chốt 2026-12-29). Vì vậy không chặn xóa file, xóa video và phân tích lại người nói: dữ liệu trên máy là của chính người đó.

**Không làm:** ẩn video, chi phí, nhật ký; đổi vai trò, xóa tài khoản hay thêm thị trường từ Sheet; chức năng đổi mật khẩu trong app.

**Coi là hỏng nếu:** chỉ ẩn trên giao diện mà gọi API vẫn chạy được; thành viên sửa một video làm mất thị trường người khác đã chọn; việc của cả nhóm dừng ngay khi cập nhật.

**Khi nào video có thị trường không được cấp:** video làm trước khi phân quyền, quyền bị thu lại, hoặc chép thư mục `data/` từ máy khác (bộ quét tự gắn thị trường theo file có sẵn). Quy tắc 8 và 9 dành cho các trường hợp này.

**Giới hạn chấp nhận:** nếu sau này nhiều thành viên chung một máy, người này có thể xóa kết quả của người kia, như hiện nay. Đây là hàng rào trong app. Người ngồi ở máy vẫn mở được thư mục `data/` và file `.env`. Máy chưa cập nhật code thì chưa chặn.

## Các hướng đã cân nhắc

| Hướng | Được | Mất | Kết quả |
| --- | --- | --- | --- |
| 1. Sheet ghi lên Supabase | Có hiệu lực ngay, Sheet riêng tư, Google lỗi không ảnh hưởng, không cài gì trên từng máy | Phải đổi database chung, dán script một lần | **Người dùng chọn** |
| 2. Từng máy đọc Sheet | Không đổi database | Trễ vài phút, Sheet phải mở theo link, cấu hình từng máy | Loại |
| Màn hình quản lý trong app | Không phụ thuộc Google | Phải làm giao diện | Người dùng không muốn |

## Quy tắc

Đề xuất của người thiết kế, đã nêu trong trao đổi và người dùng không đổi:

1. Quản trị viên dùng được mọi thị trường. Dòng của họ trong Sheet không có tác dụng.
2. Lúc nâng cấp, thành viên đang có được cấp mọi thị trường đang có. Không ai bị dừng việc.
3. Tài khoản mới và thị trường mới: chưa cấp cho thành viên nào cho tới khi được tick.
4. Thành viên không thêm, bật hay tắt thị trường (bật tắt: người dùng chốt thêm sau khi cài Sheet, 2026-12-29). Chỉ sửa được cấu hình khác của thị trường được cấp. Xóa vẫn chỉ dành cho quản trị viên.
5. Thu quyền không dừng việc đang chạy hoặc đã xếp hàng, kể cả bước dịch tự chạy sau khi tách phụ đề.

Bổ sung khi viết thiết kế:

6. **Bị chặn:** chọn thị trường cho video, dịch, phân tích và sửa lời đọc, chọn giọng, tạo giọng, render, đặt lại bản render, dịch file SRT, sửa thị trường và giọng mẫu, sửa thuật ngữ riêng của thị trường.
7. **Không bị chặn:** xem, nghe, so sánh, tải về, xem trước render, dừng việc, tách phụ đề, phân tích lại người nói, xóa file hoặc video, thuật ngữ chung, nhà cung cấp và prompt chung.
8. Yêu cầu nêu đích danh thị trường không được cấp thì từ chối cả yêu cầu (403). Thao tác "tất cả thị trường của video" thì chỉ chạy phần được cấp; không còn thị trường nào thì từ chối.
9. Thành viên đổi thị trường của video: thị trường không được cấp đã có sẵn trên video được giữ nguyên, thêm mới thì bị từ chối.
10. **Nút của cả video để mở:** tick và bỏ tick bước, đổi khung hình khi render, "Thử lại", đọc lại phụ đề. Các nút này có thể làm thị trường không được cấp chạy hoặc dừng, nếu thị trường đó đã được chọn sẵn cho video. Chấp nhận vì chỉ người có quyền mới chọn được nó. Không lưu ai bật bước nào.

Câu báo: "Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên."

## Database

Migration `1002_market_access`, sau `1001_baseline`, chỉ thêm một cột:

- `profiles.allowed_market_ids jsonb NOT NULL DEFAULT '[]'`: mảng `markets.id` dạng chuỗi. Dùng id vì mã như `KR` sửa được. Điền cho mọi `role = 'member'` toàn bộ id thị trường hiện có.

Code mới cần cột này, nên `ensure_schema_revision` đòi tối thiểu `1002_market_access`. Gặp `1001` thì báo database chưa được nâng cấp, khác câu báo "cơ sở dữ liệu cũ". Code cũ vẫn chạy trên `1002`.

## Hàm trên Supabase

Edge Function `market-access`, mã nguồn ở `supabase/functions/market-access/index.ts`. Hàm giữ khóa toàn quyền ở phía Supabase, Sheet chỉ có mã bí mật riêng.

- Tự kiểm tra mã bí mật (so sánh thời gian cố định) ở mọi lời gọi, vì tắt kiểm tra JWT có sẵn (`verify_jwt`). Chưa đặt mã thì luôn từ chối.
- Dùng khóa mới `SUPABASE_SECRET_KEYS`, không dùng `SUPABASE_SERVICE_ROLE_KEY` (Supabase ngừng khóa cũ đầu năm 2027).
- `list`: mọi tài khoản (email, tên, vai trò, trạng thái, ngày tạo, id thị trường được cấp) và mọi thị trường (id, mã, tên, ngôn ngữ, bật hay tắt).
- `apply`: nhận các dòng đã đổi, trả kết quả từng dòng. Dòng lỗi không ảnh hưởng dòng khác.

| Việc | Quy tắc |
| --- | --- |
| Tạo tài khoản | Email chưa có, mật khẩu tối thiểu 8 ký tự. Luôn là thành viên, email xác nhận sẵn, chưa có quyền. Trigger `handle_new_user` có sẵn tạo hồ sơ |
| Sửa tên, khóa, mở | Ghi `full_name`, `is_active`. Tài khoản bị khóa bị chặn từ thao tác kế tiếp |
| Đặt lại mật khẩu | Gõ mật khẩu vào dòng tài khoản đã có. Chỉ thành viên |
| Tài khoản quản trị viên | Chỉ xem: không khóa, không đổi mật khẩu, không đổi quyền |
| Quyền | Sheet gửi id các cột đang có và id được tick. Quyền mới = quyền cũ bỏ các cột đó, cộng phần được tick. Thị trường Sheet chưa thấy thì giữ nguyên |
| Thị trường | Chỉ đổi `is_active`, giống nút "Tạm tắt" trong app |

Lộ mã bí mật thì người khác tạo được tài khoản, đổi được quyền và mật khẩu của thành viên, nhưng không đọc được dữ liệu khác hay vào tài khoản quản trị viên. Xử lý: đổi mã trên Supabase và trong Sheet.

## Máy chủ của app

File mới `backend/app/shared/market_access.py`, mọi nơi hỏi quyền đều qua đây:

- `can_use(profile, market_id) -> bool`: quản trị viên luôn đúng; thành viên khi id có trong `allowed_market_ids`.
- `ensure_can_use(profile, market_ids)`: ném 403 với câu báo ở trên.
- `usable(profile, market_ids) -> list`: lọc, giữ thứ tự.

`get_current_profile` đã đọc hồ sơ ở mỗi yêu cầu nên quyền mới có hiệu lực ngay, không thêm truy vấn. Worker không kiểm tra quyền (quy tắc 5).

| Nơi | Thay đổi |
| --- | --- |
| `pipeline/batches_router.py` | Tạo lượt từ Drive và tải lên: kiểm tra mọi thị trường được chọn |
| `pipeline/tasks_router.py`, `transvoice_service.update_task` | Quy tắc 9. Service nhận hồ sơ người dùng thay vì chỉ id. Bật bước vẫn chạy như cũ |
| `pipeline/srt_router.py` | Dịch: chọn đích danh thì từ chối, lấy theo video thì lọc |
| `narration/router.py` | `choose_voice`, `prepare`, `save`, `generate` dùng dependency có kiểm tra; các GET giữ `context` cũ |
| `render/router.py` | Render, đặt lại bản render: kiểm tra. Render hàng loạt: lọc |
| `translation/srt_jobs_router.py` | Dịch file SRT: kiểm tra |
| `markets/router.py` | Thêm thị trường: `require_admin`. Sửa thị trường, tải, chọn, xóa giọng mẫu, thuật ngữ riêng: kiểm tra. Thuật ngữ sửa và xóa kiểm tra theo thị trường của thuật ngữ đó |

`GET /markets` vẫn trả mọi thị trường, thêm trường `canUse`. Không lọc bớt vì giao diện cần tên của mọi thị trường để hiện kết quả có sẵn. Snapshot OpenAPI đổi theo.

## Giao diện

Không thêm màn hình, không thêm badge hay câu giải thích.

- Ô chọn thị trường (`MarketCheckboxGroup`, trang Dịch SRT): chỉ liệt kê thị trường được cấp. Thị trường không được cấp đã gắn sẵn vẫn hiện, bị khóa, và không bị bỏ khi lưu.
- Bước 2, 3, 4: nút chạy và sửa của thị trường không được cấp bị khóa. Nút xem, tải, dừng giữ nguyên.
- Nút "Dịch" và "Dịch lại" của cả video hiện gửi đích danh mọi thị trường của video (`useTaskPipelineActions.ts`). Đổi thành chỉ gửi thị trường được cấp, nếu không mọi video có nhiều thị trường sẽ bị từ chối. Máy chủ vẫn giữ quy tắc 8.
- Trang Thị trường: thành viên không thấy nút thêm. Thị trường không được cấp vẫn trong danh sách nhưng không mở được phần sửa.
- Tài khoản chưa được cấp gì: ô chọn ghi "Bạn chưa được cấp thị trường nào."

## Google Sheet

Script ở `scripts/market_access_sheet.gs`, dán vào Apps Script của file.

| Trang | Cột | Sửa được |
| --- | --- | --- |
| Tài khoản | Email, Họ tên, Mật khẩu, Vai trò, Trạng thái, Số thị trường, Ngày tạo, Ghi chú, Kết quả | Họ tên, Mật khẩu, Trạng thái, Ghi chú; Email ở dòng mới |
| Phân quyền | Email, Họ tên, mỗi thị trường một cột tick, Kết quả | Ô tick |
| Thị trường | Mã, Tên, Ngôn ngữ, Đang dùng (tick), Số người được cấp, Kết quả | Đang dùng |
| Nhật ký | Thời gian, Người bấm, Đối tượng, Thay đổi | Tự ghi, không ghi mật khẩu |

Menu "Phân quyền":
- **Thiết lập:** nhập địa chỉ hàm, tạo mã bí mật ngẫu nhiên và hiện để dán lên Supabase, bật tự tải khi mở file. Lưu trong Script Properties.
- **Tải danh sách:** cũng tự chạy khi mở file. Gộp dữ liệu mới vào bảng, giữ các ô đã sửa mà chưa áp dụng và cột Ghi chú.
- **Áp dụng:** gửi phần đã đổi của cả ba trang, hỏi xác nhận kèm tóm tắt, ghi kết quả từng dòng và nhật ký.

**Cột thị trường** gắn với id của thị trường, không gắn với mã:

| Việc xảy ra | Trang Phân quyền |
| --- | --- |
| Thêm thị trường (trong app) | Có cột mới, chưa tick ai |
| Tắt | Cột tô xám, giữ tick |
| Đổi mã | Đổi tên cột, giữ quyền |
| Xóa | Cột mất ở lần tải sau |

**Mật khẩu:** áp dụng thành công thì script xóa trắng ô. Mật khẩu vẫn còn trong lịch sử phiên bản của Sheet, người dùng đã chấp nhận.

File để riêng tư. Ai sửa được file thì có toàn bộ quyền của hàm, nên chỉ chia sẻ cho quản trị viên.

## Thứ tự triển khai

1. Quản trị viên đồng ý, chạy migration `1002` (code cũ vẫn chạy bình thường).
2. Cập nhật code trên mọi máy.
3. Tạo Sheet, dán script, chạy "Thiết lập". Cài hàm và mã bí mật trên trang Supabase.
4. Bấm "Tải danh sách", bỏ tick thị trường không muốn cấp, bấm "Áp dụng".

Cần thử lúc cài, tài liệu Supabase không nói rõ: tắt `verify_jwt` trên trang quản trị (nếu không được thì cài bằng CLI), tạo tài khoản khi đã tắt đăng ký công khai, và khóa mới có quyền ghi hai bảng `profiles`, `markets`.

Quay lui: đưa code về bản cũ là hết chặn, cột mới không ảnh hưởng code cũ. Tắt hàm thì Sheet ngừng tác dụng, quyền đã áp dụng vẫn còn.

## Phạm vi, rủi ro, kiểm tra

- **File:** 35 file code (17 backend gồm migration và bộ mở app, 1 hàm Supabase, 1 script Sheet, 16 giao diện), 4-5 file test, cùng tài liệu. Danh sách chính xác nằm trong plan.
- **Rủi ro:** trung bình. Đổi database chung; bỏ sót một đường gọi API thì vẫn lách được.
- **Test khi làm:** `auth`, `markets`, `pipeline`, `narration`, `render`, `translation`, `core`, `contracts`, và các test giao diện liên quan. Mỗi API bị chặn có một test 403 cho thành viên không được cấp và một test cho người được cấp. SQL của migration được kiểm tra dạng văn bản như `test_alembic_baseline.py`; phần tính quyền của hàm Supabase có test riêng, không gọi mạng. Hàm và Sheet được thử tay với một tài khoản thử, sau khi người dùng đồng ý.
- **Tài liệu:** `CHANGELOG`, `STATUS`, `architecture`, `decisions` (thay quyết định "mọi thành viên thêm và sửa thị trường"), `PRD` mục 3, `README` (cách tạo Sheet).

## Để người làm tự quyết

Tên biến, cách chia hàm trong script, thứ tự làm, cách khóa nút cho khớp giao diện hiện có.
