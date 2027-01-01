# Pipeline và công nghệ của NOZVI Studio

Ảnh chụp cấu hình ngày **2026-12-14** trên working tree nhánh `feat/phase3-backend`, HEAD `ed220ff`. Tài liệu đối chiếu mã nguồn, cấu hình local và các bản ghi trong SQLite. Cấu hình Markets trên Supabase có thể ghi đè provider của từng lượt chạy. Các dịch vụ bên ngoài chưa được gọi trong lần đối chiếu này. Phần OCR, tách âm nền và ONNX Runtime được cập nhật ngày **2026-12-16** trên nhánh `refactor/modular`.

## 1. Luồng xử lý

```mermaid
flowchart TD
    A["Intake · Google Drive, tải TUS hoặc quét /data"] --> B["Bước 1 · ASR/OCR → SRT gốc"]
    B --> C["Bước 2 · Dịch → SRT theo thị trường"]
    C --> D["Bước 3 · Duyệt giọng, tổng hợp → MP3 theo thị trường"]
    D --> E["Bước 4 · Trộn âm, xử lý phụ đề và khung hình → MP4"]
    C --> E
    A -. "Nhận diện đầu ra đã có khi quét /data" .-> B
```

Worker xử lý theo các bước và thị trường đã chọn cho video. Nếu bật các bước tiếp theo trong cấu hình tác vụ, worker có thể chuyển tiếp từ SRT sang dịch, từ dịch sang chuẩn bị hoặc tạo TTS, rồi sang render. Người dùng cũng có thể chạy lại từng bước và xem tiến độ trong các hàng đợi. SRT dịch được đưa vào render khi bật phụ đề. MP3 TTS cung cấp âm thanh lồng tiếng.

### Các bước xử lý và tài nguyên

Các bảng dưới đây mô tả tài nguyên theo mã trên nhánh `refactor/modular` ngày **2026-12-16**. **CPU/GPU** là nơi xử lý dữ liệu hoặc chạy model. **API** ghi rõ dịch vụ nhận lời gọi. Với sidecar HTTP chạy cùng máy, việc gọi API và việc dùng GPU có thể diễn ra trên cùng máy. **Ổ đĩa/DB** ghi rõ nơi có đọc hoặc ghi đáng kể.

#### Intake

| Bước nhỏ | Xử lý | Tài nguyên |
| --- | --- | --- |
| Chọn nguồn và tạo tác vụ | Người dùng chọn video, thị trường và các bước cần chạy. Khi tạo tác vụ mới từ Drive hoặc TUS, backend lưu engine SRT theo thiết lập tài khoản. | CPU nhẹ, API NOZVI, DB trạng thái pipeline. |
| Lấy video từ Google Drive | Xác thực OAuth, liệt kê tệp và tải video khi worker cần nguồn. | Mạng, Google Drive API, ổ đĩa ghi video. |
| Tải file từ máy người dùng | Trình duyệt gửi từng phần qua TUS và có thể tiếp tục sau khi gián đoạn. | Mạng, API TUS của NOZVI, ổ đĩa ghi vùng tạm. |
| Quét `data/` | Đọc thư mục local, nhận diện video, SRT, MP3 và MP4 đã có, rồi đồng bộ trạng thái. | CPU nhẹ, ổ đĩa, DB trạng thái pipeline. |

[API Intake](../backend/app/modules/pipeline/router.py) · [Worker lấy video](../backend/app/worker/stages/download_stage.py) · [Bộ quét local](../backend/app/modules/pipeline/local_data_scanner.py)

#### Bước 1 — Tạo SRT gốc

