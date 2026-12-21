# Gộp các dòng phụ đề nói liền mạch thành một câu khi tạo giọng

Ngày: 2026-12-21. Nhánh: `feat/natural-pacing`. Thay cho phần siết ngưỡng dịch trong `2026-12-21-natural-pacing-design.md`.

## Mục tiêu và lý do

Giọng đọc OmniVoice nghe vội ở các đoạn thoại dồn dập. Phụ đề thường cắt một câu nói thành 2-4 dòng ngắn ("우리 쪽 해운회사를 써서 / 밀수를 도와주겠다고 / ..."). App đang đọc từng dòng riêng, ép vào khung khoảng 0,8 giây của chính dòng đó, nên phải tăng tốc tới 3-4 lần, và ngữ điệu bị gãy ở mỗi dòng.

Ước lượng trên 2.367 dòng có lời của `TT142422` (KR, tốc độ đọc đo thật 8,15 / 7,22 ký tự/giây cho nam / nữ; cách ước lượng khớp số đo thật 27,9% so với 28,5%):

| Cách đọc | Cần nhanh hơn 1,2 lần | Hơn 1,5 lần | Hơn 2 lần |
| --- | --- | --- | --- |
| Từng dòng (hiện tại) | 27,9% | 13,0% | 3,0% |
| Gộp dòng cùng người, cách nhau tối đa 0,6 giây, câu gộp dài tối đa 8 giây (ước lượng ban đầu) | 13,4% | 1,1% | gần 0 |
| Đo bằng hàm thật, có tính dấu cách khi nối và điều kiện cùng nhân vật | 24,2% | 5,4% | 0,5% |

Thử siết ngân sách ký tự khi dịch (ngưỡng 10%) không giảm số dòng đọc dồn ở các đoạn khó, và làm bản dịch kém đi (đổi tên riêng, cắt ý). Phần đó bị bỏ.

## Mục tiêu

- Với OmniVoice, các dòng liền nhau của cùng một giọng được tạo giọng một lần như một câu, đọc một hơi.
- Màn hình duyệt không đổi: vẫn hiện, sửa, nghe thử từng dòng.
- Tiến độ, cảnh báo chất lượng và báo lỗi vẫn đúng theo từng dòng.

## Không làm

- Không đổi Gemini TTS (mỗi dòng vẫn gọi riêng).
- Không đổi bước dịch, ngân sách ký tự, API, cơ sở dữ liệu, giao diện.
- Không lùi thời gian câu sau (hướng "lùi thời gian" để sau, cho khoảng 1% dòng còn lại).
- Không thêm biến môi trường: các ngưỡng là hằng số trong code.

## Các hướng đã cân nhắc

| Hướng | Kết quả | Đánh đổi | Quyết định |
| --- | --- | --- | --- |
| Siết ngân sách ký tự khi dịch | Không giảm dòng đọc dồn ở đoạn khó | Bản dịch kém đi | Bỏ |
| Lùi thời gian | Không dòng nào quá 1,2 lần | Giọng trễ hình tới 2 giây ở 1% dòng | Để sau |
| **Gộp dòng nói liền mạch** | Dòng cần nhanh hơn 1,5 lần từ 13% xuống 1,1% | Sửa một dòng thì tạo lại cả câu gộp | **Chọn** (người dùng duyệt) |

## Thiết kế

**Quy tắc gộp** (hàm thuần, file mới `narration_grouping.py`): duyệt các dòng có lời theo thứ tự, gộp dòng sau vào câu đang gộp khi:

- cùng vai giọng sau khi xét cao trào (`role`, ví dụ `male` khác `male_climax`),
- cùng nhân vật (`line["character"]`). Thêm khi làm: hai nhân vật nữ nói qua lại dùng chung giọng `female` và bị gộp làm một lượt,
- khoảng lặng giữa hai dòng không quá `MERGE_MAX_GAP_MS = 600`,
- câu gộp tính từ đầu dòng đầu tới cuối dòng sau không quá `MERGE_MAX_SPAN_MS = 8000`.
- chữ của câu gộp không quá `MERGE_MAX_CHARS = 100` (cùng giới hạn với `auto_split_long_lines`). Thêm sau review.

Khung thời gian giữ mức tối thiểu 200 ms như code cũ. Báo cáo cảnh báo đếm `checked` theo số dòng có lời.

**Câu gộp:**

- Chữ: nối chữ đọc được của các dòng. Nối không dấu cách khi hai ký tự giáp nhau đều là chữ Hán, kana hoặc Thái; còn lại nối bằng một dấu cách.
- `line`: bản sao dòng đầu, `end` đổi thành cuối dòng cuối (giữ `index`, `group`, `start` của dòng đầu cho báo lỗi `LineTooLong`).
- `lines`: danh sách các dòng gốc trong câu gộp.
- Khung thời gian: quy tắc cũ áp lên câu gộp (cuối câu gộp + tối đa 1,2 giây, dừng trước câu gộp sau 40 ms).
- `cue_index`: chỉ số dòng đầu.

**Phần còn lại của bước tạo giọng giữ nguyên**, chỉ đổi:

- Tiến độ cộng theo số dòng trong câu gộp, không theo số câu gộp. Tổng vẫn là số dòng có lời.
- Cảnh báo chất lượng và cảnh báo "không có âm thanh" ghi một bản ghi cho mỗi dòng trong câu gộp, với `start` và `end` của dòng đó, để `attach_qc_to_lines` gắn đúng mọi dòng.
- Khóa bộ nhớ đệm từng câu tự khác vì chữ và khung thời gian khác. Video đang dở sẽ tạo lại một lần.

## Ràng buộc

- Đường batch và đường từng câu của OmniVoice đều dùng danh sách câu gộp.
- Tài liệu: CHANGELOG, STATUS, decisions, architecture (module mới), nozvi-pipeline (bước tạo giọng).
- Phần siết ngưỡng dịch trên nhánh được hoàn tác. Giữ phần chặn bản rút gọn sai ngôn ngữ (lỗi thật, độc lập) cùng test của nó.

## Để người làm tự quyết

- Tên hàm phụ và cách tổ chức test, miễn theo Interfaces trong kế hoạch.
