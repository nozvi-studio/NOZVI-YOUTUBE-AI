# Tình trạng dự án

Cập nhật: **2026-12-22**, nhánh `dev` (vừa merge `feat/per-video-separation`; migration `0029` chưa chạy trên Supabase).
File này chỉ ghi hiện tại. Lịch sử nằm ở [CHANGELOG.md](../CHANGELOG.md).

## Tóm tắt

Pipeline 4 bước đã có đủ code, và theo `nozvi-pipeline.md` đã render ra video thật trên máy local (chưa chạy lại trong lần cập nhật này). Code vừa được chia lại theo module và chuyển sang repo này từ `NOZVI-AI-01` (nhánh `refactor/modular`).
Công cụ nội bộ, chạy trên nhiều máy (chốt ngày 2026-12-24), phần giấy phép sẽ bàn sau. Mục tiêu và user story: [PRD.md](PRD.md).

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
| Giao diện tối (mặc định) và sáng, chọn trong Cài đặt > Tùy chọn vận hành, lưu theo máy | `src/client/utils/theme.ts` | Có. Mở `/` vào thẳng bước 1 TransVoice |
| Tách âm 3 lớp (thoại, nhạc, tiếng động) | Sidecar GPU `.venv-gpu-audio`, cài bằng `setup\install.ps1 -Sep3` | Có. Chạy thật 2026-12-18: video 88 phút xong trong 61 phút, RAM 4,6 GB, VRAM 4,7 GB. Chưa nghe duyệt chỗ ghép. Chọn 2 hay 3 lớp riêng cho từng video ở bước 4. |
| Xóa chữ bằng AI | Sidecar GPU riêng | Có code, **chưa chạy thử với model thật** (ProPainter, STTN) |

Edge TTS và bước AI soát lỗi SRT đã bị gỡ bỏ.

## Việc cần chú ý

**Trước khi triển khai**
- Supabase dùng chung đang ở `0028_remove_edge_tts_default`. Migration `0029_drop_dead_tables` xóa dữ liệu: chỉ chạy sau khi mọi máy đã cập nhật code và đã sao lưu (xem mục `feat/supabase-drop-dead-tables` trong CHANGELOG).
- Model và đơn giá OpenAI, Gemini trong cấu hình là giá trị mặc định, cần đối chiếu bảng giá thật.
- GitNexus dùng giấy phép PolyForm Noncommercial. **Xem lại trước khi thương mại hóa.** Đây chỉ là công cụ dev, không nằm trong sản phẩm.

**Nợ kỹ thuật**
- Supabase còn 5 bảng xử lý cũ (`dub_batches`, `dub_tasks`, `dub_task_chunks`, `narrations`, `render_jobs`) và code của chế độ `LOCAL_STATE_MODE=postgres`, không ai bật. Dọn ở bước 2 (nhánh riêng).
- Nhiều tiến trình worker (`WORKER_PROCESSES` > 1): mỗi tiến trình tự đếm CPU/GPU, chưa có bộ điều phối chung. Tách nhạc nền sớm bị tắt ở chế độ này.
- 2 ngoại lệ về tầng trong `.importlinter`: `core.security` dùng `models.profile`, `schemas.market` dùng `speakers.climax_voice`.
- `pyflakes` báo vài import và biến thừa. Cảnh báo `pause_err`, `err` trong `srt_translator.py` là báo nhầm.
- Còn vài docstring nhắc Edge TTS (`tts_engines.py`, `markets/router.py`).
- `pip check` báo thiếu `onnxruntime` vì máy dùng `onnxruntime-gpu`. Không cài thêm, hai gói ghi đè lên nhau.

**File lớn (trên 900 dòng)**, nên tách khi có dịp sửa:
`SrtCompareModal.tsx` 1183, `transvoice_service.py` 975, `transVoiceApi.ts` 956, `SystemLogsWorkspace.tsx` 949, `BatchQueueTable.tsx` 928, `market_service.py` 915, `config.py` 906.

