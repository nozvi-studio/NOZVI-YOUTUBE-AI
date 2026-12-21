# Nhật ký quyết định

Vì sao dự án làm như hiện nay. Đọc trước khi đổi. Quyết định mới thêm lên đầu bảng phù hợp. Khi thay một quyết định cũ, sửa dòng đó và ghi rõ đã thay bằng gì.

Các dòng trước 2026-12-17 được gộp từ ghi chú nhánh cũ. Cột "Nguồn" là tên file trong [archive/kb-delta](archive/kb-delta/).

## Cách làm việc

| Ngày | Quyết định | Lý do | Nguồn |
| --- | --- | --- | --- |
| 2026-12-17 | Kiến thức dự án nằm trong repo, thay cho Notion và `.kb-delta` | AI đọc được ngay, tài liệu đi cùng code | |
| 2026-12-17 | `CLAUDE.md` là bộ quy tắc duy nhất, `GEMINI.md` chỉ trỏ sang | Hai bộ quy tắc sẽ lệch nhau | |
| 2026-12-17 | GitNexus chạy với `--index-only`, khóa bản 1.6.12 | Mặc định nó tự sửa `CLAUDE.md` và cài hook | |

## Kiến trúc

| Quyết định | Lý do | Nguồn |
| --- | --- | --- |
| Một gốc import duy nhất: `backend.app` | Hai gốc nạp cùng một file thành hai bản, test patch sẽ không có tác dụng | `refactor-modular` |
| Không để lại file re-export khi chuyển module | Test patch vào file trung gian vẫn đạt nhưng không kiểm tra gì | `refactor-modular` |
| `models/` và `schemas/` dùng chung, không chia theo module | `DubTask` được hơn 6 tính năng dùng | `refactor-modular` |
| Trạng thái pipeline lưu ở SQLite trên máy, Supabase chỉ giữ tài khoản, thị trường, log | Video nằm trên máy, giảm kết nối và độ trễ tới cloud | `feat-universal-pipeline-speed` |
| Thư mục `data/` là nguồn chính của danh sách video, việc gắn với `volume` của máy | Nhiều máy chung một Supabase không giành việc của nhau | `feat-local-data-scan-isolation` |
| Giới hạn kết nối DB rất thấp | Supabase Session Pooler chỉ cho 15 kết nối | `feat-faster-whisper-asr` |
| Chỉ dùng cổng DB 5432, không dùng 6543 | Migration không chạy được qua Transaction Pooler | code |
| Gọi tiến trình con qua `shared/subprocess_compat.py` | `uvicorn --reload` trên Windows không hỗ trợ subprocess của asyncio | `feat-phase1-backend` |

## Bước 1: SRT

| Quyết định | Lý do | Nguồn |
| --- | --- | --- |
| OCR là mặc định, tự chuyển sang ASR khi kết quả kém | Chữ trên hình chính xác hơn nghe khi video có phụ đề cứng | `refactor-modular` |
| Loại OCR khi không có câu, dưới 5 câu/phút, hoặc điểm dưới 50 | Đọc sai vùng vẫn được 78-85 điểm, nên chỉ nhìn điểm là không đủ | `refactor-modular` |
| Tự dò dải phụ đề từ 24 khung hình | Dải cố định ở đáy bỏ sót video có phụ đề cao hơn | `refactor-modular` |
| OCR dùng tối đa 8 luồng CPU | 18 luồng chậm hơn: 49 giây so với 17 giây | `refactor-modular` |
| Lưu engine nhận dạng theo từng video lúc tạo việc | Chạy lại vẫn cho kết quả nhất quán | `feat-asr-provider-settings` |
| Nhận giới tính bằng model ECAPA riêng, dự phòng bằng cao độ giọng | SpeechBrain không có model giới tính chính thức, cao độ hay nhầm giọng nam cao | `feat-phase3-backend` |

## Bước 2 và 3: Dịch, giọng đọc

| Quyết định | Lý do | Nguồn |
| --- | --- | --- |
| Dịch theo chuỗi nhà cung cấp có dự phòng | Một dịch vụ lỗi không làm hỏng cả video | `feat-phase1-backend` |
| Ghi rõ ngôn ngữ đích trong mọi câu gửi mô hình và kiểm tra chữ viết của từng lô | Lời nhắc viết bằng tiếng Việt, mô hình đôi khi trả cả lô bằng tiếng Việt. Lô sai lọt thẳng tới lồng tiếng và video | `fix/translation-target-language` |
| Lô sai ngôn ngữ chỉ dịch lại một lần rồi báo lỗi | Tránh tốn tiền lặp vô hạn. Các lô đúng đã vào cache nên chạy lại rẻ | `fix/translation-target-language` |
| Cache từng lô dịch và từng câu đọc | Chạy lại không tốn tiền lần nữa | `feat-omnivoice-tts-cloning` |
| Chỉ hai vai đọc nam và nữ, câu chưa rõ thì để người duyệt | Đơn giản khi cấu hình giọng cho mỗi thị trường | `feat-two-voice-narration` |
| Gỡ Edge TTS, mặc định OmniVoice | Edge TTS hay bị giới hạn lượt và ngắt kết nối. Dữ liệu cũ ghi `edge_tts` được hiểu là `omnivoice` | `feat-phase3-backend` |
| Gỡ bước AI soát lỗi SRT | Pipeline gọn lại 4 bước | `feat-phase3-backend` |

