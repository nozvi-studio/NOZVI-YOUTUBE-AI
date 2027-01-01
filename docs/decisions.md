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
| Trình duyệt chỉ báo sự kiện, app trên máy tự điền mã máy; ghi xong hay không cũng không ai phải chờ | Mã máy không trùng như tên Windows. Theo dõi hỏng thì không được làm hỏng đăng nhập. Đánh đổi: nhật ký có thể thiếu vài lần | `feat/activity-log` |
| Tên gọi của máy chỉ nằm trong Sheet, không lưu trên cloud | Hàm trên Supabase chỉ được đọc phần theo dõi. Đánh đổi: tạo Sheet mới thì phải đặt tên lại, app không hiện tên này | `feat/activity-log` |
| Khóa của hàm được đọc thêm việc đang chạy và lịch sử đăng nhập, không mở cột chi phí và lỗi | Người dùng muốn xem hết trong Sheet (2026-12-30). Đánh đổi: lộ mã của Sheet thì lộ thêm tên video và tên máy | `feat/activity-log` |
| Máy chưa ghép với "Kiểm tra máy" chỉ hỏi Supabase mỗi 30 giây; mỗi lần hỏi chờ tối đa 5 giây, quá giờ thì 30 giây sau mới hỏi lại | Worker phải chờ câu trả lời rồi mới nhận việc tiếp theo, nên mạng treo không được làm đứng hàng đợi. Vừa ghép máy thì hỏi lại ngay. Đánh đổi: khi mạng chập chờn, trạng thái máy cập nhật chậm hơn | `feat/activity-log` |
| Quyền thị trường theo tài khoản: chặn thao tác, không ẩn dữ liệu trên máy, không chặn việc đang chạy | Người dùng chốt 2026-12-29. Mỗi người một máy, nên không cần quy tắc cho video của người khác | `feat/market-access` |
| Quyền là một cột danh sách id trong `profiles`, không phải bảng riêng | Hồ sơ đã được đọc ở mỗi yêu cầu, nên quyền mới có hiệu lực ngay mà không thêm truy vấn. Đánh đổi: id của thị trường đã xóa còn sót trong danh sách, vô hại | `feat/market-access` |
| Hàm của Google Sheet được đọc sự kiện và thêm sự kiện mới, không sửa hay xóa được. Chi phí bị bỏ trước khi gửi sang Sheet, câu báo lỗi thì vẫn hiện như trong app. App không bắt buộc bản `1004_sheet_events` | Hai bên cùng thấy ai bật tắt thị trường. Database chưa nâng cấp thì chỉ thiếu trang Sự kiện, không máy nào bị chặn | `feat/vina-tts` |
| Quản lý tài khoản và quyền bằng Google Sheet, không làm trang quản trị | Người dùng chốt 2026-12-29. Sheet ghi vào Supabase, app chỉ đọc Supabase, nên Google hỏng thì app vẫn chạy | `feat/market-access` |
| Sheet gọi một Edge Function, không giữ khóa toàn quyền | Lộ mã của Sheet chỉ sửa được tài khoản thành viên và quyền, không vào được tài khoản quản trị viên. Migration `1002` chỉ mở cho khóa của hàm những cột nó cần trong `profiles` và `markets` | `feat/market-access` |
| Mật khẩu ban đầu gõ trong Sheet, áp dụng xong thì xóa ô | Người dùng chọn cách này. Đánh đổi: mật khẩu còn trong lịch sử phiên bản của file | `feat/market-access` |
| Nhà cung cấp và prompt dịch: một bản trên cloud cho mọi máy, chỉ quản trị viên được sửa | Người dùng chốt 2026-12-30, thay quyết định 2026-12-24 "mọi thành viên được sửa". Một người sửa thì mọi máy đổi theo | `feat/shared-config-lock` |
| Khóa dịch vụ chỉ đọc từ `.env` của từng máy; cloud không còn cột chứa khóa | Người dùng chốt 2026-12-24. Đánh đổi: đổi khóa phải sửa từng máy. Giữ cột để không cần migration | `feat/shared-markets` |
| Danh sách thị trường, thuật ngữ và thư viện giọng dùng chung cả nhóm; `user_id` chỉ ghi người tạo | Người dùng chốt 2026-12-24 | `feat/shared-markets` |
| Giọng, tốc độ đọc, số ký tự/giây, câu cao trào riêng từng máy, lưu ở `data/.nozvi_machine.json` theo mã thị trường | Người dùng chốt 2026-12-24, thay quyết định "giọng giống nhau giữa các máy" cùng ngày. Đánh đổi: hai máy có thể ra bản dịch và giọng khác nhau. Không dùng cloud để khỏi cần migration | `feat/shared-markets` |
| `with_machine_settings` trả về bản sao, không sửa đối tượng `Market` | Sửa thẳng thì lần commit kế tiếp sẽ ghi số của một máy lên cloud | `feat/shared-markets` |
| Đã chọn giọng mà thiếu file thì dừng, không tự đổi giọng | Nghe nhầm giọng sau khi render tốn thời gian hơn một thông báo lỗi | `feat/shared-markets` |
| Mỗi mã thị trường có một bản chuẩn: bản đang bật, rồi bản sửa gần nhất. Bộ quét chuyển video, bản đọc, file âm thanh và lượt render sang bản đó cùng lúc, và chờ nếu mã đó còn việc đang chạy | Bản trùng của nhiều tài khoản vẫn nằm trên cloud. Xóa đi sẽ mất lời đọc đã sửa tay | `feat/shared-markets` |
| Chỉ quản trị viên được thêm, xóa, bật và tắt thị trường | Người dùng chốt 2026-12-29, thay quy tắc "mọi thành viên thêm và sửa thị trường". Xóa hoặc tắt một thị trường ảnh hưởng cả nhóm | `feat/market-access` |
| Mã, tên, ngôn ngữ đích, ghi chú dịch và toàn bộ bảng thuật ngữ chỉ quản trị viên sửa. Thành viên chỉ chỉnh cách đọc của thị trường được cấp: giọng, tốc độ, hệ số độ dài, câu cao trào | Người dùng chốt 2026-12-30. Phần bị khóa dùng chung cả nhóm, phần còn lại lưu riêng từng máy nên không ảnh hưởng người khác. Đánh đổi: gặp tên nhân vật mới, thành viên phải nhờ quản trị viên | `feat/shared-config-lock` |
| Chọn giọng thư viện thì lưu đường dẫn thư viện, không chép file vào `data/` | Không nhân đôi file, và giọng luôn khớp bản đang có trong thư viện | `feat/shared-markets` |
| Dựng project Supabase mới với một migration gốc, thay vì dọn project cũ | Người dùng chốt 2026-12-24. Bỏ được 7 bảng và các cột chết một lần, project cũ còn nguyên để quay lui. Đổi lại mọi máy phải đổi `.env` cùng đợt và đăng nhập lại | `feat/new-supabase` |
| Chép tài khoản bằng SQL, giữ nguyên mã và mật khẩu đã băm | Mã tài khoản là một phần của khóa mã hóa token Drive và nằm trong SQLite của từng máy. Tạo lại tài khoản thì mất cả hai | `feat/new-supabase` |
| Mỗi mã thị trường một dòng, mã của các bản trùng nằm trong `previous_ids` | Database tự chặn trùng, không cần quy tắc chọn bản. Video cũ trên máy vẫn nối được dù máy đó chuyển muộn | `feat/new-supabase` |
| Xóa tài khoản không xóa thị trường, thuật ngữ, chi phí (khóa ngoại `RESTRICT`) | Dữ liệu dùng chung không được mất theo một người. Người nghỉ thì tắt tài khoản | `feat/new-supabase` |
| App dừng khi gặp cơ sở dữ liệu cũ, nhưng nhận mọi phiên bản sau `1001_baseline` | Chạy nhầm project cũ sẽ lẫn dữ liệu. Chặn cả phiên bản mới hơn thì mỗi migration sau này làm dừng mọi máy chưa cập nhật | `feat/new-supabase` |
| Máy được nhận theo mã trong `data/`, không theo tài khoản | Một người dùng nhiều máy, nhiều người chung một máy đều đúng | `feat/new-supabase` |
| Các tài khoản dùng chung một máy thấy video của nhau | Người dùng chốt 2026-12-24: nội bộ, mỗi người một tài khoản nhưng có thể chung máy | `docs/prd` |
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
| Mỗi video hoặc file SRT một bảng nhân vật, AI tự lập, không có bộ phim, không chờ duyệt | Người dùng chốt 2026-12-30, thay bản dùng chung theo bộ phim (commit `264c770`): không phải thao tác gì thêm. Đánh đổi: hai tập của cùng một phim có thể ra tên khác nhau | `feat/film-characters` |
| File CSV cạnh bản dịch là bản chính của bảng nhân vật, đọc lại khi phụ đề gốc mới hơn file này | Sửa được bằng Excel mà không cần thêm giao diện. Dịch lại không tốn thêm tiền đọc. AI chỉ thêm dòng, không sửa dòng đã có. File hỏng thì báo lỗi, không ghi đè | `feat/film-characters` |
| Trước khi đọc để sửa trạng thái dịch của một video thì giữ quyền ghi SQLite (`local_db.begin_write`) | Trạng thái mọi thị trường nằm chung một cột. Hai nơi cùng đọc rồi cùng ghi thì xóa mất của nhau. Đánh đổi: các lần ghi xếp hàng, mỗi lần vài mili giây | `feat/film-characters` |
| Bỏ chú thích trong ngoặc, nốt nhạc và dấu kéo dài `ー` trước khi đọc | Không phải lời nói. Với giọng nhân bản, OmniVoice trả 0 byte cho các dòng này và cả video bị dừng | `fix/narration-empty-audio` |
| Nhà cung cấp giọng đọc lưu trên từng máy, không theo thị trường | Người dùng muốn chọn một lần rồi giữ nguyên. Máy có card mạnh và máy không có card cần lựa chọn khác nhau. Đổi lại, hai máy có thể ra giọng khác nhau cho cùng video | `feat/vina-tts` |
| Thêm vina-tts bằng giọng có sẵn; Philippines, Thái Lan, Việt Nam vẫn dùng OmniVoice | Model không có tiếng Philippines, Thái, và không nhân bản được giọng cho ngôn ngữ nước ngoài. Người dùng đã nghe 5 mẫu và đồng ý | `feat/vina-tts` |
| Setup tự biên dịch vina-tts từ đúng một commit, kiểm mã SHA-256 của model | Cố định đúng bản đã thử. Đổi lại lần cài đầu lâu hơn khoảng 5 phút; Rust chỉ tải tạm rồi xóa | `feat/vina-tts` |
| Câu không có âm thanh sau khi thử lại thì để im lặng và gắn cảnh báo, không dừng cả video | Seed cố định theo giọng nên thử lại vẫn lỗi y nguyên. Một câu không được làm hỏng cả nghìn câu | `fix/narration-empty-audio` |
| Báo cáo cảnh báo giọng đọc được giữ lại khi dọn bộ nhớ đệm sau khi render | Trước đây bị xóa cùng bộ nhớ đệm nên màn hình duyệt không thấy cảnh báo nào | `fix/narration-empty-audio` |
| Không nạp được giọng mẫu thì dừng tạo giọng, máy chủ đang khởi động thì chờ tối đa 180 giây | Trước đây lỗi bị bỏ qua: video 5.168 câu được đọc bằng giọng ngẫu nhiên, 2.249 câu bị kiểm tra chất lượng đánh dấu và tạo lại từng câu, chậm gấp nhiều lần | `fix/omnivoice-voice-ready` |
| Thêm số phiên bản vào khóa bộ nhớ đệm từng câu (`v2`) | Bỏ âm thanh có thể đã tạo bằng giọng sai ở bản cũ. Video đang dở phải tạo giọng lại một lần | `fix/omnivoice-voice-ready` |
| File giọng đọc MP3 nén 128 kbps, không để mặc định của FFmpeg | Mặc định là 32 kbps với tiếng mono 24 kHz. Render nén tiếp sang AAC nên cả video bị rè (người dùng nghe so sánh xác nhận). 128 kbps không chậm hơn (6,7 s so với 7,0 s cho 88 phút), file lớn gấp 4 (85 MB). Chưa lưu bản không nén cho render vì 128 kbps đã nghe sạch | `fix/narration-mp3-bitrate` |
| OmniVoice gộp các dòng liền nhau cùng nhân vật và cùng giọng (cách tối đa 0,6 giây, câu tối đa 8 giây) thành một câu khi tạo giọng | Phụ đề cắt một câu nói thành nhiều dòng 0,8 giây nên mỗi dòng bị tăng tốc 3-4 lần và ngữ điệu gãy. TT142422: dòng cần nhanh hơn 1,5 lần từ 13% xuống 5,4%. Điều kiện cùng nhân vật giữ lượt thoại khi hai nhân vật dùng chung giọng (không có thì 2,8% nhưng gộp lời của hai người) | `feat/natural-pacing` |
| Không siết ngân sách ký tự khi dịch | Thử ngưỡng 10%: không giảm dòng đọc dồn ở các đoạn khó, bản dịch đổi tên riêng và cắt ý | `feat/natural-pacing` |
| Bỏ ô tải giọng mẫu cao trào trên trang Thị trường | Người dùng xác nhận không cần. Câu cao trào của OmniVoice dùng giọng mẫu thường, to hơn theo mức tăng âm lượng. Giọng mẫu cao trào đã lưu trước đây vẫn được dùng nếu có | `feat/market-form-redesign` |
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
| Chế độ phần cứng lưu trên từng máy (`data/.nozvi_machine.json`), không lưu trên cloud | Hai máy chung tài khoản cần chế độ khác nhau. Cột `profiles.hardware_mode` để lại lúc đó, sau xóa bằng migration `0029` (`feat/supabase-drop-dead-tables`) | `feat/hardware-modes-local` |
| Chế độ giới hạn card đồ họa bằng cách cho làn GPU nghỉ theo tỷ lệ thời gian vừa dùng (0 / 0,25 / 1,0) | Một chỗ chung cho OCR, Whisper, tạo giọng, tách âm. Lô lớn làm mỗi lượt dài nên ở Cân bằng ứng dụng khác có thể thấy giật rồi mượt xen kẽ; người dùng chọn giữ cỡ lô theo `.env` cho Tối đa và Cân bằng, Nhẹ tối đa 6 | `feat/hardware-modes-local` |
| Setup tải sẵn model OmniVoice vào `models/omnivoice`, ghim phiên bản `3fc979d` và kiểm SHA-256 | Máy mới không có model, server dừng ngay khi mở app. Tải khi dùng lần đầu thì dễ lỗi mạng và có thể nhận bản khác bản đã thử | `fix/setup-model-download` |
| `OMNIVOICE_MODEL_ID` dạng đường dẫn cục bộ mà không có thì server báo lỗi rõ, không coi là tên kho | Trước đây chuỗi `./models/omnivoice` bị gửi lên HuggingFace như tên kho, báo lỗi không liên quan | `fix/setup-model-download` |
| Tách 3 lớp thiếu AI gỡ lời thoại thì sidecar từ chối (`ai_unavailable`), render dùng cách 2 lớp | Bộ lọc không gỡ được lời thoại gốc, giọng cũ lẫn vào giọng lồng tiếng. Cách 2 lớp vẫn gỡ được | `fix/sep3-long-video` |
| Tách nhạc với tiếng động bằng bộ lọc hài âm / xung, không dùng model | Không có model sẵn nào tách thoại, nhạc, tiếng động. Demucs chỉ tách trống, bass, giọng, phần còn lại | `fix/sep3-long-video` |
| Sidecar tách theo đoạn 300 giây, chồng 2 giây, ghép crossfade | Cả bài trong RAM cần khoảng 0,56 GB mỗi phút. Đoạn 600 giây vẫn cấp phát 10,5 GB, đoạn 300 giây còn 7,9 GB | `fix/sep3-long-video` |
| Tách chạy thành việc nền, chỉ dừng khi quá `AUDIO_SEP3_TIMEOUT_SECONDS` không có tiến độ | Video 88 phút cần khoảng 1 giờ. Giới hạn tổng thời gian làm app bỏ cuộc trong khi sidecar vẫn chiếm GPU | `fix/sep3-long-video` |
| Tách 3 lớp dùng môi trường riêng `.venv-gpu-audio`, ghim PyTorch 2.11 cu128 và torchvision 0.26 | Cài không ghim thì pip thay PyTorch GPU bằng bản CPU. Gộp vào môi trường chính dễ làm hỏng OmniVoice | `fix/sep3-long-video` |
| Giữ `onnxruntime-gpu==1.26.0` | Từ 1.28 cần CUDA 13 | `refactor-modular` |
| Kiểm tra CUDA bằng `cuda_ready()`, không dùng `get_available_providers()` | Hàm có sẵn báo có CUDA ngay cả khi thực tế chạy bằng CPU | `refactor-modular` |
| Tách 2 lớp chạy model hai lần (tín hiệu thuận và đảo) rồi trừ nhau | MDX tự thêm một lớp rè nhỏ vào nhạc nền, ồn hơn cả video gốc ở lúc yên (người dùng nghe từng lớp xác nhận). Phần rè không đổi dấu theo tín hiệu nên tự triệt tiêu. Trên RTX 5060 Ti, video 2 giờ tách khoảng 8,4 phút thay vì 5,9 phút. RoFormer sạch hơn nữa nhưng mất hơn 1 giờ | `fix/audio-crackle` |
| MDX chạy batch 1 | Cùng tốc độ, VRAM 2,8 GB thay vì 9,2 GB | `refactor-modular` |
| Chia lượt GPU theo ưu tiên, OCR nhường sau mỗi 60 giây | Lượt 10 giây làm OCR chậm gấp đôi | `refactor-modular` |
| Thứ tự khóa khi tách nhạc: `_gate`, lượt GPU, rồi khóa file | Lấy lượt GPU trước sẽ bị kẹt vĩnh viễn | `refactor-modular` |
| Model nặng chạy ở sidecar riêng | Worker chính không cần PyTorch, sidecar lỗi vẫn có đường dự phòng | `feat-phase2-backend` |
| Chọn bộ mã hóa bằng đo thực tế trên từng máy | Phần cứng có tên mạnh hơn chưa chắc nhanh hơn | `feat-bundled-ffmpeg-render-check` |
| Che chữ gốc trước khi đổi tỉ lệ khung hình | Làm ngược lại sẽ che nhầm vào viền đen | `feat-phase2-backend` |
| Hạ nhạc theo tiếng của file giọng, không theo giờ phụ đề. Mặc định tắt | Câu đọc xong sớm thì nhạc lên lại ngay, không phải tạo file điều khiển âm lượng cho phim vài nghìn câu. Đổi lại mức hạ chỉ gần đúng: đặt 30% thì còn 31-39% tùy giọng to hay nhỏ | `feat/music-ducking` |
| Khi cắt khung, phụ đề đi theo phần khung che còn thấy. Khi thêm viền hoặc nền mờ thì giữ vị trí cũ | Cắt 16:9 thành 21:9 mất 12% ở đáy nên phụ đề lệch lên trên dải mờ. Khi thêm viền, khung che trên hình thu nhỏ có thể quá thấp cho chữ, còn viền vẫn đủ chỗ | `feat/aspect-ratios` |
| Khung che theo vùng phụ đề OCR của từng video (vùng khoanh, rồi vùng tự dò), Cài đặt chỉ là dự phòng | Khung cố định 14% / 6% để lộ phụ đề nằm cao hơn, dù OCR đã biết vị trí | `fix/mask-follows-ocr-band` |
| Vùng tự dò lưu trong cột JSON `ocr_config` (khóa `detectedBand`), không thêm cột | Không cần migration trên Supabase dùng chung. Khóa này không được tính là vùng người dùng chọn | `fix/mask-follows-ocr-band` |
| Khung che theo vùng tự dò bỏ 4,5% trong 5% lề của bước dò | Lề 5% để OCR không cắt chữ. Dùng nguyên cho khung che thì dải mờ dày gấp khoảng 3 lần chữ | `fix/mask-follows-ocr-band` |
| Nhiều vùng khoanh thì che vùng thấp nhất | Che gộp các vùng sẽ làm mờ gần hết khung hình | `fix/mask-follows-ocr-band` |
| Chữ đơn chỉ thấy ở một khung hình thì đọc lại khung sát bên, không dựa vào điểm tin cậy | Điểm của chữ thật (từ 0,99) và hoa văn đọc nhầm (0,94) quá sát nhau. Đọc lại tách đúng 13/13 trường hợp, tốn khoảng 0,2 giây mỗi khung | `fix/single-char-subtitles` |
| Bỏ dòng chỉ có một chữ cái Latin khi phụ đề gốc là chữ Trung, Nhật, Hàn | Cúc áo, chữ in trên chăn bị đọc thành "O", "H" và đứng yên nhiều khung nên đọc lại không loại được. Đổi lại, lời thoại thật chỉ có một chữ cái cũng bị bỏ | `fix/latin-letter-noise` |
| File SRT dịch riêng có bảng của mình (`srt_jobs`), không ghi vào `dub_tasks` | Ghi chung thì ít file hơn, nhưng quét thư mục, danh sách 4 bước, xóa video và worker đều phải nhớ loại trừ. Lõi dịch vẫn dùng chung | `feat/srt-translate` |
| File SRT dịch riêng nằm ở `data/_SRT/<tên>/`, video vẫn ở `data/<tên>/` | Để chung thì trùng tên `<tên>.<MARKET>.srt` với bản dịch của pipeline và mất theo khi xóa video. Không dời video vì mọi bước đều đọc chỗ cũ | `feat/srt-folder` |
| Model chép lại phần đầu của câu gốc trước mỗi bản dịch, app so từng câu | Số thứ tự không đủ tin: model gộp câu nhưng vẫn đếm tiếp. Đổi lại tốn thêm khoảng 15% chi phí dịch | `fix/translation-line-shift` |
| Không tự tắt che khi nghi video không có phụ đề gốc | Quên che làm lộ chữ gốc, người xem thấy ngay. Người dùng tắt tay ở bước 4 | `fix/mask-follows-ocr-band` |
| Bảng và cột chết trên Supabase được xóa hẳn, sao lưu JSON ra `backups/` ngoài git, thay vì dời sang schema `archive` | Dữ liệu bị xóa nhỏ và không còn giá trị dùng; dời sang schema khác thì rác vẫn nằm trên cloud. Quay lui chỉ dựng lại cấu trúc rỗng | `feat/supabase-drop-dead-tables` |
