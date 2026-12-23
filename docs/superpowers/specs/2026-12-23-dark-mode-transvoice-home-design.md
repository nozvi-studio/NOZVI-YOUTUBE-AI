# Dark mode mặc định và TransVoice làm tab chính

Ngày: 2026-12-23. Nhánh: `feat/dark-mode-transvoice-home`.

## Mục đích

- Mở app là vào ngay công việc chính (TransVoice), không phải trang Research.
- Giao diện mặc định tối, vẫn chuyển về sáng được.

## Quyết định của người dùng

- TransVoice là tab chính: `/` mở bước 1 của TransVoice, TransVoice đứng đầu thanh bên. Research vẫn vào được qua thanh bên và `/research`.
- Dark mode theo hướng "đổi màu tại một chỗ": bộ giá trị tối cho biến màu chung trong `index.css`, và các họ màu cố định (emerald, amber, red, rose, indigo, sky, blue, teal, violet) chuyển thành biến trong `tailwind.config.js` để tự đổi theo. Không thêm `dark:` vào từng component.
- Mặc định tối, có nút chuyển Sáng/Tối trong Cài đặt (mục "Tùy chọn vận hành"), mỗi máy tự nhớ (localStorage).

## Mục tiêu

1. Lần đầu mở (chưa chọn): tối. Đã chọn: theo lựa chọn đã lưu.
2. Nền tối hiện ngay khi tải trang, không nháy trắng (đặt class trước khi React chạy).
3. Badge, hộp cảnh báo, nút màu vẫn đọc rõ ở cả hai chế độ.
4. Chữ trên giao diện tiếng Việt, không lộ thuật ngữ nội bộ.

## Không làm

- Không theo chế độ sáng/tối của hệ điều hành.
- Không lưu lựa chọn lên cloud.
- Không thiết kế lại màu của giao diện sáng.

## Các hướng đã cân nhắc

- **Đổi màu tại một chỗ (đã chọn):** 4-6 file, màn hình mới tự có màu tối; vài chỗ có thể cần chỉnh tay.
- Thêm `dark:` vào từng class trong 57 file: kiểm soát từng chỗ nhưng diff rất lớn, dễ sót.

## Để người làm tự quyết

- Cách đảo thang màu cho chế độ tối (đề xuất: 50 đổi với 950, 100 với 900, ..., giữ 500/600 cho nút có chữ trắng).
- Xử lý màu trung tính (`slate`, `gray`, `white`, `black`): khung nền tối cố định (console log, khung video) giữ nguyên; chỗ dùng màu sáng làm nền thì đổi sang biến chung.
- Bộ màu tối cụ thể cho các biến chung.
