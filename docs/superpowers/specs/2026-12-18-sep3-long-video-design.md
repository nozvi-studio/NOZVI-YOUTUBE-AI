# Tách âm 3 lớp chạy được với video dài

Ngày: 2026-12-18. Nhánh: `fix/sep3-long-video`. Hướng đã chọn: làm chính quy.

## Vì sao

Chạy thử ngày 2026-12-18 (RTX 5060 Ti 16 GB, RAM 31 GB, video TT142422 dài 88 phút):

- Đoạn 60 giây: AI (BS-RoFormer) mất 41 giây, GPU 100%, 4,4 GB VRAM.
- Bước tách nhạc với tiếng động giữ cả bài trong RAM, khoảng 0,56 GB mỗi phút. Video 88 phút cần khoảng 50 GB.
- AI cần khoảng 60 phút cho video 88 phút. Backend chỉ chờ 15 phút rồi bỏ, sidecar vẫn chiếm GPU.
- Cài theo mặc định không có AI. Cài thêm thì pip thay PyTorch GPU bằng bản CPU, thiếu `audioread`, PANNs dùng `wget` nên không tải được model trên Windows. Mọi lỗi đều bị bỏ qua, app vẫn báo "Sẵn sàng".

## Mục tiêu

1. Video dài 2 giờ chạy xong, RAM của sidecar không tăng theo độ dài video.
2. Không có giới hạn tổng thời gian. Chỉ dừng khi sidecar không báo tiến độ trong một khoảng thời gian.
3. Không lặng lẽ giảm chất lượng. Thiếu AI thì giao diện ghi rõ, và render dùng cách 2 lớp, vì cách 2 lớp vẫn gỡ được lời thoại gốc, còn bộ lọc thì không.
4. Cài đặt bằng một lệnh, ra đúng bộ gói đã thử.

## Không làm

- Không thêm model tách tiếng động. Danh mục `audio-separator` không có model thoại, nhạc, tiếng động. Demucs chỉ tách trống, bass, giọng, phần còn lại.
- Không hỗ trợ DeepFilterNet trên Windows. Gói này không có bản dựng sẵn, phải có Rust.
- Không đổi cách trộn âm ở bước render.

## Cách làm

**Sidecar (`scripts/audio_sep3_server.py`)**
- Chia âm thanh thành đoạn 10 phút, chồng nhau 2 giây. Mỗi đoạn chạy AI gỡ lời thoại, tách nhạc với tiếng động, làm sạch (nếu bật). Ghép lại bằng crossfade ở phần chồng nhau. RAM và file tạm chỉ cỡ 1 đoạn.
- Việc tách chạy nền: `POST /jobs` trả mã việc, `GET /jobs/{id}` trả tiến độ theo số đoạn đã xong và kết quả. Mỗi lần chỉ chạy một việc vì GPU dùng chung. Giữ các endpoint cũ để tương thích.
- Chế độ nghiêm: không nạp được AI gỡ lời thoại thì trả lỗi `ai_unavailable`, không tự chuyển sang bộ lọc.
- `/health` thêm `aiReady` (nạp được `audio_separator` và có CUDA) và lý do nếu chưa sẵn sàng.
- PANNs: tải file nhãn và model bằng Python (`urllib`), không dùng `wget`. Thư mục cố định `~/panns_data` vì gói đọc cứng đường dẫn này khi import.
- Bỏ biến `AUDIO_SEP3_STEM_MODEL` không dùng tới.

**Backend (`modules/render/audio_separator_3stem.py`)**
- Gọi `POST /jobs` rồi hỏi tiến độ vài giây một lần, chuyển tiến độ lên thanh tiến độ render.
- `AUDIO_SEP3_TIMEOUT_SECONDS` đổi nghĩa thành "dừng nếu không có tiến độ trong N giây" (mặc định 900). Khi dừng thì gọi hủy việc trên sidecar để trả GPU.
- Lỗi `ai_unavailable` hoặc mất kết nối thì dùng cách 2 lớp như hiện nay, ghi rõ lý do vào log.
- `/render/capabilities` thêm `sep3AiReady` (đổi API, cập nhật snapshot OpenAPI).

**Giao diện**
- Huy hiệu 3 lớp: sidecar chạy nhưng thiếu AI thì hiện "Thiếu AI", cảnh báo "Video sẽ được xử lý bằng chế độ 2 lớp".

**Cài đặt**
- `requirements-sep3.txt` ghim đúng bộ đã chạy: `audio-separator[gpu]`, `audioread`, `panns-inference`, `onnxruntime-gpu==1.26.0` (CUDA 12, giống môi trường chính). PyTorch, torchvision, torchaudio cài trước từ kho cu128, ghim 2.11.0 và 0.26.0.
- `setup/install.ps1` thêm tùy chọn `-Sep3` để tạo `.venv-gpu-audio`, có kiểm tra cuối: `torch.cuda.is_available()` và import được `audio_separator`.
- `.gitignore` thêm `.venv-gpu-audio/`, `.venv-gpu-inpaint/`.

## Phạm vi

| | File |
| --- | --- |
| Code | `scripts/audio_sep3_server.py`, `scripts/sep3_chunking.py` (mới), `src/client/utils/sep3Status.ts` (mới), `backend/app/modules/render/audio_separator_3stem.py`, `backend/app/modules/render/router.py`, `src/client/types/render.ts`, `src/client/features/settings/components/SettingsWorkspace.tsx`, `src/client/features/transvoice/hooks/useRenderQueueOverrides.ts` |
| Cài đặt | `requirements-sep3.txt`, `setup/install.ps1`, `.gitignore`, `.env.example` |
| Test | `backend/tests/modules/render/test_render_quality.py` (sidecar), test mới cho ghép đoạn và hỏi tiến độ, snapshot OpenAPI |
| Tài liệu | `docs/STATUS.md`, `docs/decisions.md`, `CHANGELOG.md`, `SETUP.md` |

Khoảng 8 file code (2 file mới), 4 file cài đặt, 2-3 file test, 4 tài liệu. Không đụng DB, không có migration.
Ảnh hưởng: chỉ khi chọn chế độ 3 lớp ở bước 4. Chế độ 2 lớp mặc định không đổi.
Rủi ro: trung bình. Chỗ ghép đoạn có thể nghe thấy nếu crossfade sai, phải nghe thử.

## Kiểm tra

- Test: `backend/tests/modules/render`, `backend/tests/contracts`, test frontend liên quan đến huy hiệu.
- Chạy thật trên TT142422 (88 phút) qua sidecar mới: đo thời gian, RAM cao nhất (phải dưới 8 GB), nghe chỗ ghép đoạn.
- Cài lại `.venv-gpu-audio` từ đầu bằng `install.ps1 -Sep3`, kiểm tra `/health` báo `aiReady: true`.

## Để người làm tự quyết

Độ dài đoạn và phần chồng (10 phút, 2 giây) có thể chỉnh sau khi đo. Chu kỳ hỏi tiến độ.
