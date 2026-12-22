# Chọn tách âm riêng cho từng video

Ngày: 2026-12-22. Nhánh: `feat/per-video-separation` (tách từ `dev`). Người dùng duyệt ngày 2026-12-22.

## Mục đích

Chế độ tách âm (2 lớp hoặc 3 lớp) hiện chỉ chọn ở Cài đặt và áp dụng cho mọi video render sau đó.
Tách 3 lớp mất khoảng 1 giờ cho video 88 phút, nên người dùng muốn bật 3 lớp chỉ cho video cần.

## Hướng đã chọn

Thêm `separationMode` vào phần chỉnh riêng từng video đã có (`DubTask.render_overrides`, cột JSON),
cùng cách với `maskMode`. Hướng khác đã cân nhắc: hỏi 2 hay 3 lớp lúc bấm render. Bỏ vì không lưu theo video,
dễ quên khi render lại, và lệch với 3 ô chỉnh riêng sẵn có.

## Hành vi

- Bước 4, mỗi dòng video có ô "Tách âm": `Theo Cài đặt (2 lớp | 3 lớp)`, `2 lớp`, `3 lớp`.
- "3 lớp" bị khóa khi dịch vụ chưa cài (`describeSep3Status(...).selectable` là false; dịch vụ cài mà chưa chạy vẫn chọn được, render tự dùng 2 lớp), trừ khi video
  đang chọn sẵn 3 lớp (để vẫn thấy và đổi được). Thiếu AI vẫn chọn được, cảnh báo như hiện nay.
- Ô bị khóa khi video đang render, như các ô khác.
- Cảnh báo 3 lớp ở đầu hàng đợi hiện khi Cài đặt chọn 3 lớp **hoặc** có video đang chọn riêng 3 lớp.
- Render dùng giá trị sau khi đè (`resolve_render_config`), lõi render không đổi.
- Bản xem trước không tách âm, giữ nguyên.

## Ràng buộc

- Không đổi DB, không migration. API thêm trường không bắt buộc `separationMode` trong `TaskRenderOverrides`.
- Chữ trên giao diện tiếng Việt, không emoji, không thuật ngữ nội bộ.