| Bước nhỏ | Xử lý | Tài nguyên |
| --- | --- | --- |
| Đọc metadata và tách âm thanh | FFprobe đọc thời lượng. FFmpeg trích âm thanh và chia đoạn. Worker có thể dùng lại các đoạn từ lần chạy trước. Bước chuẩn bị âm thanh diễn ra trước khi chọn nhánh OCR/ASR và còn phục vụ phân tích người nói. | CPU với FFprobe/FFmpeg, ổ đĩa đọc video và ghi WAV. |
| Nhận dạng lời thoại (ASR) | Faster-Whisper đọc các đoạn âm thanh và lưu transcript theo đoạn. Groq Whisper là tùy chọn khi người dùng chọn Groq. | Faster-Whisper dùng GPU CUDA hoặc CPU theo cấu hình. Groq cần mạng và gọi API Groq để gửi audio. |
| Đọc chữ trên hình (OCR) | FFmpeg lấy khung hình. Khi người dùng chưa chọn vùng, worker lấy 24 khung hình trải đều video để tự tìm dải phụ đề, và dùng dải đáy mặc định nếu không xác định được. RapidOCR đọc dải đó và gộp kết quả qua các khung hình. Dòng chỉ có một chữ và chỉ thấy ở một khung hình thì đọc thêm tối đa hai khung sát bên (cách nửa nhịp lấy mẫu): thấy lại đúng chữ đó mới giữ, tối đa 200 dòng mỗi video. Khi quá nửa số dòng là chữ Trung, Nhật hoặc Hàn, dòng chỉ có một chữ cái Latin ("O", "H") bị bỏ. Với `hardsub_ocr`, worker chuyển sang ASR khi OCR thiếu engine, không có câu nào, có dưới 5 câu mỗi phút (trừ khi người dùng tự chọn vùng) hoặc điểm trung bình dưới 50. | CPU cho đọc khung hình và xử lý ảnh. RapidOCR dùng GPU khi worker mở được phiên CUDA (hoặc có DirectML), nếu không thì dùng CPU với tối đa 8 luồng. Khi chạy GPU, OCR nhường một lô cho việc TTS hoặc tách âm đang chờ sau mỗi 60 giây rồi đọc tiếp đúng khung hình đó. |
| Hợp nhất kết quả Hybrid | Với `hybrid_ocr`, worker chạy ASR và OCR rồi hợp nhất kết quả theo thời gian. Nếu kết quả OCR không đạt ngưỡng ở trên, worker chỉ giữ SRT từ ASR. | Tài nguyên của cả hai nhánh, CPU để hợp nhất câu. |
| Chấm điểm và đọc lại có chọn lọc | Chấm điểm từ metadata của lần nhận dạng đầu. Nếu bật `recheck`, OCR lấy thêm một khung hình cho các câu điểm thấp, mặc định tối đa 40 câu dưới 60 điểm. | CPU khi chấm điểm. Riêng lượt đọc lại dùng CPU để lấy khung hình và CPU hoặc GPU cho OCR. |
| Tách người nói và gán vai | Dùng WAV để phân tích lượt nói và căn với SRT. Thử Pyannote khi đủ điều kiện, có đường dự phòng Silero/CAM++ qua `sherpa-onnx`. Gán vai từ ECAPA-TDNN, F0, CAM++/KNN hoặc lựa chọn thủ công. | CPU cho Pyannote và Silero/CAM++ theo đường chạy hiện tại, cùng F0 và KNN. ECAPA-TDNN dùng GPU CUDA nếu có và chỉ giữ slot GPU trong lúc chạy. Mạng có thể cần ở lần tải model. |
| Lưu kết quả | Lưu vùng phụ đề tự dò vào `ocr_config.detectedBand` nếu kết quả OCR được dùng. Ghi `<video>.srt`, kết quả phân tích người nói, file `<video>.score.json` và nguồn SRT. Đưa vào hàng đợi dịch nếu tác vụ đã chọn bước đó. | CPU nhẹ, ổ đĩa, DB trạng thái pipeline. |

[Điều phối bước SRT](../backend/app/worker/stages/srt_stage.py) · [Worker ASR](../backend/app/worker/stages/asr_stage.py) · [Worker OCR](../backend/app/worker/stages/ocr_stage.py) · [Phân tích người nói](../backend/app/modules/speakers/speaker_review.py)

#### Bước 2 — Dịch SRT theo thị trường

| Bước nhỏ | Xử lý | Tài nguyên |
| --- | --- | --- |
| Chuẩn bị từng thị trường | Đọc SRT gốc, lấy cấu hình Markets, chọn Glossary phù hợp và tính ngân sách ký tự theo thời lượng từng câu. | CPU, ổ đĩa, PostgreSQL/Supabase cho Markets và Glossary. |
| Bảng nhân vật | Nếu chưa có `<video>.<MARKET>.csv`, hoặc phụ đề gốc mới hơn file đó, gọi provider đọc toàn bộ SRT gốc (400 câu mỗi lần), thêm tên và cách xưng hô còn thiếu rồi lưu file. Các dòng có tên xuất hiện trong phụ đề được đưa vào lời nhắc, trước bảng thuật ngữ. | API dịch vụ dịch, ổ đĩa. |
| Chia lô và kiểm tra cache | Tra cache theo thị trường và cấu hình dịch. Lô đã có dữ liệu hợp lệ và đúng ngôn ngữ đích được dùng lại. | CPU nhẹ, ổ đĩa. |
| Dịch và xử lý câu thiếu/quá dài | Gửi lô chưa có cache đến provider trong chuỗi cấu hình. Lời nhắc và mọi câu yêu cầu đều ghi rõ ngôn ngữ đích của thị trường. Mỗi câu gửi kèm `source` (phần đầu của câu gốc) để model chép lại; chỉ nhận câu khớp cả số thứ tự và `source`, câu sai chỗ, thiếu hoặc còn chữ Hán được dịch lại theo nhóm 10 câu rồi từng câu. Có thể gọi thêm để rút gọn câu quá dài. Mỗi lô được kiểm tra chữ viết: ngôn ngữ có chữ riêng (Hàn, Nhật, Thái, Nga, Hindi, Ả Rập) phải có chữ đó ở quá nửa số câu, ngôn ngữ chữ Latin khác không được có chữ cái riêng của tiếng Việt. Lô sai được dịch lại một lần, vẫn sai thì dừng và báo lỗi, không lưu. | Mạng, API Anthropic Claude, OpenAI hoặc Google Gemini. CPU nhẹ để chuẩn bị và kiểm tra phản hồi. |
| Lưu SRT dịch | Ghép kết quả theo thứ tự câu, ghi `<video>.<MARKET>.srt`, lưu tiến độ và thống kê sử dụng rồi đưa sang TTS nếu đã chọn. | CPU nhẹ, ổ đĩa, DB. |

