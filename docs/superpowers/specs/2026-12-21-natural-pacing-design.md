# Giọng đọc tự nhiên hơn: siết ngân sách độ dài khi dịch

> Đã thay bằng `2026-12-21-merge-fragments` (gộp câu). Thử nghiệm siết ngưỡng không giảm dòng đọc dồn ở đoạn khó và làm bản dịch kém đi, nên bỏ.

Ngày: 2026-12-21. Nhánh: `feat/natural-pacing`.

## Mục tiêu và lý do

Giọng đọc nghe vội. Người dùng nghe bộ so sánh và chọn bản "không ép vào khung thời gian", và muốn chỉ tăng tốc những câu thật sự quá dài.

Số đo trên 400 câu ngẫu nhiên của `TT142422` (KR, đọc tốc độ 1.0, không ép khung):

- 57,5% câu vừa khung, nhưng vẫn bị đọc nhanh 15% vì thị trường đặt tốc độ 1.15.
- 14% câu cần tăng tối đa 1,2 lần (mức trần của tiếng Hàn). Mức này ổn.
- 28,5% câu dài quá 1,2 lần và bị kéo nén tới 3,5-4,5 lần (`fit_pcm_to_window`). Đây là tiếng đọc vội.
- 87% của nhóm 28,5% là bản dịch vượt ngân sách `max_chars`. Bước dịch đã có lượt rút gọn câu vượt ngân sách, nhưng chỉ bắt câu dài hơn `max(1,35 × max_chars, max_chars + 8)`. Với tiếng Hàn câu ngắn (khung 0,8 giây cho 6 ký tự), mức +8 không bao giờ chạm: bắt được 0%.

## Không làm

- Không cho OmniVoice đọc lại câu dài. Nhóm cần tăng tối đa 1,2 lần đã ổn, còn câu bị vội là do bản dịch dài.
- Không đổi tốc độ đọc của thị trường trong code hay cơ sở dữ liệu. Người dùng tự đặt KR 1.15, PH 1.1, VI 1.15 về 1.0 trong trang Thị trường.
- Không đổi khung thời gian (`SLOT_MAX_SPILLOVER_MS`): chỉ 1% câu quá dài còn chỗ trống phía sau.
- Không đổi API, cơ sở dữ liệu, giao diện, hay cờ `over_budget` của màn hình so sánh SRT (đã dùng ngưỡng `> max_chars`).

## Các hướng đã cân nhắc

| Hướng | Bắt được trong nhóm đọc vội | Câu phải rút gọn | Quyết định |
| --- | --- | --- | --- |
| Giữ ngưỡng cũ (1,35x và +8) | 0% | 0% | Loại |
| Siết vừa: dài hơn ngân sách 10%, ít nhất 1 ký tự | 78% | 28% | **Chọn** (người dùng duyệt) |
| Siết tối đa: dài hơn ngân sách 1 ký tự | 87% | 34% | Loại: cắt nhiều hơn, dễ mất ý, tốn thêm lượt gọi AI |

## Thiết kế

1. `translation_engine.py`: câu vào lượt rút gọn khi `len(text) > max(round(max_chars × 1,1), max_chars + 1)`. Đặt hệ số và mức tối thiểu thành hằng số có tên, gom vào một hàm nhỏ để test được.
2. `srt_translator.py`: khóa bộ nhớ đệm lô dịch thêm phiên bản ngưỡng, để dịch lại một video thì chạy lại với ngưỡng mới thay vì trả bản dịch cũ đã lưu.

## Ràng buộc

- Lượt rút gọn đã có sẵn, mỗi lô tối đa một lượt gọi thêm. Không thêm lượt gọi mới.
- Đổi khóa bộ nhớ đệm nghĩa là video đang dịch dở sẽ dịch lại từ đầu một lần.
- Tài liệu: CHANGELOG, STATUS, decisions.