## Bước 4 và phần cứng

| Quyết định | Lý do | Nguồn |
| --- | --- | --- |
| Setup tải sẵn model OmniVoice vào `models/omnivoice`, ghim phiên bản `3fc979d` và kiểm SHA-256 | Máy mới không có model, server dừng ngay khi mở app. Tải khi dùng lần đầu thì dễ lỗi mạng và có thể nhận bản khác bản đã thử | `fix/setup-model-download` |
| `OMNIVOICE_MODEL_ID` dạng đường dẫn cục bộ mà không có thì server báo lỗi rõ, không coi là tên kho | Trước đây chuỗi `./models/omnivoice` bị gửi lên HuggingFace như tên kho, báo lỗi không liên quan | `fix/setup-model-download` |
| Tách 3 lớp thiếu AI gỡ lời thoại thì sidecar từ chối (`ai_unavailable`), render dùng cách 2 lớp | Bộ lọc không gỡ được lời thoại gốc, giọng cũ lẫn vào giọng lồng tiếng. Cách 2 lớp vẫn gỡ được | `fix/sep3-long-video` |
| Tách nhạc với tiếng động bằng bộ lọc hài âm / xung, không dùng model | Không có model sẵn nào tách thoại, nhạc, tiếng động. Demucs chỉ tách trống, bass, giọng, phần còn lại | `fix/sep3-long-video` |
| Sidecar tách theo đoạn 300 giây, chồng 2 giây, ghép crossfade | Cả bài trong RAM cần khoảng 0,56 GB mỗi phút. Đoạn 600 giây vẫn cấp phát 10,5 GB, đoạn 300 giây còn 7,9 GB | `fix/sep3-long-video` |
| Tách chạy thành việc nền, chỉ dừng khi quá `AUDIO_SEP3_TIMEOUT_SECONDS` không có tiến độ | Video 88 phút cần khoảng 1 giờ. Giới hạn tổng thời gian làm app bỏ cuộc trong khi sidecar vẫn chiếm GPU | `fix/sep3-long-video` |
| Tách 3 lớp dùng môi trường riêng `.venv-gpu-audio`, ghim PyTorch 2.11 cu128 và torchvision 0.26 | Cài không ghim thì pip thay PyTorch GPU bằng bản CPU. Gộp vào môi trường chính dễ làm hỏng OmniVoice | `fix/sep3-long-video` |
| Giữ `onnxruntime-gpu==1.26.0` | Từ 1.28 cần CUDA 13 | `refactor-modular` |
| Kiểm tra CUDA bằng `cuda_ready()`, không dùng `get_available_providers()` | Hàm có sẵn báo có CUDA ngay cả khi thực tế chạy bằng CPU | `refactor-modular` |
| MDX chạy batch 1 | Cùng tốc độ, VRAM 2,8 GB thay vì 9,2 GB | `refactor-modular` |
| Chia lượt GPU theo ưu tiên, OCR nhường sau mỗi 60 giây | Lượt 10 giây làm OCR chậm gấp đôi | `refactor-modular` |
| Thứ tự khóa khi tách nhạc: `_gate`, lượt GPU, rồi khóa file | Lấy lượt GPU trước sẽ bị kẹt vĩnh viễn | `refactor-modular` |
| Model nặng chạy ở sidecar riêng | Worker chính không cần PyTorch, sidecar lỗi vẫn có đường dự phòng | `feat-phase2-backend` |
| Chọn bộ mã hóa bằng đo thực tế trên từng máy | Phần cứng có tên mạnh hơn chưa chắc nhanh hơn | `feat-bundled-ffmpeg-render-check` |
| Che chữ gốc trước khi đổi tỉ lệ khung hình | Làm ngược lại sẽ che nhầm vào viền đen | `feat-phase2-backend` |
| Khung che theo vùng phụ đề OCR của từng video (vùng khoanh, rồi vùng tự dò), Cài đặt chỉ là dự phòng | Khung cố định 14% / 6% để lộ phụ đề nằm cao hơn, dù OCR đã biết vị trí | `fix/mask-follows-ocr-band` |
| Vùng tự dò lưu trong cột JSON `ocr_config` (khóa `detectedBand`), không thêm cột | Không cần migration trên Supabase dùng chung. Khóa này không được tính là vùng người dùng chọn | `fix/mask-follows-ocr-band` |
| Khung che theo vùng tự dò bỏ 4,5% trong 5% lề của bước dò | Lề 5% để OCR không cắt chữ. Dùng nguyên cho khung che thì dải mờ dày gấp khoảng 3 lần chữ | `fix/mask-follows-ocr-band` |
| Nhiều vùng khoanh thì che vùng thấp nhất | Che gộp các vùng sẽ làm mờ gần hết khung hình | `fix/mask-follows-ocr-band` |
| Không tự tắt che khi nghi video không có phụ đề gốc | Quên che làm lộ chữ gốc, người xem thấy ngay. Người dùng tắt tay ở bước 4 | `fix/mask-follows-ocr-band` |
