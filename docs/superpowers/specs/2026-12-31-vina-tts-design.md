# Thiết kế: thêm vina-tts làm nhà cung cấp giọng đọc

Trạng thái: người dùng đã duyệt 2026-12-31. Nhánh `feat/vina-tts`, tách từ `dev`.

## Mục đích

Lồng tiếng nhiều ngôn ngữ bằng vina-tts-langs, chạy trên CPU, không tốn tiền. Người dùng tự chọn nhà cung cấp
cho máy của mình, không ảnh hưởng máy khác.

## Người dùng đã chốt

- Chọn nhà cung cấp trong Cài đặt hoặc ở bước 3, không gắn với từng thị trường.
- Chọn xong bấm Lưu thì giữ luôn, mở lại app không về mặc định.
- Chấp nhận dùng giọng có sẵn của vina-tts (không nhân bản được giọng cho tiếng nước ngoài).
- Hiện danh sách giọng có sẵn để người dùng chọn.

## Hành vi

### Chọn nhà cung cấp

- Cài đặt và bước 3 cùng sửa một lựa chọn, lưu ở `data/.nozvi_machine.json`. Lưu ở một nơi thì nơi kia hiện theo.
- Nút Lưu chỉ bật khi lựa chọn khác với bản đã lưu. Chưa bấm Lưu thì chưa có tác dụng.
- Máy chưa lưu lần nào thì theo công tắc chung của quản trị viên.
- Bản nháp ghi nhà cung cấp đã lưu lúc bấm tạo giọng và giữ tới khi xong; đổi lựa chọn không ảnh hưởng việc đang chạy hay đang chờ.
- Thành viên chọn được OmniVoice và vina-tts. Gemini tốn tiền nên chỉ quản trị viên chọn được, hoặc khi công tắc chung là Gemini.
  Backend kiểm tra quyền này, không chỉ ẩn trên giao diện.
- Đổi nhà cung cấp không làm video đã có giọng bị coi là phải làm lại. Bấm "Tạo lại" thì dùng nhà cung cấp đã lưu.

### Ngôn ngữ

- vina-tts đọc: en, ko, ja, id, es, fr, ar, hi, ru, tr.
- Model vina-tts-langs không có fil, th, vi, nên thị trường dùng các tiếng này tự dùng OmniVoice. Dòng của video ghi nhà cung cấp thật sự được dùng.
- Cần OmniVoice mà máy không có thì báo lỗi rõ, không đọc bằng giọng khác.

### Danh sách giọng

- Form Thị trường có mục giọng vina-tts: 5 giọng nữ (F1-F5), 5 giọng nam (M1-M5), chọn 1 nam và 1 nữ, có nút nghe thử.
- Tên hiển thị "Nữ 1" đến "Nữ 5", "Nam 1" đến "Nam 5".
- Nghe thử đọc một câu mẫu bằng ngôn ngữ của thị trường, do vina-tts trên máy tạo và lưu tạm để lần sau nghe ngay.
- Mục này hiện khi máy đã cài vina-tts và ngôn ngữ được hỗ trợ, không phụ thuộc nhà cung cấp đang chọn.
- Lưu trên máy theo mã thị trường, ở trường riêng, không dùng chung ô tên giọng của Gemini. Chưa chọn thì dùng F1 và M1.
- Thành viên chỉ đổi được giọng của thị trường được cấp, như giọng hiện nay.

### Tạo giọng

- Giữ các bước hiện có: khớp thời lượng từng câu, rút gọn câu quá dài, bộ nhớ đệm từng câu, báo tiến độ, hủy.
- Câu cao trào chỉ tăng âm lượng.
- Chạy trên CPU, không giữ lượt card đồ họa. Số câu chạy cùng lúc theo chế độ phần cứng của máy.
- Chi phí 0 USD, có trong nhật ký như OmniVoice.

### Cài đặt trên máy

- Ghim vina-tts 0.3.0 (commit `890c27e`). Bộ cài dựng từ mã nguồn, tải model và kiểm SHA-256: `langs.vina` 85 MB, và model tiếng Việt 130 MB vì máy chủ vina-tts không mở được nếu thiếu, dù app không dùng tới.
- Mở `setup-nozvi.bat` là tự cài phần còn thiếu, không cần gõ thêm gì. vina-tts cài lỗi thì chỉ cảnh báo, các phần khác vẫn cài tiếp.
- `start-nozvi.bat` mở máy chủ vina-tts ẩn, chỉ nhận kết nối từ chính máy. Chưa cài thì bỏ qua và ô chọn không có vina-tts.

## Không làm

- Không nhân bản giọng, không dùng phần đọc tiếng Việt của vina-tts, không dùng phần nghe ra chữ.
- Không đổi database chung, không cần migration.
- Không thay mặc định hiện nay: máy chưa chọn gì thì chạy y như cũ.

## Các hướng đã xét

| Hướng | Đánh đổi | Kết quả |
| --- | --- | --- |
| Thêm vào công tắc chung | Ít file nhất, nhưng đổi giọng của mọi máy cùng lúc | Bỏ |
| Chọn theo từng thị trường | Chính xác, nhưng cần thêm cột trên database chung | Bỏ |
| Chọn theo phiên, đóng tab là về mặc định | Phải chọn lại mỗi lần mở app | Bỏ |
| Chọn và lưu theo máy | Không đụng database; hai máy có thể ra giọng khác nhau | Người dùng chọn |

## Rủi ro

- vina-tts mới phát hành cuối tháng 12/2026. Chất lượng từng ngôn ngữ chưa được nghe thử trên phụ đề thật.
- Giấy phép OpenRAIL-M của model: cấm giả giọng, và phải cho người nghe biết đó là giọng máy.
- Hai nhà cung cấp trong cùng một kênh cho ra hai giọng khác nhau.