**Giới hạn đã biết**
- Form thị trường gửi lại mọi mục khi bấm Lưu, kể cả mục không sửa. Trang mở từ lâu có thể ghi đè ghi chú dịch của người khác, hoặc trả tốc độ của máy về số cũ. Chọn giọng thư viện rồi bấm Lưu cũng trả số ký tự/giây về số cũ.
- File giọng bị xóa sau khi video đã vào hàng đợi thì bước tạo giọng chưa dừng, câu đọc ra giọng ngẫu nhiên.
- Nhiều máy: giọng, tốc độ đọc, số ký tự/giây và câu cao trào lưu ở `data/.nozvi_machine.json` theo mã thị trường, không tự sang máy khác. Cùng một video, hai máy có thể ra giọng và độ dài bản dịch khác nhau. Mất thư mục `data/` thì phải chỉnh lại. Đã chọn giọng mà máy thiếu file thì tạo giọng dừng và báo lỗi. Riêng giọng mẫu cao trào thiếu file thì vẫn dùng giọng thường mà không báo.
- Nhiều máy: `worker_machines` khóa theo `user_id`, nên mỗi tài khoản chỉ ghép một máy. Chưa sửa.
- Thị trường trùng mã: 7 bản trên cloud cho 3 mã (KR 3, PH 3, VI 1, đọc ngày 2026-12-24). Video tự theo bản đang bật, nếu có nhiều bản đang bật thì theo bản sửa gần nhất. **Chờ người dùng:** tắt 4 bản KR, PH cũ ngay sau khi cập nhật, mở app trên từng máy để video tự chuyển, chưa xóa bản cũ trước lúc đó. Nếu hai bản cùng mã đều có lời đọc sửa tay thì app dùng bản của thị trường đang dùng, bản kia vẫn nằm trong SQLite nhưng không hiện.
- **Chờ người dùng:** xóa khóa OmniVoice cũ còn nằm trong `market_global_config` trên cloud. App không đọc khóa này nữa.
- Câu báo thiếu khóa ở `tts/tts_gemini.py` còn bảo nhập khóa trong mục Thị trường. `token_crypto.encrypt_secret` và `decrypt_secret` không còn nơi dùng trong app. Chưa sửa.
- Nghiên cứu kênh: backend chỉ trả 10 video có view/giờ cao nhất (`max_videos=10` trong `research/router.py`), trong khi giao diện cho chọn Top 20 và 50. Xếp theo tổng view, tương tác hoặc mới nhất cũng chỉ sắp trong 10 video này. Chưa sửa.
- Tách 3 lớp: AI chỉ gỡ lời thoại. Tách nhạc với tiếng động vẫn là bộ lọc, vì chưa có model nào làm việc này. Không có DeepFilterNet trên Windows (cần Rust). Cổng tiếng nói PANNs chạy trên video 88 phút nhưng không giảm âm đoạn nào, chưa kiểm chứng là nó bắt được tiếng nói lọt vào nhạc.
- Tách 3 lớp giữ lượt GPU suốt quá trình (khoảng 40 giây cho mỗi phút video), giọng đọc phải chờ. Sidecar ở máy khác vẫn dùng đường tải lên cũ, chưa chia đoạn phía backend.
- Lần đầu chạy, sidecar tải model RoFormer (610 MB) và, nếu bật làm sạch sâu, PANNs (320 MB). Mỗi giai đoạn được tính riêng, nhưng một lần tải lâu hơn `AUDIO_SEP3_TIMEOUT_SECONDS` (mặc định 900 giây) vẫn bị hủy và render dùng 2 lớp.
- Hủy render thì việc tách 3 lớp dừng ở lần hỏi tiến độ kế tiếp, sidecar dừng trước đoạn kế tiếp (tối đa khoảng 3 phút).
- Setup tải sẵn model OmniVoice, Faster-Whisper (sau khi có `.env`) và, khi chạy `-Sep3`, model tách 3 lớp (RoFormer, PANNs). Phân biệt người nói, nhận giới tính và tách 2 lớp vẫn tải khi dùng lần đầu. Mỗi lần chạy, setup so thư viện Python đã cài với các file requirements và tự cài bổ sung nếu thiếu. Chạy `-Sep3` thì setup tự thêm dòng `AUDIO_SEP3_API_URL` vào `.env` nếu chưa có.
- Dòng phụ đề chỉ là chú thích (`(Cười)`, `[Nhạc]`, `ー`) không được đọc. Lời bài hát giữa hai dấu `♪` vẫn được đọc, chỉ bỏ ký hiệu nốt nhạc.
- Giọng đọc trong video render trước 2026-12-21 bị rè do file giọng nén MP3 32 kbps. Nay nén 128 kbps. Video cũ phải tạo giọng lại rồi render lại, vì bộ nhớ đệm từng câu đã xóa sau khi tạo giọng xong.
- Nhạc nền tách 2 lớp trước 2026-12-24 có tiếng rè nhẹ do model, và hụt tiếng ngắn ở vài chỗ nối; cuối câu đọc có tiếng tách. Đã sửa cho lần tách và tạo giọng mới. App không tự tách lại video cũ: phải xóa file `<tên video>.instrumental.m4a` trong thư mục video, tạo giọng lại, rồi render lại.
- OmniVoice đọc các dòng liền nhau của cùng nhân vật và cùng giọng (cách nhau tối đa 0,6 giây, cả câu tối đa 8 giây) như một câu. Trên TT142422 (KR), dòng cần đọc nhanh hơn 1,5 lần giảm từ 13% xuống 5,4%. Sửa một dòng thì tạo giọng lại cả câu gộp. Gemini TTS vẫn đọc từng dòng.
- Tốc độ đọc của thị trường (KR 1.15, PH 1.1, VI 1.15 trên cloud) làm mọi câu đọc nhanh hơn, kể cả câu vừa khung; người dùng tự đặt về 1.0. Câu vẫn quá dài bị kéo nén, có chỗ tới 2 lần.
- Chế độ phần cứng (Tối đa / Cân bằng / Nhẹ) lưu trên từng máy và giới hạn cả card đồ họa: card nghỉ 0 / 20 / 50% thời gian, cỡ lô tạo giọng theo `OMNIVOICE_BATCH_SIZE` (Nhẹ tối đa 6). Máy chưa chọn dùng Cân bằng, kể cả máy trước đây đã chọn chế độ khác trên cloud. Whisper, tách âm 3 lớp và xóa chữ trên hình chỉ nghỉ ở cuối mỗi lượt (tối đa 30 giây), nên card nghỉ ít hơn con số hiển thị trong các bước này.
- Câu mà OmniVoice không trả âm thanh sau khi thử lại sẽ để im lặng và hiện cảnh báo "empty" ở màn hình duyệt, không dừng cả video.
- Tạo giọng bằng giọng mẫu: nếu không nạp được giọng mẫu lên máy chủ OmniVoice thì dừng và báo lỗi, không đọc bằng giọng khác. Máy chủ đang khởi động thì chờ tối đa 180 giây.
- Giọng mẫu tự tải lên mà không có lời thoại thì OmniVoice cần model Whisper để tự chép lời. Server chạy chế độ không mạng nên không tải được. Nay việc tạo giọng dừng với lỗi rõ thay vì đọc bằng giọng khác, nhưng gốc lỗi chưa sửa: cần nhập lời thoại cho giọng mẫu.
- Kiểm tra ngôn ngữ bản dịch chỉ dựa vào chữ viết. Với ngôn ngữ chữ Latin (Anh, Tây Ban Nha, Indonesia...), nó bắt được lô bị dịch sang tiếng Việt nhưng không phân biệt được hai ngôn ngữ Latin với nhau. Tiếng Nhật cần chữ kana, câu chỉ có chữ Hán được tính là sai.
- Video đã dịch trước 2026-12-17 có thể lẫn lô sai ngôn ngữ. TT122421 (KR) có 8 lô tiếng Việt và 1 lô còn nguyên tiếng Trung (câu 3351-3400), cần dịch lại, lồng tiếng và render lại.
- Khung che chữ gốc lấy theo vùng phụ đề của từng video. "Cách đáy" và "Cao vùng che" trong Cài đặt chỉ áp dụng cho video không có vùng (chạy ASR, video dưới 60 giây, hoặc không tự dò được). Vùng có cạnh dưới cao hơn 40% tính từ đáy thì không dùng được, render quay về Cài đặt.
- Video không có phụ đề gốc vẫn bị che theo Cài đặt. Chọn "Không che" ở ô chọn cách che của video đó ở bước 4.
- Model nhận giới tính học từ giọng phỏng vấn, phim có nhạc nền có thể kém chính xác. Vẫn chỉnh tay được.
- Máy mới thiếu font sẽ lỗi 2 test. Chạy `scripts/fetch_fonts.py`.
- Hai tài liệu hợp đồng API cũ (`docs/api/phase2...`, `phase3...`) không có trong repo. Dùng `backend/tests/contracts/snapshots/openapi.json`.
