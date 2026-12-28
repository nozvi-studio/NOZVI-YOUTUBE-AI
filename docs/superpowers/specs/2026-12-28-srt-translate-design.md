# Trang dịch SRT riêng

Ngày: 2026-12-28. Nhánh: `feat/srt-translate` (tách từ `dev`). Người dùng chọn hướng B ngày 2026-12-28.

## Mục đích

Người dùng có sẵn file SRT và chỉ cần bản dịch, không cần video. Hiện tại muốn dịch phải đưa cả video vào pipeline.
Trang mới nhận file SRT, dịch sang một hoặc nhiều thị trường, hiện tiến độ, danh sách và chi tiết từng file.

## Các hướng đã xét

| Hướng | Đánh đổi |
| --- | --- |
| A. Coi SRT như một "video" trong `dub_tasks` | Ít file hơn. Mọi nơi xử lý video phải nhớ loại trừ SRT, dễ lọt vào danh sách hoặc bị quét nhầm |
| **B. Danh sách riêng, dùng chung lõi dịch** (đã chọn) | Nhiều file hơn. Không đụng tới 4 bước, và hai nơi luôn dịch giống nhau |

## Không làm

- Sửa bản dịch ngay trên trang, tạo giọng đọc từ SRT, nhận định dạng khác SRT.
- Lấy SRT từ Google Drive, đưa SRT vào pipeline video.

## Trang "Dịch SRT"

Đường dẫn `/translate-srt`, nằm trong nhóm "Không gian làm việc", dưới "TransVoice Pipeline".

```
 Kéo thả file .srt vào đây, hoặc bấm để chọn

 Tất cả | Chưa dịch | Đang dịch | Đã xong | Lỗi | Đã dừng            Tìm...
 Tên file    Số câu  Thị trường    Trạng thái  Tiến độ          Thao tác
 phim-a.srt  1.204   [KR, VN  v]   Đang dịch   KR ██████░░ 62%  [Dừng] [Xem chi tiết] [Tải về] [Xóa]
 phim-b.srt    310   [Chọn..  v]   Chưa dịch                    [Dịch] [Xem chi tiết] [Tải về] [Xóa]
```

- **Thêm file:** thả vào là file lên danh sách ngay, chưa dịch gì (người dùng yêu cầu ngày 2026-12-28, thay cho khung chờ gửi riêng). Tối đa 20 file mỗi lượt, 5 MB mỗi file. File hỏng không chặn file khác: app báo tên và lý do của từng file bị bỏ.
- **Chọn thị trường:** riêng cho từng file, ngay trên dòng, bằng cùng ô chọn với bảng render. Chọn xong bấm "Dịch". File đã dịch vẫn tick thêm được, app chỉ dịch phần chưa xong. Mọi thị trường đang tick đều xong thì nút là "Dịch lại" và dịch lại đúng các thị trường đó. Chỉ hiện thị trường đang bật.
- **Danh sách:** mới nhất ở trên, mỗi thị trường một thanh tiến độ. Tiến độ tự cập nhật. Tìm theo tên, lọc theo trạng thái.
- **Xem chi tiết:** dùng lại cửa sổ so sánh của bước dịch: câu gốc và bản dịch cạnh nhau, đổi thị trường, xem nhiều thị trường cùng lúc, tải file gốc và bản dịch. Không có mục đọc chữ trên hình và SRT có nhãn người nói.
- **Dừng:** áp dụng cho mọi thị trường đang chạy của file. Đoạn đang gửi đi vẫn chạy nốt rồi mới dừng.
- **Dịch lại:** cho thị trường lỗi, đã dừng hoặc đã xong. Thị trường lỗi hoặc đã dừng dùng lại các đoạn đã dịch.
- **Xóa:** xóa file gốc, bản dịch và phần dịch dở. Phải dừng trước nếu đang dịch.

## Đọc file SRT

- Bảng mã: UTF-8 (có hoặc không có BOM), UTF-16, rồi GBK/GB18030.
- Chấp nhận mốc giờ dùng dấu chấm (`00:00:01.500`) và giờ một chữ số.
- Đánh lại số thứ tự từ 1. Lõi dịch ghép câu theo số thứ tự, nên file bị trùng số sẽ bị gán nhầm câu nếu không đánh lại.
- Câu nhiều dòng gộp thành một dòng, giống pipeline. Câu trống bị bỏ mà không kéo theo câu sau.
- File UTF-8 hỏng vài byte vẫn đọc theo UTF-8. Không nhận ra bảng mã thì từ chối.
- Không còn câu nào thì từ chối: "File không có dòng phụ đề hợp lệ."