[Điều phối bản dịch](../backend/app/modules/translation/srt_translator.py) · [Dịch theo lô](../backend/app/modules/translation/translation_engine.py)

#### Bước 3 — Tổng hợp giọng đọc TTS

| Bước nhỏ | Xử lý | Tài nguyên |
| --- | --- | --- |
| Chuẩn bị và duyệt lời đọc | Đọc SRT dịch, ghép vai theo mốc thời gian, chọn giọng, mẫu tham chiếu và cấu hình cao trào. Có thể chỉnh câu, đổi giọng và nghe thử. | CPU, ổ đĩa, API NOZVI và DB. Nếu cần phân tích lại người nói, áp dụng tài nguyên của bước SRT. |
| Tổng hợp câu chưa có cache | OmniVoice tổng hợp qua sidecar trên máy, qua URL từ xa hoặc bằng model nạp trực tiếp. Các dòng liền nhau của cùng nhân vật và cùng giọng, cách nhau tối đa 0,6 giây và cả câu không quá 8 giây, được gộp thành một câu và tạo giọng một lần (`narration_grouping.py`). Các câu cùng giọng được xếp theo độ dài trước khi chia lô, giúp TTS nhanh hơn khoảng 9% (đo trên 1.280 câu). Gemini TTS gửi câu lên Google. | OmniVoice dùng GPU CUDA hoặc CPU theo thiết bị nơi model chạy. Khi dùng sidecar, worker gọi HTTP. Worker chỉ giữ slot GPU trong lúc gửi yêu cầu tổng hợp. Gemini dùng mạng và Google Gemini TTS API. |
| Kiểm tra và xử lý câu lệch | Kiểm tra khoảng lặng, độ chói, F0 và độ giống mẫu giọng trong luồng QC OmniVoice. Câu có vấn đề có thể được tổng hợp lại. Luồng TTS cũng có thể gọi LLM để rút gọn câu khó khớp thời lượng. | CPU cho phân tích âm học và CAM++, chạy ngoài slot GPU và gối lên lô kế tiếp. Tổng hợp lại dùng tài nguyên của provider TTS. Rút gọn bằng LLM cần mạng và API dịch. |
| Ghép PCM và xuất MP3 | Đặt từng câu vào đúng mốc thời gian, ghép track, dùng FFmpeg mã hóa MP3, lưu bản nội bộ và bản cạnh video. | CPU với PCM/FFmpeg, ổ đĩa cho cache và `<video>.<MARKET>.mp3`. |

Khi máy chọn vina-tts, `narration_vina.py` gộp câu và khớp thời lượng giống OmniVoice nhưng gửi từng câu tới server vina-tts trên máy, tối đa 4 câu cùng lúc cho cả máy (ít hơn ở chế độ phần cứng thấp). Bước này dùng CPU, không giữ lượt GPU.

[Tổng hợp và xuất giọng đọc](../backend/app/modules/narration/narration_render.py) · [OmniVoice local](../backend/app/modules/tts/tts_omnivoice_local.py) · [QC âm học](../backend/app/modules/tts/tts_qc.py)

#### Bước 4 — Xem trước và render MP4

