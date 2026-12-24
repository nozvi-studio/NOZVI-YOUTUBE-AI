# Dùng chung thị trường, khóa API chỉ nằm trong `.env`

Ngày: 2026-12-24. Nhánh: `feat/shared-markets`. Trạng thái: **đã duyệt (2026-12-24)**.

## Mục đích

Nozvi dùng app nội bộ trên nhiều máy, mỗi người một tài khoản. Bản dịch và giọng đọc phải giống nhau dù ai làm, ở máy nào.

Người dùng đã chốt (2026-12-24):

- Thị trường và prompt dịch dùng chung cả nhóm. Bảng thuật ngữ đi theo thị trường.
- Thị trường trùng thì giữ bản sửa gần nhất.
- Khóa API chỉ lưu trong `.env`.
- Nhà cung cấp là một bản cho mọi máy, mọi thành viên được sửa.

## Hiện trạng

- 3 tài khoản, 7 thị trường: KR và PH mỗi loại 3 bản, VI 1 bản. Bảng thuật ngữ trống.
- Prompt, thứ tự nhà cung cấp dịch và nhà cung cấp giọng đã là một bản trên cloud. Không cần đổi.
- Khóa Claude chỉ đọc từ `.env`. Khóa OpenAI, Gemini và OmniVoice nhập được trong app và lưu trên cloud. Cloud đang có một khóa OmniVoice, chưa có khóa OpenAI và Gemini.

## Cách làm đã xét

| | A. Bỏ lọc theo tài khoản, tắt bản trùng (chọn) | B. Gộp và xóa bản trùng bằng migration |
| --- | --- | --- |
| Dữ liệu cloud | Không xóa, bật lại được | Xóa 4 thị trường |
| Video cũ | Vẫn tìm được thị trường cũ | Video trên máy khác trỏ tới bản đã xóa |
| Khóa chống trùng mã | Kiểm tra trong app | Ràng buộc trong DB |

Chọn A vì quay lui được. Đánh đổi: hai người tạo cùng một mã đúng cùng lúc thì có thể lọt bản trùng; chấp nhận được với nhóm nhỏ và sửa được bằng cách tắt một bản.

## Thiết kế

### 1. Thị trường dùng chung

- Mọi thành viên thấy, tạo và sửa mọi thị trường. `user_id` chỉ còn là người tạo.
- Mỗi mã chỉ có **một bản đang bật**. Tạo, đổi mã hoặc bật lại mà trùng với bản đang bật thì báo lỗi 409.
- Các ô chọn thị trường khi làm video đã chỉ lấy bản đang bật, nên không thấy bản trùng.
- Chỉ quản trị viên được **xóa** thị trường, vì xóa làm hỏng video trên mọi máy. Thành viên thì tắt.

### 2. Video cũ gắn với bản trùng

- Bộ quét `data/` ghép file với thị trường theo mã, và đã có sẵn bước bỏ mã thị trường lạ. Đổi nó sang dùng một bản chuẩn cho mỗi mã (bản đang bật, nếu không có thì bản sửa gần nhất): quét lại thì video cũ chuyển sang bản được giữ, kể cả video chưa dịch.
- File kết quả đặt tên theo mã (`<video>.KR.srt`) nên không phải đổi tên hay chạy lại.
- Màn hình đối chiếu phụ đề ưu tiên bản đang bật khi hai bản cùng mã.
- Bản duyệt lời đọc đang sửa dở gắn với thị trường cũ sẽ không tự chuyển. Nên tạo giọng xong các video dở trước khi tắt bản trùng.

### 3. Bảng thuật ngữ dùng chung

- Mọi thành viên thấy và sửa mọi thuật ngữ. Khi dịch, dùng thuật ngữ chung và thuật ngữ của thị trường, không xét người tạo.
- Không cho trùng từ gốc trong cùng phạm vi, tính trên cả nhóm.

### 4. Khóa API chỉ trong `.env`

- Bỏ ô nhập và nút xóa khóa OpenAI, Gemini, OmniVoice. Giữ trạng thái "Đã cấu hình" hoặc "Chưa có khóa" của máy đang dùng.
- API bỏ các trường nhận khóa, gồm hai API kiểm tra kết nối. Backend chỉ đọc `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OMNIVOICE_API_KEY` từ `.env`, bỏ qua giá trị trên cloud.
- Địa chỉ OmniVoice không phải khóa nên giữ như cũ.
- Cột khóa trên cloud để nguyên trong nhánh này.

## Triển khai

1. Trước khi cập nhật: máy nào dùng máy chủ OmniVoice có đặt khóa thì `.env` của máy đó phải có `OMNIVOICE_API_KEY` giống máy chủ. Máy chủ không đặt khóa thì không cần. Thiếu khóa thì tạo giọng báo lỗi.
2. Mọi máy pull code và khởi động lại.
3. Quản trị viên vào Thị trường, tắt 4 bản KR và PH cũ, giữ bản sửa ngày 2026-12-21. Người dùng tự bấm, hoặc đồng ý để AI làm.
4. Từng máy quét lại thư mục dữ liệu.
5. Khi mọi máy chạy ổn: xóa khóa OmniVoice đang lưu trên cloud. Đây là lệnh ghi lên dữ liệu thật, phải hỏi riêng.

Giữa bước 2 và 3, mọi người tạm thấy các bản trùng. Quay lui: bật lại bản đã tắt và dùng code cũ.

## Phạm vi

**33 file** (chi tiết trong plan), không có migration.

12 backend, 10 giao diện, 5 test, 6 tài liệu.

**Ảnh hưởng:** Thị trường, dịch, tạo giọng, render, quét dữ liệu. GitNexus xếp `_find_market` mức CRITICAL vì 6 API thị trường đi qua hàm này; `resolve_openai_api_key` và `build_glossary_prompt_block` mức LOW.

**Rủi ro:** trung bình.

**Test sẽ chạy:** `backend/tests/modules/{markets,narration,render,translation,pipeline}`, `backend/tests/contracts`, `test_translation_chain_glossary_and_disk_cleaner.py`, `lint-imports`, test frontend liên quan, kiểm tra kiểu và build.

Test mới:
- Thành viên B thấy và sửa được thị trường, thuật ngữ do A tạo; không xóa được thị trường.
- Tạo hoặc bật bản thứ hai cùng mã thì bị từ chối.
- Quét dữ liệu chuyển video từ bản đã tắt sang bản đang bật.
- Khóa trên cloud bị bỏ qua, chỉ dùng khóa trong `.env`.

## Ngoài phạm vi

- Thêm giọng nam tiếng Việt, báo lỗi khi máy thiếu file giọng.
- Tự đồng bộ giọng tải lên trong app. Giọng dùng chung vẫn thêm qua `voices/` trên git.
- Xóa cột khóa trên cloud.
