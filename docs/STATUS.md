# Tình trạng dự án

Cập nhật: **2026-12-21**, nhánh `fix/sep3-long-video` (đã gộp `dev` sau `fix/setup-model-download`).
File này chỉ ghi hiện tại. Lịch sử nằm ở [CHANGELOG.md](../CHANGELOG.md).

## Tóm tắt

Pipeline 4 bước đã có đủ code, và theo `nozvi-pipeline.md` đã render ra video thật trên máy local (chưa chạy lại trong lần cập nhật này). Code vừa được chia lại theo module và chuyển sang repo này từ `NOZVI-AI-01` (nhánh `refactor/modular`).
Tạm xem là công cụ chưa thương mại (quyết định ngày 2026-12-17), phần giấy phép sẽ bàn sau.

## Kết quả kiểm tra (2026-12-17, máy Windows local)

| Kiểm tra | Kết quả |
| --- | --- |
| Test backend | 378 đạt, 0 lỗi (khoảng 45 giây) |
| Test frontend | 56 đạt, 0 lỗi |
| TypeScript và Vite build | Đạt, cảnh báo một chunk trên 500 kB |
| `lint-imports` | Đạt, 2 ngoại lệ đã biết |
| E2E Playwright | 9 đạt, 0 lỗi |
| CI | Chưa có |

Con số này là mốc so sánh: thay đổi mới không được làm giảm.

## Tính năng

| Phần | Đường dẫn | Tình trạng |
| --- | --- | --- |
| Nghiên cứu kênh YouTube | `/research` | Có |
| Nhập video: Drive, tải từ máy, quét `data/` | `/srt` | Có |
| Bước 1, tạo SRT: OCR (mặc định), Faster-Whisper, Groq, kết hợp | `/srt` | Có |
| Bước 2, dịch: Claude, dự phòng OpenAI và Gemini, có glossary | `/translate` | Có |
| Bước 3, giọng đọc: OmniVoice (mặc định), Gemini TTS | `/tts` | Có |
| Bước 4, render: tách nhạc nền, che chữ gốc, ghi phụ đề | `/render` | Có |
| Thị trường, nhật ký, cài đặt, dọn ổ đĩa | `/markets`, `/logs`, `/settings` | Có |
| Tách âm 3 lớp (thoại, nhạc, tiếng động) | Sidecar GPU `.venv-gpu-audio`, cài bằng `setup\install.ps1 -Sep3` | Có. Chạy thật 2026-12-18: video 88 phút xong trong 61 phút, RAM 4,6 GB, VRAM 4,7 GB. Chưa nghe duyệt chỗ ghép |
| Xóa chữ bằng AI | Sidecar GPU riêng | Có code, **chưa chạy thử với model thật** (ProPainter, STTN) |

Edge TTS và bước AI soát lỗi SRT đã bị gỡ bỏ.

## Việc cần chú ý

**Trước khi triển khai**
- Môi trường Postgres khác phải chạy migration tới `0028_remove_edge_tts_default`. Theo ghi chú ngày 2026-12-16, Supabase dùng chung đã ở bản này (chưa kiểm tra lại).
- Model và đơn giá OpenAI, Gemini trong cấu hình là giá trị mặc định, cần đối chiếu bảng giá thật.
- GitNexus dùng giấy phép PolyForm Noncommercial. **Xem lại trước khi thương mại hóa.** Đây chỉ là công cụ dev, không nằm trong sản phẩm.

**Nợ kỹ thuật**
- Nhiều tiến trình worker (`WORKER_PROCESSES` > 1): mỗi tiến trình tự đếm CPU/GPU, chưa có bộ điều phối chung. Tách nhạc nền sớm bị tắt ở chế độ này.
- 2 ngoại lệ về tầng trong `.importlinter`: `core.security` dùng `models.profile`, `schemas.market` dùng `speakers.climax_voice`.
- `pyflakes` báo vài import và biến thừa. Cảnh báo `pause_err`, `err` trong `srt_translator.py` là báo nhầm.
- Còn vài docstring nhắc Edge TTS (`tts_engines.py`, `markets/router.py`).
- `pip check` báo thiếu `onnxruntime` vì máy dùng `onnxruntime-gpu`. Không cài thêm, hai gói ghi đè lên nhau.

