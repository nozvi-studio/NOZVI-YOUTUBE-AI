# Chọn file khi xóa video, nút dọn cache

Ngày: 2026-12-25. Nhánh: `feat/delete-video-files` (tách từ `dev`). Người dùng chọn hướng chính quy ngày 2026-12-25.

## Mục đích

Nút "Xóa" hiện xóa hẳn cả thư mục video, gồm cả video gốc. Người dùng muốn thấy các file trong thư mục,
chọn file cần xóa, và có một nút dọn cache trong Cài đặt.

## Các hướng đã xét

| Hướng | Đánh đổi |
| --- | --- |
| Chỉ xóa file | Ít file sửa. App vẫn báo "đã xong" cho bước đã mất file, bấm xem hoặc tải sẽ lỗi |
| **Xóa file và đưa bước đó về "chưa làm"** (đã chọn) | Nhiều file sửa hơn. Danh sách luôn đúng với file trên ổ đĩa |

## Popup xóa video

- Liệt kê mọi file trong thư mục video: loại file bằng tiếng Việt, tên file, dung lượng. File tạm và file ẩn không hiện.
- Không tick gì: nút là "Xóa toàn bộ video (8,1 GB)", chạy đúng luồng xóa hiện có.
- Có tick: nút là "Xóa 2 file đã chọn (208 MB)". Video vẫn ở trong danh sách.
- Tick hết: giống không tick gì.
- Tick video gốc: hiện cảnh báo "Không còn video gốc thì không đọc lại phụ đề hay render lại được."
- Không tải được danh sách file: báo lỗi, khóa nút xóa và có nút tải lại. Không cho xóa hết khi người dùng chưa thấy danh sách.
- Popup dùng chung cho 4 bảng (phụ đề, dịch, giọng đọc, render).

## Xóa từng file

| File | Kéo theo | Trạng thái sau khi xóa |
| --- | --- | --- |
| Video gốc | Không | Giữ nguyên |
| Phụ đề gốc `<tên>.srt` | File điểm `<tên>.score.json` | Bước phụ đề thành "đã hủy", bấm thử lại để đọc lại |
| Bản dịch `<tên>.<MÃ>.srt` | Không | Thị trường đó về "chưa dịch" |
| Giọng đọc `<tên>.<MÃ>.mp3` | Bản nội bộ trong `.narration/` | Có lời đọc thì về "chờ duyệt", giữ lời đã sửa. Không có thì xóa dòng trạng thái |
| Video hoàn chỉnh `<tên>.<MÃ>.mp4` | Không | Về "chưa render" |
| Âm thanh đã tách, file khác | Không | Giữ nguyên, render sau tự tách lại |

- Xóa hẳn, không qua thùng rác, để ổ đĩa trống ngay.
- Không đụng tới các bước sau: xóa bản dịch thì giọng đọc và video đã có vẫn dùng được.
- Video đang đọc phụ đề, dịch, tạo giọng hoặc render: từ chối (409) và nói rõ lý do.
- File đang được mở nên không xóa được: báo tên file, giữ nguyên trạng thái của file đó, các file khác vẫn xóa.
- Chỉ nhận tên file có thật trong thư mục video. Đường dẫn, thư mục con, liên kết đều bị từ chối.
- Ai xóa được video thì xóa được file của video đó, như hiện nay.

## Danh sách video khi thiếu video gốc

Bộ quét `data/` hiện nhận nhầm `<tên>.KR.mp4` là video gốc khi video gốc đã mất, và ẩn cả video khi không còn video gốc
lẫn phụ đề gốc, dù file khác vẫn chiếm ổ đĩa. Sửa: file có mã thị trường đã biết không bao giờ là video gốc;
thư mục còn bản dịch, giọng đọc hoặc video hoàn chỉnh vẫn hiện.

## Nút dọn cache

- Ở Cài đặt, mục "Quản lý dung lượng & Môi trường chạy". Chỉ quản trị viên thấy, như mục này hiện nay.
- Bấm thì hỏi xác nhận, rồi xóa hẳn 5 nhóm: đệm giọng đọc từng câu, đệm bản dịch, file tạm khi tách phụ đề, file tạm chưa
  hoàn tất, bản xem nhanh cũ. Không tính tuổi file, nhưng bỏ qua file vừa dùng trong 1 giờ.
- Không đụng tới âm thanh đã tách và video đã xóa chữ, vì tạo lại lâu. Hai nhóm này vẫn dọn được ở bảng bên dưới.
- Có video đang xử lý hoặc đang tải lên: từ chối và báo chờ xong, để không xóa file tạm đang dùng.
- Phần dọn theo nhóm và dọn tự động giữ nguyên.

## Ngoài phạm vi

Không đổi luồng xóa toàn bộ, không thêm xóa hàng loạt nhiều video, không migration, không ghi lên Supabase.