| Bước nhỏ | Xử lý | Tài nguyên |
| --- | --- | --- |
| Chuẩn bị đầu vào | Đọc video, MP3 lồng tiếng, SRT dịch và cấu hình riêng theo video. Kiểm tra xem đã có âm nền hoặc video inpaint được lưu lại chưa. | CPU nhẹ, ổ đĩa, DB trạng thái pipeline. |
| Tách và làm sạch âm nền | Chế độ lấy theo Cài đặt, hoặc theo lựa chọn riêng của video ở bước 4 (ô "Tách âm", lưu trong `render_overrides`). `fast_2stem` dùng UVR MDX-Net nếu chưa có cache, mỗi đoạn chạy hai lượt để khử rè của model, các đoạn nối bằng crossfade 20 ms. Nếu tác vụ có bước TTS hoặc render, worker tách sẵn ngay sau khi có SRT gốc, khi GPU rảnh. Nếu mốc thời gian SRT gốc đổi trước lần render đầu, worker tách lại. `cinematic_3stem` gọi sidecar tách nhạc/SFX và lấy stem thoại gốc nếu có. Có thể bật lọc sâu khi sidecar hỗ trợ. | GPU cho MDX-Net khi mở được phiên CUDA (batch 1, khoảng 2,8 GB VRAM), nếu không thì CPU. Với 3-stem, worker gọi HTTP và sidecar dùng CPU/GPU theo model. Ổ đĩa lưu các stem. |
| Xử lý hardsub | Vị trí khung che lấy theo thứ tự: vùng người dùng khoanh khi OCR (vùng thấp nhất), vùng tự dò, rồi "Cách đáy" và "Cao vùng che" trong Cài đặt. Vùng tự dò được bỏ 4,5% lề của bước dò ở mỗi bên (trừ bên đã chạm mép khung hình). Khung che rộng hết chiều ngang, thêm lề 1% trên và dưới, cao tối đa 35%. Vùng có cạnh dưới cao hơn 40% tính từ đáy thì dùng Cài đặt. Phụ đề mới được đặt trong khung che. `blur` hoặc `box` dùng bộ lọc FFmpeg. `inpaint` ưu tiên cache, nếu cần thì gọi sidecar ProPainter/STTN và có thể quay về `blur`/`box`. | CPU cho blur/box. GPU ở sidecar cho ProPainter/STTN, HTTP giữa worker và sidecar, ổ đĩa cho cache. |
| Trộn âm, ghi phụ đề và định khung | FFmpeg trộn giọng mới, nhạc, SFX và phần thoại gốc nếu bật. Nếu bật `musicDuckGain`, nhạc (cả nền khi tách 2 lớp) hạ xuống mức đó khi file giọng có tiếng; SFX và thoại gốc giữ nguyên. FFmpeg/libass ghi phụ đề dịch và áp dụng tỷ lệ hoặc kiểu khung hình. Kích thước xuất: 16:9 1920x1080, 9:16 1080x1920, 4:3 1440x1080, 3:4 1080x1440, 1:1 1080x1080, 4:5 1080x1350, 21:9 2520x1080 (cạnh ngắn luôn 1080, video nhỏ hơn được phóng to). Kiểu "Cắt bớt" đặt phụ đề theo phần khung che còn thấy sau khi cắt; khung che bị cắt mất thì giữ vị trí cũ. | CPU cho trộn âm, dựng chữ và các bộ lọc. |
| Mã hóa và lưu MP4 | Sao chép luồng video nếu cấu hình cho phép. Khi cần mã hóa lại H.264, ưu tiên NVENC, Quick Sync hoặc AMF nếu dùng được, rồi dự phòng bằng `libx264`. | Bộ mã hóa phần cứng hoặc CPU, ổ đĩa cho `<video>.<MARKET>.mp4`, DB tiến độ. |
| Xem trước theo yêu cầu | API tạo clip MP4 10 giây hoặc một khung PNG và dùng lại các đầu ra trung gian sẵn có khi phù hợp. Chế độ inpaint của bản xem trước dùng cache, hoặc áp dụng fallback nếu chưa có cache. | API NOZVI, CPU cho FFmpeg và mã hóa MP4 bằng `libx264`, ổ đĩa tạm. |

[Điều phối render](../backend/app/modules/render/video_renderer.py) · [Bản xem trước](../backend/app/modules/render/render_preview.py) · [Chọn bộ mã hóa](../backend/app/modules/render/render_encoders.py)

### Điều phối tài nguyên khi chạy nhiều video

**Thiết kế đề xuất.** Mỗi máy vật lý có một bộ điều phối cấp quyền chạy cho worker, API xem trước và sidecar trên máy đó. Nhiều video có thể chạy đồng thời khi các bước của chúng dùng những tài nguyên còn chỗ. Hai lượt suy luận trên cùng GPU sẽ xếp hàng sau nhau.

Hiện worker có bốn hàng đợi tài nguyên trong bộ nhớ tiến trình. Khi khởi chạy nhiều tiến trình, mỗi tiến trình có bộ đếm riêng. Cơ chế giữ quyền xử lý tác vụ hiện tại giúp tránh nhận trùng một video, còn việc chia CPU/GPU giữa nhiều tác vụ cần bộ điều phối chung.

Trong một tiến trình worker, slot GPU hiện được chia theo các quy tắc sau:

- **Giữa các video TTS:** video vào trước đi trước. Tối đa hai tác vụ OmniVoice local chạy cùng lúc, video sau chỉ dùng các khoảng GPU trống.
- **Chế độ phần cứng và card đồ họa:** sau mỗi lượt dùng làn GPU dài `t` giây, làn nghỉ `t` × 0 / 0,25 / 1,0 giây (Tối đa / Cân bằng / Nhẹ, tối đa 30 giây) để ứng dụng khác dùng card; OCR và tách âm nền còn nghỉ tại điểm dừng mỗi 60 giây. Whisper, tách âm 3 lớp và xóa chữ trên hình chỉ nghỉ ở cuối. Tạo giọng dùng cỡ lô `OMNIVOICE_BATCH_SIZE` (Nhẹ tối đa 6) và giữ 3 / 1 / 1 lô chờ sẵn. Chế độ lưu trên máy (`data/.nozvi_machine.json`), worker đọc lại 5 giây một lần. Đo 40 câu KR trên RTX 5060 Ti, lô 16: Tối đa 5,7 giây, card bận 85%; Cân bằng 7,5 giây, 65%; Nhẹ 9,8 giây, 35%.
- **Giữa OCR/ASR và TTS:** OCR/ASR được ưu tiên. OCR nhường một lô sau mỗi 60 giây, việc chờ quá 30 giây được ưu tiên ở lượt cấp slot kế tiếp. ASR và lượt tách âm nền do render gọi giữ slot đến khi xong.
- **Tách âm nền sớm:** ưu tiên thấp nhất, nhường slot sau mỗi đoạn khoảng 5 giây âm thanh. Khi một render cần tách âm nền, lượt sớm đang chạy được nâng ưu tiên và chạy đến hết, kể cả khi render đó thuộc video khác. Tính năng này tắt khi `WORKER_PROCESSES` lớn hơn 1.
- **Trích WAV không xếp hàng:** video 87 phút chỉ mất khoảng 5 giây, trong khi phân tích người nói giữ slot CPU khoảng 77 giây.
- **Số đo trên RTX 5060 Ti:** OCR đoạn 30 phút cùng TTS 320 câu: TTS có lô đầu sau 70 giây thay vì 123 giây, OCR xong ở giây 123 thay vì 114. Hai video TTS 320 câu: xong cả hai sau 154 giây thay vì 184 giây. Tách âm nền đoạn 30 phút mất 90 giây; khi đã tách sớm, render không phải chờ bước này. TTS 320 câu chạy cùng lượt tách sớm mất 78,5 giây, so với 78,2 giây khi chạy riêng.