**File lớn (trên 900 dòng)**, nên tách khi có dịp sửa:
`SrtCompareModal.tsx` 1183, `transvoice_service.py` 975, `transVoiceApi.ts` 956, `SystemLogsWorkspace.tsx` 949, `BatchQueueTable.tsx` 928, `market_service.py` 915, `config.py` 906.

**Giới hạn đã biết**
- Tách 3 lớp: AI chỉ gỡ lời thoại. Tách nhạc với tiếng động vẫn là bộ lọc, vì chưa có model nào làm việc này. Không có DeepFilterNet trên Windows (cần Rust). Cổng tiếng nói PANNs chạy trên video 88 phút nhưng không giảm âm đoạn nào, chưa kiểm chứng là nó bắt được tiếng nói lọt vào nhạc.
- Tách 3 lớp giữ lượt GPU suốt quá trình (khoảng 40 giây cho mỗi phút video), giọng đọc phải chờ. Sidecar ở máy khác vẫn dùng đường tải lên cũ, chưa chia đoạn phía backend.
- Lần đầu chạy, sidecar tải model RoFormer (610 MB) và, nếu bật làm sạch sâu, PANNs (320 MB). Mỗi giai đoạn được tính riêng, nhưng một lần tải lâu hơn `AUDIO_SEP3_TIMEOUT_SECONDS` (mặc định 900 giây) vẫn bị hủy và render dùng 2 lớp.
- Hủy render thì việc tách 3 lớp dừng ở lần hỏi tiến độ kế tiếp, sidecar dừng trước đoạn kế tiếp (tối đa khoảng 3 phút).
- Setup chỉ tải sẵn model OmniVoice. Faster-Whisper, phân biệt người nói và model tách 3 lớp vẫn tải khi dùng lần đầu.
- Máy mới (2026-12-21) từng báo "Không nhận được âm thanh cho câu đã chọn" khi tạo giọng. Nguyên nhân tìm được là server OmniVoice dừng vì thiếu model, nhưng lỗi đó lẽ ra phải báo "Không thể kết nối máy chủ OmniVoice". Chưa tái hiện được đúng thông báo trên. Cần xem `logs\worker.log` của máy đó.
- Kiểm tra ngôn ngữ bản dịch chỉ dựa vào chữ viết. Với ngôn ngữ chữ Latin (Anh, Tây Ban Nha, Indonesia...), nó bắt được lô bị dịch sang tiếng Việt nhưng không phân biệt được hai ngôn ngữ Latin với nhau. Tiếng Nhật cần chữ kana, câu chỉ có chữ Hán được tính là sai.
- Video đã dịch trước 2026-12-17 có thể lẫn lô sai ngôn ngữ. TT122421 (KR) có 8 lô tiếng Việt và 1 lô còn nguyên tiếng Trung (câu 3351-3400), cần dịch lại, lồng tiếng và render lại.
- Khung che chữ gốc lấy theo vùng phụ đề của từng video. "Cách đáy" và "Cao vùng che" trong Cài đặt chỉ áp dụng cho video không có vùng (chạy ASR, video dưới 60 giây, hoặc không tự dò được). Vùng có cạnh dưới cao hơn 40% tính từ đáy thì không dùng được, render quay về Cài đặt.
- Video không có phụ đề gốc vẫn bị che theo Cài đặt. Chọn "Không che" ở ô chọn cách che của video đó ở bước 4.
- Model nhận giới tính học từ giọng phỏng vấn, phim có nhạc nền có thể kém chính xác. Vẫn chỉnh tay được.
- Máy mới thiếu font sẽ lỗi 2 test. Chạy `scripts/fetch_fonts.py`.
- Hai tài liệu hợp đồng API cũ (`docs/api/phase2...`, `phase3...`) không có trong repo. Dùng `backend/tests/contracts/snapshots/openapi.json`.
