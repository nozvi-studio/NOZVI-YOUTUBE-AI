# Cài đặt đọc riêng từng máy

Ngày: 2026-12-24. Nhánh: `feat/shared-markets` (chưa merge). Trạng thái: **đã duyệt (2026-12-24)**.

## Mục đích

Mỗi máy tự chỉnh cách đọc cho từng thị trường, không ảnh hưởng máy khác. Danh sách thị trường vẫn dùng chung.

Người dùng chốt ngày 2026-12-24:

- "1 máy 1 setting giọng chứ không dùng chung cấu hình".
- Tốc độ đọc, số ký tự/giây và câu cao trào cũng riêng từng máy.

Thay cho quyết định "giọng phải giống nhau giữa các máy" cùng ngày.

## Riêng và chung

| Riêng từng máy, theo mã thị trường | Dùng chung cả nhóm |
| --- | --- |
| Giọng nam, giọng nữ (OmniVoice và Gemini), câu mẫu | Mã, tên, ngôn ngữ, ghi chú dịch, bật/tắt |
| Tốc độ đọc | Bảng thuật ngữ, prompt dịch chung |
| Số ký tự/giây | Nhà cung cấp dịch và giọng, model, địa chỉ OmniVoice |
| Câu cao trào | Thư viện giọng trên git |

## Cách làm đã xét

| | A. File cài đặt của máy (chọn) | B. Bảng trên cloud theo từng máy |
| --- | --- | --- |
| Nơi lưu | `data/.nozvi_machine.json`, cùng chỗ với chế độ phần cứng | Bảng mới, khóa theo mã máy |
| Đổi database | Không | Cần migration trên Supabase dùng chung |
| Mất ổ đĩa | Phải chỉnh lại | Còn |

Chọn A: đúng nghĩa "riêng máy", không đụng dữ liệu thật.

## Thiết kế

### 1. Lưu và đọc

- Lưu theo **mã** thị trường (KR, PH...), không theo mã số nội bộ, nên bản trùng hay tạo lại thị trường không làm mất cài đặt. Đổi mã trên máy này thì cài đặt đi theo mã mới.
- Chỉ lưu mục đã chỉnh. Mục chưa chỉnh lấy giá trị trên cloud làm **giá trị ban đầu** (ví dụ KR 8 ký tự/giây), vì mỗi ngôn ngữ cần một con số khác nhau. Chưa có giọng thì dùng giọng khuyên dùng.
- Sửa các mục riêng chỉ ghi vào file của máy, không ghi lên cloud. Chỉ lúc tạo thị trường mới, số nhập vào mới được ghi lên cloud để làm giá trị ban đầu cho máy khác.
- Một hàm duy nhất ghép thị trường trên cloud với cài đặt của máy và trả về **bản sao**. Không sửa thẳng đối tượng của database, để tránh vô tình ghi lên cloud. Dịch, đối chiếu phụ đề, chuẩn bị lời đọc, tạo giọng và trang Thị trường đều dùng hàm này.
- Mọi tài khoản trên cùng một máy dùng chung cài đặt của máy.

### 2. Thiếu file giọng

- Đã chọn giọng mà máy thiếu file: dừng và báo "Máy này thiếu file giọng nam của thị trường KR. Hãy chọn lại giọng trong mục Thị trường." Không tự đổi giọng, không ghép câu mẫu của giọng này với giọng khác.
- Chưa chọn giọng: tự dùng giọng khuyên dùng như hiện nay.

### 3. Giao diện

- Giữ nguyên như hiện nay, **không ghi** mục nào chung, mục nào riêng (người dùng chốt 2026-12-24).
- Chọn giọng thư viện vẫn kèm đổi số ký tự/giây như hiện nay, vì số này giờ chỉ thuộc máy đó.

## Hệ quả cần biết

- Số ký tự/giây quyết định độ dài bản dịch: cùng một video, hai máy có thể ra bản dịch dài ngắn khác nhau, không chỉ khác giọng.
- Cài đặt không tự sang máy mới. File nằm trong `data/`, không lên git.
- Video đã xong giữ nguyên. Muốn dùng cài đặt mới phải dịch hoặc tạo giọng lại.

## Phạm vi

**Khoảng 17 file**, không có migration, không đổi API.

- Backend (8): `shared/machine_settings.py`, file mới `shared/market_machine_settings.py`, `markets/market_service.py`, `narration/narration.py`, `narration/narration_draft.py`, `narration/router.py`, `translation/srt_translator.py`, `translation/srt_compare.py`.
- Giao diện: không sửa file nào.
- Test (4): `markets`, `narration`, `translation`, `shared`.
- Tài liệu (5): CHANGELOG, PRD, STATUS, decisions, architecture.

**Ảnh hưởng:** trang Thị trường, dịch, tạo giọng. Render không đổi. **Rủi ro:** trung bình; nếu sót một nơi đọc thẳng từ cloud thì nơi đó dùng số chung, nên mỗi nơi đọc đều có test.

**Test sẽ chạy:** `backend/tests/modules/{markets,narration,translation}`, test của `shared`, `backend/tests/contracts`, `lint-imports`, build, `uiCopyGuardrail`.

Test mới:
- Hai máy (hai thư mục dữ liệu) chỉnh khác nhau, mỗi máy đọc đúng số của mình, bản ghi trên cloud không đổi.
- Mục chưa chỉnh lấy giá trị ban đầu trên cloud.
- Dịch, đối chiếu và tạo giọng dùng số của máy.
- Đã chọn giọng mà thiếu file thì báo lỗi; chưa chọn thì dùng giọng khuyên dùng.
- Lưu giọng không làm mất chế độ phần cứng trong cùng file.

## Ngoài phạm vi

- Chép cài đặt từ máy này sang máy khác.
- Nhà cung cấp giọng riêng từng máy.
- Thêm giọng nam tiếng Việt.