[Hàng đợi tài nguyên hiện tại](../backend/app/shared/resource_lanes.py) · [Khởi chạy worker](../backend/app/worker/__main__.py) · [Cơ chế nhận tác vụ](../backend/app/worker/job_queue.py)

| Tài nguyên | Ai dùng | Giới hạn khởi điểm cho một máy |
| --- | --- | --- |
| GPU suy luận | Faster-Whisper CUDA, RapidOCR trên GPU, ECAPA-TDNN CUDA, OmniVoice local, UVR MDX-Net GPU và các sidecar GPU trên cùng máy. | **1 lượt suy luận mỗi GPU**. Một lượt có thể xử lý nhiều câu trong một batch. Tính cả VRAM của model đang nằm trong bộ nhớ khi kiểm tra chỗ trống. Đo trên RTX 5060 Ti 16 GB: Faster-Whisper, OmniVoice, MDX-Net và RapidOCR cùng nằm trong VRAM có đỉnh 10,7 GB khi chạy lần lượt. |
| CPU xử lý nặng | FFmpeg trích WAV hoặc khung hình, OCR/ASR trên CPU, phân tích người nói, trộn PCM, FFmpeg render hoặc preview. | **1 lượt CPU nặng** để khởi điểm. Giới hạn số luồng FFmpeg, ONNX hoặc PyTorch theo cấu hình phần cứng. Chừa CPU và RAM cho API và hệ điều hành. |
| Bộ mã hóa video phần cứng | NVENC, Quick Sync hoặc AMF. Trộn âm và các bộ lọc vẫn cần CPU. | Khởi điểm **1 lượt mã hóa**, vẫn tính vào ngân sách CPU/RAM. Nếu encoder dùng cùng thiết bị với GPU suy luận, cho hai lượt chạy đồng thời sau khi đo được VRAM và băng thông bộ nhớ còn đủ. |
| Mạng và API | Google Drive, TUS, Groq, Claude, OpenAI, Gemini và sidecar từ xa. | Khởi điểm **1 lượt tải video lớn**. Đặt giới hạn số lời gọi đồng thời, tốc độ yêu cầu và token theo từng provider hoặc hạn ngạch dùng chung. Khi provider trả HTTP 429, đưa việc vào thời gian chờ trước khi thử lại. |
| RAM và ổ đĩa | Bộ nhớ model, tệp tải xuống, WAV/PCM, cache và MP4 đầu ra. | Cấp ngân sách RAM cùng slot xử lý. Dự trữ dung lượng trước khi tải hoặc tạo đầu ra lớn bằng cơ chế đặt chỗ ổ đĩa hiện có. Dừng nhận việc ghi lớn khi phần còn trống thấp hơn ngưỡng an toàn đã cấu hình. |

#### Luồng nhận và thực thi công việc

