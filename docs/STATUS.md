# Tình trạng dự án

Cập nhật: **2026-12-17**, nhánh `chore/ai-workspace-setup` (tách từ `dev` tại `4858ee3`).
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
| E2E Playwright | **5 đạt, 4 lỗi** (xem Nợ kỹ thuật) |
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
| Tách âm 3 lớp, xóa chữ bằng AI | Sidecar GPU riêng | Có code, **chưa chạy thử với model thật** (ProPainter, STTN, DeepFilterNet, PANNs) |

Edge TTS và bước AI soát lỗi SRT đã bị gỡ bỏ.

## Việc cần chú ý

**Trước khi triển khai**
- Môi trường Postgres khác phải chạy migration tới `0028_remove_edge_tts_default`. Theo ghi chú ngày 2026-12-16, Supabase dùng chung đã ở bản này (chưa kiểm tra lại).
- Model và đơn giá OpenAI, Gemini trong cấu hình là giá trị mặc định, cần đối chiếu bảng giá thật.
- GitNexus dùng giấy phép PolyForm Noncommercial. **Xem lại trước khi thương mại hóa.** Đây chỉ là công cụ dev, không nằm trong sản phẩm.

**Nợ kỹ thuật**
- Nhiều tiến trình worker (`WORKER_PROCESSES` > 1): mỗi tiến trình tự đếm CPU/GPU, chưa có bộ điều phối chung. Tách nhạc nền sớm bị tắt ở chế độ này.
- 2 ngoại lệ về tầng trong `.importlinter`: `core.security` dùng `models.profile`, `schemas.market` dùng `speakers.climax_voice`.
- 4 test E2E đang lỗi, code ứng dụng giống hệt `dev` tại `4858ee3`:
  - `phase2MockBoundary.spec.ts` (2 test): `GlobalMonitoringBar` gọi `/transvoice/monitoring` trước khi hồ sơ người dùng được xác minh. Backend vẫn kiểm tra quyền ở API này. Nên sửa ở frontend.
  - `phase3MockBoundary.spec.ts`: test chờ về `/` sau khi nối Drive, còn `router.ts` nay đưa về `/srt`. Có thể còn bước lỗi phía sau.
  - `speakerNarration.spec.ts`: test tìm ô chọn "Video", còn giao diện nay là danh sách video.
- `pyflakes` báo vài import và biến thừa. Cảnh báo `pause_err`, `err` trong `srt_translator.py` là báo nhầm.
- Còn vài docstring nhắc Edge TTS (`tts_engines.py`, `markets/router.py`).
- `pip check` báo thiếu `onnxruntime` vì máy dùng `onnxruntime-gpu`. Không cài thêm, hai gói ghi đè lên nhau.

**File lớn (trên 900 dòng)**, nên tách khi có dịp sửa:
`SrtCompareModal.tsx` 1183, `transvoice_service.py` 975, `transVoiceApi.ts` 956, `SystemLogsWorkspace.tsx` 949, `BatchQueueTable.tsx` 928, `market_service.py` 915, `config.py` 906.

**Giới hạn đã biết**
- Model nhận giới tính học từ giọng phỏng vấn, phim có nhạc nền có thể kém chính xác. Vẫn chỉnh tay được.
- Máy mới thiếu font sẽ lỗi 2 test. Chạy `scripts/fetch_fonts.py`.
- Hai tài liệu hợp đồng API cũ (`docs/api/phase2...`, `phase3...`) không có trong repo. Dùng `backend/tests/contracts/snapshots/openapi.json`.
