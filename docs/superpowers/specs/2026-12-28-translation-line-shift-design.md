# Bản dịch không còn lệch dòng

Ngày: 2026-12-28. Nhánh: `fix/translation-line-shift` (tách từ `feat/srt-translate`). Người dùng chọn hướng chính quy ngày 2026-12-28.

## Lỗi

App gửi mỗi lượt 50 câu kèm số thứ tự. Model gộp hai câu ngắn thành một nhưng vẫn đếm tiếp, nên các câu sau bị đẩy lên một dòng và cuối lượt thiếu câu.
App xin dịch bù đúng câu cuối bị thiếu, đủ 50 câu thì coi là xong. Đoạn lệch ở giữa không ai biết.

Bằng chứng: 5 chỗ lệch dò kỹ ở TT012410 và TT142422 đều hết đúng ở cuối lượt 50 câu. Model giả gộp 2 câu cho ra lỗi y hệt.
Bước rút gọn câu dài cũng ghép kết quả theo số thứ tự, nên có cùng rủi ro.

## Các hướng đã xét

| Hướng | Đánh đổi |
| --- | --- |
| Lượt nào thiếu câu thì chia nhỏ dịch lại | 1 file. Không bắt được khi model gộp một chỗ, tách chỗ khác nên vẫn đủ số |
| **Chép lại đầu câu gốc và so từng câu** (đã chọn) | Nhiều file hơn, thêm ít token. Bắt được cả hai trường hợp |

## Cách làm

- Mỗi câu gửi đi có thêm `source`: 6 ký tự đầu của câu gốc. Model phải chép lại `source` **trước** khi viết bản dịch, nên nó buộc phải nhìn đúng câu đang dịch.
- Câu gốc không phải chữ Trung, Nhật thì `source` dài 16 ký tự, vì 6 ký tự không đủ phân biệt hai câu gần giống nhau.
- Câu đứng ngay trước một câu thiếu hoặc sai chỗ cũng được dịch lại, vì có thể nó đang mang luôn ý của câu sau.
- App chỉ nhận một câu khi cả số thứ tự và `source` cùng khớp. So sau khi bỏ dấu câu và khoảng trắng, không phân biệt hoa thường.
- Một `source` xuất hiện ở sai số thứ tự thì câu mang đúng `source` đó cũng không được nhận: có thể nó chỉ là nửa sau của một câu bị tách.
- Bản dịch còn chữ Hán, khi ngôn ngữ đích không dùng chữ Hán, coi như chưa dịch. Thêm sau lần đo thật đầu tiên: model chép luôn câu gốc vào chỗ bản dịch ở 10/50 câu của một lượt.
- Câu bị sai, thiếu hoặc trống được dịch lại, không vá riêng câu cuối nữa:
  1. Gửi lại theo nhóm tối đa 10 câu, kèm 3 câu trước và 3 câu sau làm ngữ cảnh. So lại như trên.
  2. Câu nào vẫn sai thì gửi riêng từng câu. Chỉ có một câu nên không thể lệch.
- Sau hai bước mà vẫn trống thì giữ câu gốc, như hiện tại.
- Model không trả `source` ở bất kỳ câu nào: vẫn nhận nếu đủ mọi số thứ tự, và ghi cảnh báo vào log. Thiếu câu thì đi qua hai bước trên. Nhờ vậy model lạ không làm app gọi lại vô tận.
- Bước rút gọn cũng so `source`. Câu không khớp thì giữ bản chưa rút gọn.
- Phần dịch dở lưu từ bản cũ không được dùng lại, vì có thể đã lệch.
- Log ghi số câu phải dịch lại của mỗi lượt.

## Không làm

- Sửa bản dịch đã có. TT012410, TT142422 và video cũ cần dịch lại nếu bị lệch.
- Đổi prompt chung, số câu mỗi lượt hay model.
- Công cụ dò lệch cho bản dịch cũ.

## Giới hạn còn lại

Model chép đúng `source` nhưng vẫn viết nghĩa của câu bên cạnh thì app không biết. Bước đo với dịch vụ thật (task 4) cho biết việc này còn xảy ra không.