1. **Đưa bước đã đủ đầu vào vào hàng đợi.** SRT gốc chạy theo video. Dịch, TTS và render chạy theo cặp video–thị trường. Sau khi lưu SRT gốc, các thị trường có thể dịch song song trong giới hạn quota. Tách âm nền và inpainting dùng một kết quả chung nếu cùng video nguồn và cùng cấu hình xử lý.
2. **Cấp đồng thời mọi tài nguyên cần cho phần việc sắp chạy.** Worker khai báo nhu cầu ngay trước phần việc nặng, chẳng hạn GPU và RAM cho OCR, hoặc encoder, CPU và dung lượng ghi cho render. Bộ điều phối cấp đủ trong một giao dịch hoặc để việc chờ, tránh tình trạng một worker giữ GPU trong khi chờ CPU. SQLite trên cùng máy có thể dùng giao dịch ghi ngắn để giữ slot. Mọi tiến trình phải dùng cùng bộ đếm theo máy và theo GPU.
3. **Giải phóng slot ngay khi phần việc hoàn tất.** Ví dụ, OCR trả slot GPU sau khi trích phụ đề, rồi chờ slot CPU để phân tích người nói. Luồng này cho phép TTS của video khác dùng GPU trong lúc phân tích. Khi chuyển từ GPU sang CPU vì fallback, worker trả slot GPU trước rồi xin lại ngân sách CPU.
4. **Ưu tiên xong từng video, luân phiên giữa các loại việc.** Các việc cùng loại chạy theo thứ tự video, vì xen kẽ hai việc bằng nhau không giúp việc nào xong sớm hơn. Việc khác loại được chen một lô hữu hạn, chẳng hạn TTS chen giữa lượt OCR dài. Tăng ưu tiên theo thời gian chờ và đặt giới hạn riêng cho preview. Render FFmpeg hoặc sidecar chạy nguyên lượt giữ slot đến khi kết thúc.
5. **Thu hồi theo trạng thái thực thi.** Worker gia hạn quyền nhận việc và quyền dùng tài nguyên. Khi hủy, mất quyền hoặc hết thời gian chờ, dừng tiến trình con và xác nhận sidecar đã kết thúc trước khi cấp lại tài nguyên. Lần chạy sau dùng lại phần đã lưu hợp lệ. Kiểm tra quyền hiện tại trước khi công bố đầu ra để lượt cũ không ghi đè kết quả của lượt mới.

API preview, tác vụ chạy lại, sidecar cục bộ và worker chạy nền đều đi qua bộ điều phối. Với nhiều máy cùng dùng một khóa API, bộ đếm quota provider cần được chia sẻ giữa các máy. Bộ đếm CPU/GPU vẫn tính theo từng máy vật lý.

#### Timeline xử lý ba video trên một GPU

Ba video **A**, **B** và **C** vào hàng đợi cùng lúc, mỗi video xuất một bản theo thị trường. Trong ví dụ, GPU chạy Faster-Whisper, OmniVoice và tách âm nền. CPU chạy phân tích người nói bằng CAM++, ghép MP3 và mã hóa video bằng `libx264`. Mỗi mốc là thứ tự minh họa khi đầu vào và tài nguyên đã sẵn sàng. Thời lượng thực tế của các mốc có thể khác nhau.

| Mốc | GPU suy luận · 1 slot | CPU xử lý nặng · 1 slot | Mạng / API | Chờ hoặc đầu ra |
| --- | --- | --- | --- | --- |
| 01 | — | — | **A** tải video từ Drive | **B**, **C** chờ lượt tải. |
| 02 | — | **A** trích WAV | **B** tải video từ Drive | **A** có WAV để chạy ASR. |
| 03 | **A** chạy ASR | **B** trích WAV | **C** tải video từ Drive | **C** chờ CPU để trích WAV. |
| 04 | **B** chạy ASR | **A** phân tích người nói | — | **A** lưu SRT gốc. **C** tiếp tục chờ CPU. |
| 05 | — | **C** trích WAV | **A** gọi API dịch | **B** chờ CPU để phân tích người nói. **A** có SRT dịch. |
| 06 | **C** chạy ASR | **B** phân tích người nói | — | **A** đã có SRT dịch, chờ GPU để tạo TTS. **B** có SRT gốc. |
| 07 | **A** tạo TTS | **C** phân tích người nói | **B** gọi API dịch | **C** có SRT gốc. **B** có SRT dịch. |
| 08 | **B** tạo TTS | **A** ghép và mã hóa MP3 | **C** gọi API dịch | **A** có MP3. **C** có SRT dịch. |
| 09 | **C** tạo TTS | **B** ghép và mã hóa MP3 | — | **A** chờ GPU để tách âm nền. **B** có MP3. |
| 10 | **A** tách âm nền | **C** ghép và mã hóa MP3 | — | **A** có đủ đầu vào để render. **C** có MP3. |
| 11 | **B** tách âm nền | **A** render và mã hóa video | — | **A** xuất MP4. **B** có đủ đầu vào để render. |
| 12 | **C** tách âm nền | **B** render và mã hóa video | — | **B** xuất MP4. **C** có đủ đầu vào để render. |
| 13 | — | **C** render và mã hóa video | — | **C** xuất MP4. |

`—` biểu thị tài nguyên đang rảnh trong ví dụ. Mốc 06 cho thấy **C dùng GPU để chạy ASR trong lúc A chờ TTS**, còn B vẫn phân tích người nói trên CPU. Nếu video đã có cache âm nền hợp lệ, video đó có thể bỏ qua lượt tách âm nền và xin slot render ngay khi đủ đầu vào. Lượt tách sớm dùng các khoảng GPU trống như mốc 05 để tạo cache này.

#### Cách đưa vào hệ thống

