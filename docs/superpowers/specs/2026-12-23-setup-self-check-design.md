# Setup tự kiểm tra và tải sẵn model

Ngày: 2026-12-23. Nhánh: `feat/setup-self-check`.

## Mục đích

Chạy `setup-nozvi.bat` một lần là máy xử lý được ngay video đầu tiên:
- không thiếu thư viện mà không ai biết (máy dev thiếu `jieba` vì cài tay, setup không phát hiện do chỉ so dấu vân tay file cấu hình);
- không phải chờ tải model ở video đầu tiên;
- cài `-Sep3` xong thì tách 3 lớp bật luôn, giao diện không báo "chưa cài".

## Mục tiêu

1. Mỗi lần chạy setup, so thư viện đã cài trong `.venv` (và `.venv-gpu-audio` nếu có) với các file requirements tương ứng. Thiếu hoặc sai phiên bản thì chạy lại bước cài Python của môi trường đó. Đủ thì bỏ qua (khoảng 1 giây, không cần mạng).
2. Tải sẵn model Whisper theo đúng tên model và thư mục mà backend sẽ dùng (đọc từ cấu hình backend, tức là theo `.env`).
3. Có `-Sep3`: tải sẵn model tách giọng BS-RoFormer vào `models/audio-sep3` (hoặc `AUDIO_SEP3_MODEL_DIR`) và model nhận diện tiếng nói PANNs vào `~/panns_data`.
4. Có `-Sep3` và tách 3 lớp đã cài: nếu `.env` chưa có dòng `AUDIO_SEP3_API_URL=` thì nối thêm `AUDIO_SEP3_API_URL=http://127.0.0.1:8882` vào cuối file. Không sửa dòng nào khác.
5. Các thư mục model được tạo rõ ràng trước khi tải.

## Không làm

- Không tải sẵn model tách 2 lớp, phân biệt người nói, nhận giới tính (nhỏ, vẫn tải khi dùng lần đầu).
- Không cài xóa chữ bằng AI hay pyannote.
- Không ghi đè hay sắp xếp lại `.env`; không thêm dòng nếu đã có (kể cả khi giá trị khác).

## Ràng buộc

- Bước tải model chạy **sau** khi xác nhận có `.env`, vì thư mục và tên model Whisper phụ thuộc `.env`.
- Tương thích Windows PowerShell 5.1 và PowerShell 7.
- Script kiểm tra không cần mạng và không import thư viện nặng.
- Lỗi tải model là lỗi setup (exit 1) với thông báo tiếng Việt không dấu như các bước khác.
- `onnxruntime-gpu` cung cấp module `onnxruntime`: bộ kiểm tra không được báo thiếu `onnxruntime` khi đã có `onnxruntime-gpu`.

## Các hướng đã cân nhắc

- **A. Kiểm tra rồi tự bổ sung (đã chọn):** nhanh khi máy đã đủ, tự sửa khi thiếu.
- B. Luôn chạy `pip install` mỗi lần: đơn giản nhưng 1-2 phút và cần mạng mỗi lần.
- Chạy thử một video mẫu để làm nóng model: nặng, phụ thuộc dịch vụ đang chạy. Loại.

## Quyết định của người dùng

- Chọn hướng A.
- Setup tự thêm dòng `AUDIO_SEP3_API_URL` vào `.env` khi chạy `-Sep3`.
- Setup tự tạo thư mục `models/`.

## Để người làm tự quyết

- Tên và vị trí script kiểm tra (đề xuất `scripts/check_requirements.py`).
- Cách tải Whisper: dùng `faster_whisper.utils.download_model` để chung bộ nhớ đệm với lúc chạy thật.
- Cách tải model tách 3 lớp: thêm lệnh tải sẵn vào `scripts/audio_sep3_server.py`, chạy bằng `.venv-gpu-audio`.
- Dấu vân tay cho bước tải model mới (để lần sau bỏ qua nhanh).