## Dịch

- Cùng prompt, ghi chú thị trường, bảng thuật ngữ, chuỗi nhà cung cấp, số ký tự/giây riêng từng máy và cách kiểm tra ngôn ngữ như bước dịch. Tách phần này trong `srt_translator.py` thành một hàm mà cả hai nơi cùng gọi. Bước dịch của video giữ nguyên hành vi.
- Câu mà bản dịch trả về trống thì giữ câu gốc, để số dòng luôn bằng file gốc.
- Tối đa 3 thị trường dịch cùng lúc trên trang này, phần còn lại xếp hàng, tránh vượt giới hạn lượt gọi của nhà cung cấp.
- **Chi phí** (người dùng yêu cầu thêm ngày 2026-12-28): ghi vào thống kê chung với loại riêng `srt_translation`, để sau này tách ra được nếu cần. Trang Dịch SRT và bước 2 của pipeline dùng chung một thành phần (`TranslationCostPanel`): model, tổng hôm nay, tổng 7/14/30 ngày và bảng theo ngày. Số liệu là tổng dịch video và dịch SRT, không gồm giọng đọc. Mỗi file có cột chi phí, cộng dồn các lần dịch xong, lưu trên máy.
- **Nhật ký:** thêm file, bắt đầu, xong, lỗi, dừng, xóa đều ghi kèm tên file (`srt_job_*`), có bộ lọc "Dịch file SRT" riêng. Ghi ở nền, cloud chậm không làm trang phải chờ.
- App tắt giữa chừng: khi mở lại, việc đang dịch hoặc đang chờ chuyển thành lỗi kèm nút "Dịch lại".

## Dữ liệu

Chỉ nằm trên máy, không đổi cấu trúc cloud.

| Nơi | Nội dung |
| --- | --- |
| Bảng `srt_jobs` | Mã, người gửi, tên file, số câu, ngày tạo |
| Bảng `srt_job_markets` | Một dòng cho mỗi file và thị trường: mã thị trường, trạng thái, phần trăm, lỗi |
| `data/_SRT/<tên>/` | `<tên>.srt` và `<tên>.<MÃ THỊ TRƯỜNG>.srt`. Trùng tên thì thêm " (2)" (đổi từ folder ẩn `.srt-jobs` theo yêu cầu ngày 2026-12-28) |

- Mỗi thị trường một dòng riêng, để nhiều thị trường cập nhật cùng lúc không ghi đè nhau.
- Phần quét video bỏ qua `_SRT`.
- Mọi tài khoản trên cùng máy thấy danh sách của nhau, giống video.
- Trạng thái: `queued`, `translating`, `stopping` (đang chờ đoạn cuối), `completed`, `failed`, `idle` (đã dừng).
- Bản dịch cũ vẫn tải được khi đang dịch lại hoặc đã dừng giữa chừng.

## API

| Đường dẫn (`/api/v1/srt-jobs`) | Việc |
| --- | --- |
| `POST /` | Thêm file vào danh sách (multipart). Trả về file đã nhận và file bị bỏ |
| `GET /` | Danh sách |
| `GET /{id}/compare` | Dữ liệu so sánh, cùng dạng với bước dịch |
| `GET /{id}/download?marketCode=` | Tải bản dịch. Không có mã thì tải file gốc |
| `POST /{id}/translate` | Dịch hoặc dịch lại các thị trường đã chọn |
| `POST /{id}/cancel` | Dừng |
| `DELETE /{id}` | Xóa. Đang dịch thì trả 409 |

Tiến độ đi qua kết nối cập nhật đang có, thêm sự kiện `srt_job_update`. Không mở kết nối mới.

## Giới hạn đã biết

- Bản dịch có thể lệch dòng ở một đoạn ngắn, như đã gặp ở TT142422. Lỗi nằm ở phần dùng chung, sửa trên nhánh riêng.
- File Big5 (phồn thể cũ) có thể đọc ra chữ sai. Xem chi tiết sẽ thấy ngay ở cột câu gốc.