1. Dùng `WORKER_PROCESSES=1` như cấu hình tạm trong lúc bổ sung bộ cấp slot dùng chung. Một tiến trình worker vẫn có thể xen kẽ nhiều tác vụ bất đồng bộ. Preview và sidecar cần được tích hợp để giới hạn tài nguyên áp dụng cho cả máy.
2. Thay phần cấp slot trong `ResourceLanes` bằng bộ cấp slot theo máy dùng chung giữa các tiến trình. Giữ cơ chế nhận việc và heartbeat hiện tại, bổ sung cấp tài nguyên theo từng phần việc, giới hạn thread và trạng thái **Đang chờ CPU/GPU/API** để người dùng biết tác vụ đang đợi gì.
3. Kiểm chứng với ít nhất hai tiến trình worker và nhiều video. Xác nhận mỗi GPU chỉ có một lượt suy luận theo cấu hình, preview cũng tuân theo giới hạn, việc ở các nhóm tài nguyên khác vẫn chạy được, quota provider được tôn trọng và việc hủy hoặc worker dừng bất ngờ không tạo hai lượt giữ cùng slot.

[Giới hạn phần cứng](../backend/app/shared/hardware_policy.py) · [Vòng lặp worker](../backend/app/worker/runner.py) · [Đặt chỗ ổ đĩa](../backend/app/modules/pipeline/disk_ledger.py)

## 2. Provider và engine

**Cấu hình local** là giá trị đọc từ môi trường của workspace. **SQLite** cho biết giá trị được lưu trên các bản ghi local, trong đó có thể có dữ liệu được nhận diện từ tệp có sẵn. **Tùy chọn** là khả năng đã tích hợp trong mã và cần đủ cấu hình, model hoặc dịch vụ để chạy.

| Hạng mục | Quan sát trên workspace | Mặc định, tùy chọn và dự phòng trong mã |
| --- | --- | --- |
| ASR | Dùng khi chọn ASR/Hybrid hoặc khi OCR chuyển sang ASR. Faster-Whisper, model `large-v3-turbo`, thiết bị `cuda`, kiểu tính toán `float16`. VAD đang tắt. Bốn tác vụ local lưu `asr_provider=faster_whisper`; trường engine thực tế của SRT để trống. | Faster-Whisper dùng CTranslate2. Có thể chọn Groq Whisper qua API, model `whisper-large-v3-turbo`. |
| OCR hardsub | Cấu hình local chọn `ASR_PROVIDER=hardsub_ocr`. Môi trường có RapidOCR và `onnxruntime-gpu` 1.26.0, đã mở được phiên CUDA. Đoạn 3 phút: khoảng 16 giây trên GPU, 23–29 giây trên CPU. | RapidOCR + ONNX Runtime. `hardsub_ocr` dùng kết quả OCR khi đạt ngưỡng mật độ câu và điểm, nếu không thì chuyển sang ASR. `hybrid_ocr` dùng cả hai. Backend có OCR nhiều vùng, kiểm tra tiếng Trung và chấm `srt_score`. |
| Dịch | Chuỗi provider từ môi trường là `anthropic`, model `claude-haiku-5-5`. Provider đã xử lý từng bản dịch và chuỗi thực tế trong Markets chưa được xác minh trong lần kiểm tra này. | Chuỗi provider có thứ tự: Anthropic Claude, OpenAI hoặc Google Gemini tùy cấu hình. Model cấu hình cho hai tùy chọn sau là `gpt-5.6` và `gemini-2.5-flash`. Fallback chỉ chạy khi provider tương ứng nằm trong chuỗi và có thông tin xác thực. |
| TTS | Trong năm bản đọc `ready` ở SQLite, bốn bản lưu provider `omnivoice`, một bản để trống. Có cấu hình URL OmniVoice và model local `./models/omnivoice`. Cách chạy local hay qua URL của từng bản đọc chưa được xác minh. | **OmniVoice** là mặc định khi chưa chọn provider trong Markets (chạy qua API riêng hoặc model local). **Google Gemini TTS** là tùy chọn cloud API với model cấu hình `gemini-2.5-flash-preview-tts` / `gemini-2.5-pro-preview-tts`. |
| Phân vai và QC giọng | Có `sherpa-onnx` trong môi trường; SQLite hiện không cung cấp bằng chứng về engine phân vai của từng lượt chạy. | Pyannote Community-1 nếu đủ model và runtime; CAM++ qua `sherpa-onnx` làm đường dự phòng và dùng cho embedding, KNN mượn vai. ECAPA-TDNN `JaesungHuh/voice-gender-classifier` hỗ trợ gán Nam/Nữ, với F0 làm dự phòng. QC dùng các phép đo im lặng, phổ âm, F0 qua Praat/Parselmouth và độ tương tự giọng qua CAM++ khi đủ điều kiện. |
| Âm nền và 3-stem | Bốn job render `ready` ghi rõ `fast_2stem`, một job để trống. Môi trường chưa đặt URL cho sidecar 3-stem. MDX-Net chạy được trên CUDA: đoạn 3 phút mất khoảng 10 giây, so với 34–35 giây trên CPU. | `fast_2stem` dùng UVR MDX-Net Inst HQ 3 qua ONNX Runtime. `cinematic_3stem` dùng sidecar; mã hiện chạy MelBand-RoFormer nếu có `audio-separator`, rồi tách nhạc/SFX bằng HPSS. DeepFilterNet và PANNs CNN14 là các bước lọc tùy chọn; hai gói này chưa có trong môi trường kiểm tra. |
| Xử lý hardsub | Ba job render `ready` ghi `blur`, một job ghi `none`, một job để trống. Môi trường chưa đặt URL cho sidecar inpainting. | FFmpeg hỗ trợ `blur`, `box` và `none`. Chế độ `inpaint` nối sidecar ProPainter hoặc STTN; có engine OpenCV CPU tùy cấu hình và fallback `blur`/`box`. Chưa thấy ProPainter/STTN trong lần kiểm tra môi trường local. |
| Mã hóa và phụ đề render | FFmpeg là công cụ xử lý âm thanh, trộn và render. | FFmpeg/libass với Be Vietnam Pro và Noto Sans. Khi cần mã hóa lại H.264, mã chọn NVIDIA NVENC, Intel Quick Sync hoặc AMD AMF theo khả năng máy; `libx264` là đường dự phòng. |

