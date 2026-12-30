# Khóa cấu hình dùng chung: thiết kế

**Vì sao:** một số mục ở trang Thị trường áp dụng cho cả nhóm, nhưng thành viên nào cũng sửa được. Sửa nhầm thì bản dịch và giọng đọc của mọi người đổi theo.

**Đã chốt (2026-12-30):** chỉ quản trị viên sửa được phần dùng chung, gồm cả mã, tên, ngôn ngữ đích, ghi chú dịch và toàn bộ bảng thuật ngữ. Thành viên chỉ chỉnh cách đọc của thị trường được cấp; các mục này lưu riêng từng máy nên không ảnh hưởng người khác. Thay quyết định ngày 2026-12-24 "mọi thành viên được sửa nhà cung cấp và prompt chung" và phần "thành viên sửa các cấu hình khác" ngày 2026-12-29.

## Quyền sau khi làm

| Mục | Quản trị viên | Thành viên |
| --- | --- | --- |
| Nhà cung cấp giọng đọc, địa chỉ OmniVoice, model Gemini, thứ tự nhà cung cấp dịch, prompt dịch | Sửa | Không thấy khung này |
| Bảng thuật ngữ, cả riêng từng thị trường lẫn cho mọi thị trường | Thêm, sửa, bật tắt, xóa | Chỉ xem |
| Mã, tên, ngôn ngữ đích, ghi chú dịch của thị trường | Sửa | Thấy, không sửa |
| Bật tắt, thêm, xóa thị trường | Có | Không (như cũ) |
| Hệ số độ dài, tốc độ đọc, giọng và lời thoại mẫu, cao trào | Mọi thị trường | Thị trường được cấp (như cũ) |

## Các hướng đã cân nhắc

| Hướng | Đánh đổi | |
| --- | --- | --- |
| Khóa phần chung, chừa mã, tên, ngôn ngữ | Đổi nhầm ngôn ngữ vẫn làm sai bản dịch của cả nhóm | |
| Khóa thêm mã, tên, ngôn ngữ; chừa ghi chú dịch và thuật ngữ riêng | Một người sửa vẫn đổi bản dịch của người khác cùng thị trường | |
| Khóa mọi mục dùng chung | Gặp tên nhân vật mới hay cần đổi xưng hô, thành viên phải nhờ quản trị viên | **Người dùng chọn** |

## Cách làm

- Máy chủ từ chối (403) trước khi ghi. Giao diện chỉ ẩn hoặc khóa cho khớp, không phải lớp bảo vệ.
- Yêu cầu có lẫn một mục bị khóa thì từ chối cả yêu cầu, không lưu một nửa.
- Đọc cấu hình chung và kiểm tra kết nối giọng đọc qua API vẫn mở, vì trang Thị trường và bước dịch cần đọc.
- Giao diện không thêm lời giải thích: ô bị khóa chỉ mờ đi. Ghi chú dịch vẫn cuộn và chép được.

## Không làm

- Nhật ký "ai sửa cấu hình gì": việc riêng, sẽ đề xuất sau.
- Không đổi database, Google Sheet hay hàm Supabase.

## Tôi tự quyết, người dùng có thể đổi

- Ẩn cả khung cấu hình chung với thành viên. Hệ quả: họ không còn nút kiểm tra kết nối giọng đọc. Tên nhà cung cấp và model vẫn hiện ở khung chi phí; prompt vẫn xem được ở từng thị trường.

## Giới hạn

- Quyền được kiểm tra bởi app trên từng máy. Máy chưa cập nhật code thì thành viên ở máy đó vẫn sửa được phần chung.