## 3. Nền tảng và vận hành

| Thành phần | Công nghệ và trách nhiệm |
| --- | --- |
| Web | React, TypeScript và Vite; Supabase JS cho phiên đăng nhập; `tus-js-client` cho tải lên có thể tiếp tục. |
| API | Python, FastAPI, Uvicorn và Pydantic. API nhận tác vụ, trả trạng thái, lưu cấu hình và phục vụ phụ đề, audio, bản xem trước và MP4. |
| Đăng nhập và cơ sở dữ liệu | Supabase Auth và PostgreSQL cho hồ sơ, Markets, cấu hình và Glossary. SQLAlchemy async, asyncpg và Alembic cho PostgreSQL. SQLite WAL và aiosqlite lưu trạng thái pipeline trong `data/.nozvi_local.db`. |
| Worker và giám sát | Media worker tách khỏi tiến trình API. Hàng đợi điều phối GPU, CPU nặng, bộ mã hóa phần cứng và mạng. API cung cấp tiến độ qua SSE; `job_runs` ghi trạng thái thực thi và thời gian từng bước (`stage_timings`), gồm SRT, phân tích người nói, dịch, TTS, tách âm nền và render. |
| Tệp và dọn dữ liệu | API và worker dùng chung dữ liệu media. Disk Cleaner theo chính sách lưu giữ và dung lượng cho cache hoặc tệp tạm thuộc phạm vi dọn. Trong môi trường kiểm tra, tính năng này đang bật. |
| Triển khai | Chạy native trên Windows với `setup/bootstrap.ps1`, hoặc Docker Compose với `web-api` và `media-worker`. Máy có NVIDIA và CUDA 12.x dùng `-Extras ocr,onnx-gpu` để thay `onnxruntime` bằng `onnxruntime-gpu==1.26.0`; bản 1.28 trở lên cần CUDA 13. Các sidecar tùy chọn có thể chạy trong môi trường Python riêng. Hướng dẫn VPS trong README dùng Nginx/TLS. |
| Tích hợp ngoài pipeline | Google Drive phục vụ Intake. YouTube Data API v3 phục vụ Channel Research ở chế độ đọc. Pipeline media kết thúc tại MP4 xuất ra. |

## 4. Điểm tra cứu trong mã

- **Cấu hình và triển khai** [README](../README.md), [config.py](../backend/app/core/config.py), [Docker Compose](../docker-compose.yml).
- **Intake và lưu trạng thái** [API TransVoice](../backend/app/modules/pipeline/router.py), [bộ quét dữ liệu local](../backend/app/modules/pipeline/local_data_scanner.py), [SQLite runtime](../backend/app/core/local_db.py).
- **SRT** [worker SRT](../backend/app/worker/stages/srt_stage.py), [tiện ích SRT](../backend/app/shared/srt_utils.py), [ASR providers](../backend/app/modules/asr/asr_provider.py), [hardsub OCR](../backend/app/modules/ocr/ocr_hardsub.py), [dò dải phụ đề](../backend/app/modules/ocr/ocr_roi_detect.py), [kiểm tra CUDA cho ONNX](../backend/app/shared/ort_runtime.py).
- **Dịch và Markets** [mã dịch SRT](../backend/app/modules/translation/srt_translator.py), [chuỗi provider](../backend/app/modules/translation/translation_providers.py), [cấu hình Markets](../backend/app/modules/markets/market_service.py).
- **TTS** [pipeline bản đọc](../backend/app/modules/narration/narration.py), [các engine TTS](../backend/app/modules/tts/tts_engines.py), [QC âm học](../backend/app/modules/tts/tts_qc.py).
- **Render & Vận hành** [video renderer](../backend/app/modules/render/video_renderer.py), [sidecar 3-stem](../scripts/audio_sep3_server.py), [sidecar inpainting](../scripts/inpaint_server.py), [dọn dữ liệu](../backend/app/modules/storage/disk_cleaner.py), [tình trạng runtime](../backend/app/modules/storage/runtime_status.py).
