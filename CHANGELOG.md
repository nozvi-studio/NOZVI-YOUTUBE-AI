# Changelog

Tiến độ theo từng nhánh, mới nhất ở trên. Mỗi nhánh một mục, cập nhật ngay trong nhánh đó.

Trạng thái: `Đang làm`, `Chờ merge`, `Đã merge vào dev`, `Đã lên main`, `Đã hủy`.

Mẫu:

```markdown
## <tên-nhánh>
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** YYYY-MM-DD
- **Mục tiêu:** một câu dễ hiểu
- **Đã xong:** ...
- **Còn lại:** ...
- **Phạm vi:** số file, phần bị ảnh hưởng, có migration không
- **Kiểm tra:** test phần bị ảnh hưởng và kết quả. Khi merge thì ghi thêm kết quả test toàn bộ
```

---

## feat/film-characters
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-30
- **Mục tiêu:** tên nhân vật và cách xưng hô giống nhau trong cả video hoặc cả file SRT.
- **Đã xong:**
  - Trước khi dịch, AI đọc cả phụ đề và lập bảng nhân vật cho từng thị trường, rồi dịch theo bảng. Áp dụng cho video trong TransVoice và trang Dịch SRT, không cần chọn hay duyệt gì.
  - Bảng là file `<tên>.<mã thị trường>.csv` nằm cạnh bản dịch. Sửa bằng Excel rồi bấm "Dịch lại" là áp dụng, không tốn thêm tiền đọc.
  - Tách lại phụ đề thì lần dịch sau chỉ thêm tên mới, không sửa dòng đã có.
  - Không đọc hoặc lưu được bảng thì vẫn dịch, và ghi vào Nhật ký.
  - Đổi tên video khi một file của nó đang mở thì báo đóng file, không còn báo lỗi chung chung.
  - Sửa lỗi: ô lọc thị trường ở 4 bước TransVoice và ô chọn thị trường trong cửa sổ Giọng đọc hiện cả thị trường chưa được cấp.
  - Sửa lỗi có từ trước: một video dịch nhiều thị trường cùng lúc có thể mất trạng thái của một thị trường, vì hai lần ghi đè lên nhau.
- **Đã bỏ trong nhánh:** bảng dùng chung theo bộ phim, có duyệt (commit `264c770`), theo yêu cầu người dùng ngày 2026-12-30.
- **Còn lại:** thử với AI thật (tốn tiền API). Dán lại `market_access_sheet.gs` để trang Sự kiện hiện đúng tên của loại "Không đọc được nhân vật".
- **Phạm vi:** bước 2 của video và trang Dịch SRT. Không có migration, không đổi API.
- **Kiểm tra:** 289 test backend (`translation`, `pipeline`, `contracts`, `worker`), 11 test frontend, `lint-imports` và build đạt. Bản có bộ phim đã qua một lượt review độc lập, bản hiện tại chưa. Trước khi merge, chạy trên bản đã gộp với `dev` ngày 2027-01-01: 1004 test backend, 175 test frontend, `lint-imports`, build và 9 E2E đạt.

## feat/music-ducking
- **Trạng thái:** Đã merge vào dev | **Từ:** feat/aspect-ratios | **Ngày:** 2027-01-01
- **Mục tiêu:** nhạc nền tự nhỏ đi khi nhân vật nói để dễ nghe lời lồng.
- **Đã xong:** ô bật tắt và thanh kéo "Nhạc nền lúc nhân vật nói" trong Cài đặt, mục Âm thanh. Áp dụng khi render và xem trước nhanh. Mặc định tắt, bật lần đầu là 30%. Ở bước 4, mỗi ô chọn riêng của video có tên đứng trước (Che chữ, Tách âm, Khung hình, Phần thừa). Nút "Xóa" ở cả 4 bước không còn bị cắt ở mép phải, kể cả cửa sổ rộng 1280.
- **Còn lại:** người dùng nghe thử với phim thật.
- **Phạm vi:** 16 file, cộng tài liệu. Trộn âm ở bước render, mục Âm thanh trong Cài đặt, độ rộng cột của danh sách video ở 4 bước. API thêm trường `musicDuckGain`, không có migration.
- **Kiểm tra:** 134 test render, 32 test hợp đồng API, các test frontend liên quan, E2E duyệt giọng, build, `lint-imports` đạt. Xem bằng ảnh chụp với dữ liệu giả ở 1280 và 1440. Trước khi merge: 965 test backend, 175 test frontend, `lint-imports`, build và 9 E2E đạt.

## feat/aspect-ratios
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2027-01-01
- **Mục tiêu:** chọn được nhiều tỷ lệ khung hình hơn khi xuất video.
- **Đã xong:**
  - Thêm 16:9, 4:3, 1:1, 4:5 và 21:9, bên cạnh 9:16 và 3:4 đã có. Chọn trong Cài đặt hoặc riêng từng video ở bước 4.
  - Kiểu "Cắt bớt" đặt phụ đề vào đúng dải che còn thấy. Video 9:16 xuất ra 3:4 kiểu này cũng đổi vị trí chữ.
- **Còn lại:** người dùng chạy thử với video thật, nhất là 21:9 trên máy có card NVIDIA. Cạnh ngắn cố định 1080, chưa chọn được kích thước khác.
- **Phạm vi:** 11 file, cộng tài liệu. Bước render, Cài đặt, hàng đợi bước 4. API nhận thêm 5 giá trị, không có migration.
- **Kiểm tra:** 148 test render và phần liên quan, 32 test hợp đồng API, 17 test frontend liên quan, build, `lint-imports` đạt. Dựng thử khung 21:9 và 3:4, chữ nằm trong dải mờ. Mã hóa 2520x1080 đạt bằng Intel Quick Sync và CPU; NVIDIA và AMD chưa thử được vì máy không có. Kết quả test toàn bộ: xem `feat/music-ducking`, merge cùng lúc.

## feat/vina-tts
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-31
- **Mục tiêu:** lồng tiếng nhiều ngôn ngữ bằng vina-tts, chạy ngay trên máy, không cần card đồ họa và không mất phí.
- **Đã xong:**
  - Chọn nhà cung cấp giọng đọc ở bước 3 hoặc trong Cài đặt, bấm Lưu thì máy đó giữ lựa chọn. Máy khác không bị đổi theo.
  - vina-tts đọc 10 ngôn ngữ: Anh, Hàn, Nhật, Indonesia, Tây Ban Nha, Pháp, Ả Rập, Hindi, Nga, Thổ Nhĩ Kỳ. Philippines, Thái Lan và Việt Nam tự dùng OmniVoice.
  - Trang Thị trường có danh sách 5 giọng nữ và 5 giọng nam để chọn và nghe thử.
  - `setup-nozvi.bat` tự cài phần còn thiếu, `start-nozvi.bat` tự mở vina-tts cùng app.
  - Trang Nhật ký ghi ai thêm, bật, tắt, xóa hoặc sửa mã, tên, ngôn ngữ, ghi chú dịch của thị trường, có bộ lọc "Thị trường".
  - Google Sheet có trang "Sự kiện" giống Nhật ký của app. Bật tắt thị trường trong Sheet cũng được ghi vào Nhật ký của app. Chi phí không được đưa sang Sheet.
  - Bỏ ô "Kích hoạt" bị trùng với nút "Tạm tắt" khi sửa thị trường. Ô này chỉ còn khi thêm mới.
- **Còn lại:** chạy trọn `setup-nozvi.bat` và làm thử một video trên máy chạy app thật. Dán lại `index.ts` và `market_access_sheet.gs`, thử trang Sự kiện trên Sheet thật (database chung đã nâng cấp lên `1004_sheet_events` ngày 2026-12-31). Cập nhật code trên các máy.
- **Phạm vi:** 38 file code và cài đặt (9 file mới). Có migration `1004_sheet_events`: chỉ thêm quyền cho hàm của Google Sheet, không đổi bảng hay dữ liệu. Ảnh hưởng bước Giọng đọc, Thị trường, Cài đặt, cài đặt máy và khởi động app. Cách tạo giọng bằng OmniVoice và Gemini giữ nguyên.
- **Kiểm tra:** 311 test backend (`narration`, `tts`, `markets`, `contracts`, `shared`), 12 test frontend liên quan (159 test frontend đạt trước khi sửa lỗi review), `lint-imports` và build đạt. Đã tạo giọng thật từ SRT tiếng Hàn 5 câu bằng server mở theo lệnh của `start-nozvi.bat`. Đã xem bước 3, Cài đặt và Thị trường trên trình duyệt với API giả lập. Review độc lập: 5 lỗi quan trọng, 7 lỗi nhỏ. Đã sửa 5 lỗi quan trọng (cài vina-tts lỗi làm dừng cả bộ cài, đọc nhầm ngôn ngữ có tên gần giống, máy vẫn dùng Gemini sau khi cả nhóm đã tắt, nhiều video cùng lúc làm server quá tải, vina-tts lọt vào cấu hình chung) và 6 lỗi nhỏ; 1 lỗi nhỏ ghi trong STATUS. Phần nhật ký thị trường làm sau review: thêm 3 test, sửa 1 test, 122 test backend của `markets`, `contracts`, nhật ký và phân quyền đạt, build đạt. Phần sự kiện trong Google Sheet: thêm 9 test, 67 test của Sheet, hàm Supabase và câu chữ giao diện, 51 test backend (`contracts`, phiên bản database) đạt; chưa chạy trên Sheet và Supabase thật. Khi merge: 923 test backend, 169 test frontend, `lint-imports`, build và 9 test E2E đạt. Lượt E2E đầu có 1 test lỗi (`phase3MockBoundary`, hết 5 giây chờ trang tải lại sau khi kết nối Drive); chạy lại riêng 5 lần và chạy lại cả bộ đều đạt, chưa rõ nguyên nhân.

## feat/shared-config-lock
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-30
- **Mục tiêu:** thành viên không sửa nhầm cấu hình của cả nhóm, vẫn tự chỉnh được giọng và tốc độ đọc.
- **Đã xong:**
  - Chỉ quản trị viên sửa được nhà cung cấp, prompt dịch, bảng thuật ngữ, và mã, tên, ngôn ngữ đích, ghi chú dịch của thị trường.
  - Thành viên vẫn chỉnh giọng, lời thoại mẫu, tốc độ, hệ số độ dài và câu cao trào của thị trường được cấp.
  - Sửa lỗi có từ trước: chọn giọng thư viện xong thì không lưu được thị trường, vì ô hệ số độ dài không nhận số lẻ như 10,8.
  - Trang Thị trường với thành viên: không hiện khung cấu hình chung, bảng thuật ngữ chỉ để xem, các ô bị khóa mờ đi.
- **Còn lại:** cập nhật code trên các máy. Chưa thử trên máy chạy app thật.
- **Phạm vi:** 5 file code, 2 file test. Không có migration, không đổi Google Sheet và hàm Supabase. Ảnh hưởng trang Thị trường của thành viên.
- **Kiểm tra:** 99 test backend (`markets`, `contracts`, phần thuật ngữ của `integration`), 13 test frontend, `lint-imports` và build đạt. Đã xem trang trên trình duyệt với API giả lập bằng 3 loại tài khoản: quản trị viên, thành viên có và chưa có thị trường. Review độc lập: không có lỗi nghiêm trọng, 1 lỗi quan trọng có từ trước (nêu trên, đã tái hiện rồi sửa), 4 lỗi nhỏ: đã sửa 3, 1 ghi trong STATUS. Lúc merge chạy toàn bộ và đạt: 850 test backend, 154 test frontend, 9 E2E, `lint-imports`, build.

## feat/activity-log
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-30
- **Mục tiêu:** quản trị viên biết tài khoản nào đang đăng nhập trên máy nào, ai đang làm video gì.
- **Đã xong:**
  - App ghi lại lúc bấm đăng nhập, đăng xuất, và lần cuối dùng app trên từng máy. Ghi lỗi hoặc chậm thì bỏ qua, không chặn đăng nhập.
  - Trang Nhật ký có bộ lọc "Đăng nhập". Thành viên chỉ thấy của mình.
  - Google Sheet có thêm 3 trang chỉ để xem: Máy, Công việc, Đăng nhập. Quản trị viên đặt tên gọi cho từng máy ở trang Máy, tên giữ nguyên khi tải lại.
- **Còn lại:** cập nhật code trên các máy. Người dùng báo đã thử thật ngày 2026-12-30.
- **Phạm vi:** 17 file code, 9 file test. Có 1 migration: thêm bảng `user_activity`, cho khóa của hàm đọc một số cột của `user_activity`, `job_runs` và `transvoice_event_logs`. Đã chạy trên database chung ngày 2026-12-30 và kiểm tra lại. Ảnh hưởng đăng nhập, đăng xuất, trang Nhật ký, "Kiểm tra máy" và Google Sheet.
- **Kiểm tra:** test các phần bị ảnh hưởng ở backend (`auth`, `system`, `contracts`, phiên bản database, theo dõi việc) và frontend (đăng nhập, script Sheet, hàm Supabase), E2E đăng nhập, `lint-imports`, build đạt. Review độc lập: 2 lỗi quan trọng, 7 lỗi nhỏ. Đã sửa 2 lỗi quan trọng (tráo tên máy khi sắp xếp; máy nào cũng hỏi Supabase liên tục và chờ khi mạng treo) và 6 lỗi nhỏ, 1 lỗi nhỏ ghi hướng dẫn trong README. 58 test `worker` đạt. Lúc merge chạy toàn bộ: 843 test backend, 154 test frontend, `lint-imports`, build đạt; E2E lần đầu 8/9 vì API giả lập của test chưa có đường dẫn ghi đăng nhập mới, bổ sung xong đạt 9/9.

## feat/market-access
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-30
- **Mục tiêu:** mỗi thành viên chỉ làm được phần việc của thị trường quản trị viên cấp, quản lý bằng một file Google Sheet.
- **Đã xong:**
  - Thành viên chỉ chọn, dịch, duyệt lời đọc, tạo giọng, render, dịch file SRT và sửa được thị trường đã cấp. Xem, nghe, tải và dừng thì không chặn.
  - Video có sẵn thị trường không được cấp: thị trường đó vẫn hiện, bị khóa và không mất khi thành viên đổi danh sách.
  - Chỉ quản trị viên thêm, bật và tắt được thị trường. Thành viên vẫn sửa các cấu hình khác của thị trường được cấp.
  - Trang Thị trường và bảng thuật ngữ: thành viên chỉ thấy thị trường được cấp và đang bật, quản trị viên thấy hết.
  - Thị trường đang tắt thì app báo đúng lý do, không báo nhầm là chưa được cấp quyền.
  - Google Sheet có 4 trang: Tài khoản, Phân quyền, Thị trường, Nhật ký. Thêm tài khoản trong Sheet thì tài khoản đăng nhập được tạo luôn.
  - Máy cập nhật code trước khi database được nâng cấp thì app không mở và báo rõ lý do.
- **Còn lại:**
  - Cập nhật code trên các máy. Máy chưa cập nhật vẫn chạy bình thường, nhưng chưa bị chặn quyền.
  - Sheet và hàm đã cài, người dùng đã thử trên Supabase thật: tạo tài khoản, cấp thị trường, tắt thị trường, đăng nhập.
- **Phạm vi:** 36 file code, 8 file test. Có 1 migration: thêm một cột, cho khóa `service_role` dùng một số cột của `profiles` và `markets`. Đã chạy trên database chung ngày 2026-12-29 và kiểm tra lại: 2 thành viên có đủ 13 thị trường. Ảnh hưởng 4 bước, Dịch SRT, Thị trường, Cài đặt.
- **Kiểm tra:** 732 test backend (mọi phần trừ `asr`, `ocr`, `research`, `system`, `tts`), 136 test frontend (gồm script Sheet và hàm Supabase), `lint-imports` và build đạt. Review độc lập tìm ra 3 lỗi quan trọng (nâng cấp database có thể treo cả nhóm, Sheet mất khóa sau hộp thoại xác nhận, mất ô vừa gõ lúc đang lưu) và 7 lỗi nhỏ: đã sửa 3 lỗi quan trọng và 5 lỗi nhỏ kèm test, 2 lỗi còn lại ghi trong STATUS. Kiểm tra database thật trước khi nâng cấp tìm thêm 1 lỗi: khóa của hàm Supabase chưa có quyền trên `profiles` và `markets`, đã sửa trong migration. Các số trên là lần chạy sau khi sửa hết. 3 test không chạy được trên máy này vì thiếu font và OpenCV của phần xóa chữ, code trước nhánh này cũng vậy. Lúc merge chạy toàn bộ và đạt: 825 test backend, 136 test frontend, 9 E2E, `lint-imports`, build. Kèm sửa một test dịch SRT lúc đạt lúc không: test chờ quá ngắn trên Windows, app không lỗi.

## feat/srt-folder
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-28
- **Mục tiêu:** tìm được file SRT đã dịch ngay trong folder `data`.
- **Đã xong:**
  - File SRT dịch riêng nằm ở `data/_SRT/<tên>/`, tên file đầy đủ như `TT012410.KR.srt`. Trùng tên thì thêm " (2)", không ghi đè.
  - File của bản trước trong folder ẩn `.srt-jobs` tự chuyển sang chỗ mới khi mở app.
  - Nút "Xóa" chỉ xóa file của app, giữ file người dùng tự để thêm trong folder. File đang mở ở chương trình khác thì giữ nguyên và báo tên.
  - Phần quét video luôn bỏ qua `_SRT`.
  - Trang Dịch SRT: nút dịch luôn hiện. File đã xong thì là "Dịch lại", dịch lại các thị trường đang tick.
- **Còn lại:** folder video giữ nguyên chỗ cũ, theo lựa chọn của người dùng.
- **Phạm vi:** 8 file code, 3 file test. Thêm 1 cột trên máy, không có migration.
- **Kiểm tra:** 400 test backend (`translation`, `pipeline`, `core`, `contracts`, `integration`, `shared`, `worker`, `system`), 93 test frontend, `lint-imports` và build đạt. Đã chuyển thử trên bản sao dữ liệu thật, nội dung file giữ nguyên. Lúc merge chạy toàn bộ và đạt: 776 test backend, 93 test frontend, 9 E2E, `lint-imports`, build.

## fix/translation-line-shift
- **Trạng thái:** Đã merge vào dev | **Từ:** feat/srt-translate | **Ngày:** 2026-12-28
- **Mục tiêu:** mỗi dòng dịch luôn nằm đúng dòng gốc của nó.
- **Nguyên nhân:** model gộp hai câu ngắn nhưng vẫn đếm tiếp, các câu sau bị đẩy lên một dòng. App dịch bù đúng câu cuối bị thiếu nên đoạn lệch ở giữa bị che mất.
- **Đã xong:**
  - Model phải chép lại đầu câu gốc trước mỗi bản dịch. App chỉ nhận câu khớp cả số thứ tự và phần chép lại; câu không khớp được dịch lại theo nhóm 10 câu, rồi từng câu.
  - Bản dịch còn chữ Hán (khi ngôn ngữ đích không dùng) cũng được dịch lại.
  - Bước rút gọn câu dài được kiểm tra như vậy.
- **Đo với dịch vụ thật** (6 lượt 50 câu, tiếng Hàn và Việt): bản cũ lệch ở 3/6 lượt, bản mới không lệch câu nào trong 4 lần chạy. Chi phí tăng khoảng 15%, mỗi lượt chậm thêm khoảng 2-3 giây.
- **Còn lại:**
  - Bản đã dịch trước đây không tự sửa: TT012410, TT142422 và video cũ cần dịch lại nếu bị lệch.
  - Video đang dịch dở lúc cập nhật sẽ dịch lại từ đầu.
  - Bấm dừng khi app đang dịch lại các câu sai chỗ thì mất phần đã dịch của lượt 50 câu đó.
  - File phụ đề bị trùng số thứ tự: trang Dịch SRT đã tự đánh số lại, bước dịch của pipeline thì chưa.
- **Phạm vi:** 5 file code ở `modules/translation`, 2 file test. Ảnh hưởng bước dịch của pipeline, trang Dịch SRT và phần rút gọn câu ở bước giọng đọc.
- **Kiểm tra:** lúc merge chạy toàn bộ và đạt: 769 test backend, 93 test frontend, 9 E2E, `lint-imports`, build. Đã đo với dịch vụ thật như trên. Review độc lập tìm ra 3 lỗi quan trọng (câu bị gộp vẫn được nhận, gọi lại quá nhiều khi model chép hơi khác, câu trả lời lạ làm hỏng lần dịch) và 5 lỗi nhỏ: đã sửa 3 lỗi quan trọng và 3 lỗi nhỏ kèm test.

## feat/srt-translate
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-28
- **Mục tiêu:** dịch file SRT có sẵn sang nhiều thị trường mà không cần video.
- **Đã xong:**
  - Trang "Dịch SRT" (`/translate-srt`): thả file vào là lên danh sách ngay (tên, số câu, thị trường, trạng thái, tiến độ), chọn thị trường riêng cho từng file rồi bấm "Dịch", thanh tiến độ từng thị trường, tìm, lọc, dừng, dịch lại, xem câu gốc cạnh bản dịch, tải về, xóa.
  - Bảng chi phí dịch dùng chung ở trang này và bước 2 của pipeline: tổng video và SRT, không gồm giọng đọc; hôm nay, 7/14/30 ngày và bảng theo ngày. Trang này có thêm cột chi phí từng file.
  - Nhật ký ghi thêm, bắt đầu, xong, lỗi, dừng, xóa file SRT kèm tên file, có bộ lọc "Dịch file SRT".
  - Dùng chung prompt, thuật ngữ và nhà cung cấp với bước dịch của video. Bước dịch của video giữ nguyên hành vi.
  - Đọc được UTF-8, UTF-16, GBK. Câu trống hoặc thiếu dòng cách không làm mất câu sau. Số thứ tự trong file được đánh lại, nên file trùng số không bị gán nhầm câu.
- **Còn lại:**
  - Lần dịch bị lỗi hoặc bị dừng giữa chừng không được cộng chi phí, giống bước dịch của video.
  - Lỗi bản dịch lệch dòng nằm ở phần dùng chung: đã gặp ở TT142422 và cả bản dịch thật TT012410 trên trang này (ví dụ 20:10-20:32 tiếng Hàn, 38:35-38:42 tiếng Việt). Sửa ở nhánh riêng.
- **Phạm vi:** 33 file code, 7 file test. Thêm 7 API và 2 bảng trên máy, không có migration.
- **Kiểm tra:** 450 test backend (`core`, `contracts`, `integration`, `worker`, `translation`, `tts`, `markets`, `system`, `pipeline`, `narration`), 93 test frontend, `lint-imports` và build đạt. Đã thử trên trình duyệt với thư mục tạm và nhà cung cấp dịch giả. Một lượt review độc lập tìm ra 2 lỗi quan trọng (câu trống nuốt mất câu sau, "Dịch lại" bị bỏ qua khi cloud chậm) và 5 lỗi nhỏ, đều đã sửa kèm test.

## docs/prd-refresh
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** đưa PRD khớp với sản phẩm hiện tại.
- **Đã xong:** sửa mục tiêu và F-25 (giọng, tốc độ đọc riêng từng máy), thêm US-36 (chọn file để xóa), ghi ngoại lệ "Dọn cache" ở US-31, thêm 4 giới hạn về đọc phụ đề và dịch vào mục 8.
- **Còn lại:** không.
- **Phạm vi:** 2 file tài liệu, không đổi code.
- **Kiểm tra:** không cần chạy test.

## fix/latin-letter-noise
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** không đưa hoa văn, cúc áo bị đọc nhầm thành "O", "H" vào phụ đề.
- **Đã xong:** khi quá nửa số dòng là chữ Trung, Nhật hoặc Hàn, app bỏ dòng chỉ có một chữ cái Latin. Chữ số ("3"), từ hai chữ cái trở lên ("OK") và chữ Hán đơn ("爸") vẫn giữ. Video tiếng Anh không bị ảnh hưởng.
- **Còn lại:** chữ Hán đơn bị đọc nhầm (như "福", "店" ở TT012410) chưa lọc được, phải xóa tay. Video đã đọc phụ đề trước đó cần xóa tay hoặc đọc lại.
- **Phạm vi:** 1 file code (`modules/ocr/ocr_hardsub.py`), 1 file test. Không đổi API, không có migration.
- **Kiểm tra:** 109 test backend (`modules/ocr`, `worker`, `test_ocr_tuning_climax_and_speaker_knn.py`) và `lint-imports` đạt. Chạy bộ lọc trên phụ đề thật của TT012410 (chỉ đọc): 2523 còn 2515 dòng, bỏ đúng 8 dòng chữ cái. Lúc merge chạy toàn bộ và đạt: 713 test backend, 87 test frontend, 9 E2E, `lint-imports`, build.

## feat/delete-video-files
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** xóa từng file của video thay vì xóa hết, và dọn cache bằng một nút.
- **Đã xong:**
  - Nút "Xóa" ở 4 bước mở danh sách file trong thư mục video, kèm dung lượng. Chọn file nào xóa file đó. Không chọn hoặc chọn hết thì xóa cả video như trước.
  - Xóa file nào thì bước đó về "chưa làm". Câu giọng đọc đã sửa tay vẫn giữ khi xóa file MP3. Video đang xử lý thì không xóa từng file được. File đang mở ở chương trình khác thì giữ nguyên và báo tên.
  - Xóa cả video cũng tìm đúng thư mục (trước đây tìm theo tên file nên có thể xóa nhầm video khác), và không cho xóa khi đang dịch, tạo giọng hoặc render. Database lưu xong mới xóa file.
  - Cài đặt có nút "Dọn cache": xóa hẳn file tạm và bộ nhớ đệm, bất kể tuổi, trừ mục vừa ghi trong 1 giờ. Chỉ quản trị viên dùng được, và không chạy khi có video đang xử lý.
  - Video đã xóa file gốc vẫn ở trong danh sách, và file đã render không còn bị nhận nhầm là video gốc.
- **Còn lại:**
  - Video đã đổi tên trong app: bản dịch, giọng đọc, render cũ hiện là "File khác", xóa chúng không đưa bước về "chưa làm".
  - Dọn cache chưa báo khi có mục không xóa được.
- **Phạm vi:** `modules/pipeline`, `modules/storage`, `shared/video_activity.py`, 4 bảng ở TransVoice, trang Cài đặt. Thêm 3 API, không có migration.
- **Kiểm tra:** 417 test backend (`pipeline`, `contracts`, `system`, `narration`, `render`, `integration`, `worker`), 16 test frontend, `lint-imports` và build đạt. Đã thử trên trình duyệt với video giả ở thư mục tạm, có cả file đang bị mở. Một lượt review độc lập tìm ra 1 lỗi nghiêm trọng (xóa nhầm file của video khác cùng tên) và 7 lỗi quan trọng, đều đã sửa kèm test. Lúc merge chạy toàn bộ và đạt: 711 test backend, 87 test frontend, 9 E2E, `lint-imports`, build.

## fix/single-char-subtitles
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** không bỏ sót dòng phụ đề gốc chỉ có một chữ (như "爸", "行").
- **Đã xong:** chữ đơn chỉ lọt vào một khung hình không còn bị bỏ ngay. App đọc thêm khung sát bên, thấy lại đúng chữ đó thì giữ. Hoa văn, đồ vật bị đọc nhầm thành chữ vẫn bị bỏ.
- **Còn lại:** video đã đọc phụ đề trước đó phải chạy lại từ bước đọc phụ đề mới có các dòng này.
- **Phạm vi:** 2 file ở `modules/ocr`, 1 file test. API, giao diện và database không đổi.
- **Kiểm tra:** 2 test mới đỏ trước khi sửa, xanh sau. 107 test (`ocr`, `worker`, 1 file integration) và `lint-imports` đạt. Đo trên 9 phút của TT012410: lấy lại 10 dòng, bỏ đúng 3 chữ nhầm, đã xem từng khung hình. Đọc thêm 3,2 giây. Lúc merge chạy toàn bộ và đạt: 660 test backend, 79 test frontend, 9 E2E, `lint-imports`, build. Chưa chạy trọn một video với bản sửa.

## chore/remove-unused
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** bỏ file không còn dùng.
- **Đã xong:** xóa `DriveFolderLinkButton.tsx`, không màn hình nào dùng.
- **Còn lại:** không.
- **Phạm vi:** 1 file giao diện, 1 file test. Không đổi hành vi, không có migration.
- **Kiểm tra:** `authWorkflow.test.js`, `uiCopyGuardrail.test.js` và build đạt. Lúc merge chạy toàn bộ cùng `fix/single-char-subtitles` và đạt.

## feat/new-supabase
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-25
- **Mục tiêu:** chuyển sang một project Supabase mới, gọn và khóa kín, không mất tài khoản và dữ liệu đang dùng.
- **Đã xong:**
  - Một migration gốc tạo 9 bảng, thay 29 migration cũ. Mọi bảng đều đóng với khóa công khai.
  - Mỗi mã thị trường chỉ có một dòng. Video gắn với bản cũ tự nối sang, giữ lời đọc đã sửa và bản render.
  - Một tài khoản dùng được nhiều máy, nhiều tài khoản dùng chung được một máy.
  - App và worker dừng kèm thông báo nếu còn trỏ vào cơ sở dữ liệu cũ.
  - Script `scripts/copy_to_new_supabase.py`: tạo bảng, xem trước, chép trong một giao dịch, so lại, làm trống để chép lại. Project cũ chỉ được đọc.
  - Đã chép dữ liệu và lấy project mới làm bản chính thức. Không cần chép lại, vì project cũ không có thay đổi nào sau khi chép.
- **Còn lại:** đổi `.env` trên các máy khác theo [SETUP.md](SETUP.md); giữ project cũ ít nhất 30 ngày.
- **Phạm vi:** backend `alembic`, `models`, `shared`, `markets`, `pipeline`, `system`, `worker`, `core`, `main.py`; 1 script mới. API và giao diện không đổi.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. Phần bị ảnh hưởng đạt trước review: 539 test backend, `lint-imports`, build. Opus review độc lập: 0 lỗi nghiêm trọng, 4 quan trọng. Đã sửa cả 4 và chạy lại 237 test (`core`, `scripts`, `contracts`, `worker`, `integration`). Mở app thật khi `.env` còn trỏ project cũ: dừng sau 5 giây, báo rõ, không dịch vụ nào chạy. Đã chạy trên project mới thật: tạo bảng, chép, đối chiếu, mở app và đăng nhập. Lúc merge chạy toàn bộ và đạt: 658 test backend, 79 test frontend, 9 E2E, `lint-imports`, build.

## feat/shared-markets
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-24
- **Mục tiêu:** mọi tài khoản dùng chung một bộ thị trường và thuật ngữ; giọng, tốc độ và khóa dịch vụ riêng từng máy.
- **Đã xong:**
  - Thành viên thấy và sửa được mọi thị trường, thuật ngữ. Chỉ quản trị viên được xóa thị trường. Mỗi mã chỉ có một bản đang bật.
  - Video đang gắn với bản thị trường trùng tự chuyển sang bản cả nhóm dùng, giữ nguyên lời đọc đã sửa tay, file âm thanh và kết quả render. Video còn việc đang chạy thì chờ xong mới chuyển.
  - Giọng nam/nữ, tốc độ đọc, số ký tự/giây và câu cao trào của từng thị trường là cài đặt riêng của mỗi máy. Máy chưa chỉnh thì dùng số ban đầu trên cloud và giọng khuyên dùng.
  - Lưu form thị trường chỉ gửi mục đã sửa, nên không ghi đè thay đổi của người khác. Chọn giọng thư viện thì số ký tự/giây trên form cập nhật ngay.
  - Đã chọn giọng mà máy thiếu file thì dừng và báo rõ, kể cả khi file mất lúc video đang chờ, không tự đổi sang giọng khác. Giọng khuyên dùng luôn đi kèm đúng câu mẫu của nó.
  - App chỉ đọc khóa Claude, OpenAI, Gemini, OmniVoice từ `.env`. Bỏ các ô nhập khóa trên trang Thị trường, chỉ còn cho biết đã có khóa hay chưa.
- **Còn lại, cần người dùng khi triển khai:**
  1. Mỗi máy: thêm `OMNIVOICE_API_KEY` vào `.env` nếu máy chủ OmniVoice đặt khóa. Cập nhật code, khởi động lại.
  2. Tắt 4 bản KR, PH cũ trên cloud ngay sau khi cập nhật. Trước lúc đó đừng sửa bản trùng: sửa bản nào thì bản đó thành bản mới nhất và mọi video chuyển theo.
  3. Mở app trên từng máy. Việc chuyển video tự chạy khi mở danh sách.
  4. Không xóa 4 bản cũ trước khi mọi máy đã chuyển xong, nếu không video còn gắn với bản đó sẽ mất liên kết.
  5. Xóa khóa OmniVoice cũ trên cloud.
- **Phạm vi:** backend `markets`, `translation`, `narration`, `render`, `pipeline`, file mới `shared/market_lookup.py` và `shared/market_machine_settings.py`; trang Thị trường ở frontend. API bỏ các trường khóa ở request. Không có migration.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. Phần bị ảnh hưởng đạt: 4 test form thị trường, 349 test backend (`markets`, `pipeline`, `translation`, `narration`, `render`, `shared`, `contracts`, 2 file integration), `lint-imports`, build, `uiCopyGuardrail`. Lúc merge chạy toàn bộ và đạt: 600 test backend, 79 test frontend, 9 E2E, `lint-imports`, build. Chưa thử trên app với dữ liệu cloud thật.

## docs/prd
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-24
- **Mục tiêu:** có một tài liệu mô tả sản phẩm làm gì, cho ai và thế nào là đạt.
- **Đã xong:** `docs/PRD.md` gồm 2 vai người dùng (người làm video, quản trị viên), 35 user story kèm tiêu chí nghiệm thu, 25 chức năng kèm tình trạng, yêu cầu phi chức năng, rủi ro. Thêm liên kết trong README.
- **Còn lại:** chủ sản phẩm xác nhận 2 câu hỏi ở mục 9 của PRD (mức ưu tiên, chỉ số).
- **Phạm vi:** `docs/PRD.md`, `docs/decisions.md` (nơi lưu cấu hình và thị trường, xem video chung máy), `docs/STATUS.md` (chốt dùng nội bộ trên nhiều máy; thêm lỗi xếp hạng ở Nghiên cứu kênh và các giới hạn khi dùng nhiều máy, phát hiện khi đối chiếu), `README.md`, `CHANGELOG.md`. Không đổi code.
- **Kiểm tra:** đã đối chiếu mã user story với mã chức năng và các liên kết. Toàn bộ trước merge (2026-12-24): backend 549 đạt, `lint-imports` đạt, frontend 75 đạt, build đạt, E2E 9 đạt.

## fix/audio-crackle
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-24
- **Mục tiêu:** hết tiếng rè nhẹ và lách tách trong âm thanh video cuối.
- **Đã xong:**
  - Nguồn rè chính là nhạc nền tách 2 lớp (người dùng nghe từng lớp của TT122421 xác nhận). Model chạy thêm một lượt với tín hiệu đảo để rè tự triệt tiêu.
  - Mọi chỗ nối giữa hai đoạn nhạc nền được trộn mượt 20 ms. Trước đây chuyển từ đoạn tách sang đoạn không tách thì âm lượng tụt còn một nửa rồi mới lên lại.
  - Mỗi câu đọc được làm mờ 5 ms ở đầu và 20 ms ở cuối khi ghép, không còn bị cắt cứng.
- **Còn lại:** Video cũ phải tách nhạc nền, tạo giọng và render lại. Nhạc nền lệch dần so với video gốc (14 ms sau 2 giờ), chưa sửa vì không nghe thấy.
- **Phạm vi:** `render/vocal_separator.py`, `narration/narration_render.py`; test mới `test_vocal_separator_noise.py`, `test_narration_line_edges.py`, sửa `test_video_render.py`, `test_speaker_narration.py`. Không có migration, không đổi API.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. `backend/tests/modules/render` và `backend/tests/modules/narration` đạt, `lint-imports` đạt. Chạy hàm tách thật trên 2 phút của TT122421: nền ồn trên 4 kHz lúc yên nhất từ -73,3 xuống -79,4 dB, thời gian 5,9 lên 8,4 giây. Toàn bộ trước merge (2026-12-24): backend 549 đạt, `lint-imports` đạt, frontend 75 đạt, build đạt, E2E 9 đạt. Chưa render lại video đầy đủ.

## feat/dark-mode-transvoice-home
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-23
- **Mục tiêu:** mở app vào thẳng TransVoice, giao diện mặc định tối, có nút chuyển Sáng/Tối.
- **Đã xong:**
  - `/` mở bước 1 TransVoice, TransVoice đứng đầu thanh bên. Research vẫn ở `/research`.
  - Chế độ tối bằng class `dark` trên `<html>`: biến màu chung có bộ giá trị tối (`index.css`); các họ màu emerald, amber, red, rose, indigo, sky, blue, teal, violet chuyển thành biến trong `tailwind.config.js`, ở chế độ tối thang màu đảo (50 thành 950...), giữ 400-600 cho nút chữ trắng. Không thêm `dark:` vào component. Slate, gray, white, black giữ nguyên cho khung video và console luôn tối.
  - Script trong `index.html` đặt chế độ trước khi trang hiện, không nháy trắng. Lựa chọn lưu ở localStorage `nozvi.theme`, mặc định tối.
  - Cài đặt > Tùy chọn vận hành có nút "Tối / Sáng".
  - Vài nhãn xám nhạt (nhật ký, thị trường, giọng mẫu, nhân vật, avatar) đổi sang màu chung để không chói ở chế độ tối.
  - Sau review: nút màu chữ trắng khi rê chuột đổi sang nền 700 (ở chế độ tối thành 300, chữ gần như biến mất). Đổi thành nền 500 ở 5 chỗ, thêm test chặn lỗi này.
- **Còn lại:** chưa xem với dữ liệu thật (chỉ dữ liệu giả của E2E), các hộp cảnh báo và bảng nhiều trạng thái có thể cần chỉnh màu. Để sau: chữ màu accent và `text-red-600` hơi mờ trên nền tối; nút Sáng/Tối hiện sai khi trình duyệt chặn lưu trữ; đường dẫn lạ vẫn mở Research; tab khác không tự đổi theo đến khi tải lại.
- **Phạm vi:** `router.ts`, `Sidebar.tsx`, mới `utils/theme.ts`, `index.html`, `tailwind.config.js`, `styles/index.css`, `SettingsWorkspace.tsx`, `SystemLogsWorkspace.tsx`, `MarketList.tsx`, `VoiceSampleEditor.tsx`, `narrationModel.ts`, `avatarUtils.ts`; test `router.test.js`, mới `theme.test.js`. Không đổi backend.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. `router` 3, `theme` 4, `authWorkflow` 2, `uiCopyGuardrail` + `userAvatar` 4, kiểm tra bảo mật và build 8 đạt. Build đạt. E2E 9 đạt (các kịch bản mở `/`). Chụp màn hình bằng Playwright với dữ liệu giả: 4 bước TransVoice, Research, Thị trường, Nhật ký, Cài đặt ở chế độ tối; chọn Sáng giữ sau khi tải lại. Toàn bộ trước merge (2026-12-23): backend 542 đạt, `lint-imports` đạt, frontend 75 đạt, build đạt, E2E 9 đạt.

## feat/setup-self-check
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-23
- **Mục tiêu:** chạy setup một lần là máy đủ thư viện, có sẵn model, tách 3 lớp được bật luôn.
- **Đã xong:**
  - Mỗi lần chạy, setup so thư viện trong `.venv` (và `.venv-gpu-audio`) với các file requirements (`scripts/setup_checks.py`, không cần mạng). Thiếu hoặc sai phiên bản thì cài lại bước Python của môi trường đó. Trước đây setup chỉ so dấu vân tay file cấu hình, nên máy cài tay thiếu `jieba` mà không ai biết.
  - Sau khi có `.env`, setup tải sẵn model Whisper đúng tên và chỗ lưu backend dùng (`fetch_models.py whisper`). Có rồi thì không dùng mạng.
  - Với `-Sep3`: tải sẵn RoFormer và PANNs (`audio_sep3_server --prefetch`), rồi thêm `AUDIO_SEP3_API_URL=http://127.0.0.1:8882` vào `.env` nếu chưa có dòng đó (dòng bị comment không tính, dòng đã có giữ nguyên).
- **Còn lại:** chưa thử trên máy mới hoàn toàn. Chạy thật `install.ps1 -Sep3` trên máy dev (2026-12-23): lần 1 chạy lại mọi bước vì máy chưa có dấu vân tay setup, tải RoFormer 640 MB vào `models/audio-sep3`, exit 0. Lần 2 mất khoảng 5 giây, mọi phần bỏ qua, exit 0.
- **Phạm vi:** mới `scripts/setup_checks.py`; sửa `scripts/fetch_models.py`, `scripts/audio_sep3_server.py` (thêm hàm và `__main__`, API sidecar không đổi), `setup/install.ps1`; test `test_setup_checks.py` (mới), `test_fetch_models.py`, `test_sep3_sidecar.py`; tài liệu `SETUP.md`, `docs/STATUS.md`. Không đổi backend, giao diện, DB.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. `backend/tests/scripts` và `test_sep3_sidecar.py` 61 đạt. Review độc lập: không lỗi nghiêm trọng, 1 điểm quan trọng đã sửa (dòng `AUDIO_SEP3_API_URL` có khoảng trắng đầu dòng hoặc rỗng thì setup báo "đã có" nhưng launcher không bật: nay setup cảnh báo). Để sau: kiểm tra mạng và dung lượng trước khi tải model trên máy đã cài, bỏ qua Whisper khi dùng nhận dạng giọng nói trên cloud, kiểm tra gói phụ (`uvicorn[standard]`). Toàn bộ trước merge (2026-12-23): backend 542 đạt, `lint-imports` đạt, frontend 70 đạt, build đạt, E2E 9 đạt. `install.ps1` qua bộ phân tích cú pháp PowerShell 5.1. Hàm kiểm tra thư viện chạy riêng trong PowerShell 5.1: đủ thì `True`, thiếu thì `False`. Kiểm tra thật trên máy này: `.venv` và `.venv-gpu-audio` đủ thư viện, Whisper `--check` thấy model có sẵn.

## feat/per-video-separation
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-22
- **Mục tiêu:** chọn tách âm 2 lớp hay 3 lớp riêng cho từng video, thay vì một lựa chọn chung cho mọi video.
- **Đã xong:**
  - Backend: `separationMode` thêm vào phần chỉnh riêng từng video (`render_overrides`, `TaskRenderOverrides`). Render đã đọc giá trị sau khi đè nên lõi render không đổi.
  - Bước 4: mỗi video có ô "Tách âm" (`Theo Cài đặt (...)`, `2 lớp`, `3 lớp`). "3 lớp" bị khóa khi dịch vụ chưa cài hoặc chưa chạy, trừ khi video đang chọn sẵn. Cảnh báo 3 lớp hiện khi Cài đặt hoặc có video trên trang đang chọn 3 lớp.
  - Sau review: ô "Lọc sạch sâu (khi tách 3 lớp)" ở Cài đặt luôn hiện, vì nó áp dụng cho cả video chọn riêng 3 lớp. Trước đó ô bị ẩn khi Cài đặt là 2 lớp nhưng giá trị cũ vẫn áp dụng, có thể làm tách lại 3 lớp (khoảng 1 giờ cho video 88 phút) mà không rõ lý do.
- **Còn lại:** chưa thử trên trình duyệt (app không chạy lúc làm). Cảnh báo 3 lớp chỉ xét video trên trang đang xem. Video chọn 3 lớp vẫn được tách sẵn 2 lớp để dự phòng. Để sau: test render đầy đủ với video chọn riêng 3 lớp, và tách `isEmpty` của `saveTaskOverrides` ra hàm riêng để test.
- **Phạm vi:** `render_config.py`, `schemas/render.py`, snapshot OpenAPI (thêm `separationMode`), `types/render.ts`, `useRenderQueueOverrides.ts`, `RenderQueueOverrideControls.tsx`, `RenderQueueSections.tsx` và `RenderQueueTable.tsx` (cảnh báo), `RenderConfigPanel.tsx` (ô lọc sạch sâu), chú thích trong `background_audio.py`, mới `utils/renderSeparationOptions.ts`; test `test_render_quality.py`, mới `renderSeparationOptions.test.js`. Không đổi DB.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. `backend/tests/modules/render` và `contracts` 95 đạt. `renderSeparationOptions`, `renderMaskOptions`, `sep3Status`, `uiCopyGuardrail` 16 đạt. Build đạt. Review độc lập: không lỗi nghiêm trọng, 1 điểm quan trọng đã sửa (ô lọc sạch sâu). Toàn bộ trước merge (2026-12-22): backend 518 đạt, `lint-imports` đạt, frontend 70 đạt, build đạt, E2E 9 đạt.

## fix/sep3-long-video
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-18
- **Mục tiêu:** tách âm 3 lớp chạy được với video dài, không lặng lẽ giảm chất lượng, cài bằng một lệnh.
- **Đã xong:**
  - Sidecar tách theo đoạn 300 giây, chồng 2 giây, ghép crossfade và ghi dần ra đĩa: RAM không tăng theo độ dài video.
  - Việc tách chạy nền (`/jobs`): báo tiến độ theo đoạn, hủy được, chạy lần lượt. Backend hỏi tiến độ, chỉ dừng khi quá `AUDIO_SEP3_TIMEOUT_SECONDS` không có tiến độ, và hủy việc để trả GPU.
  - Thiếu AI gỡ lời thoại thì sidecar từ chối (`ai_unavailable`), render dùng cách 2 lớp. `/health` có `aiReady`, `/render/capabilities` có `sep3AiReady`, giao diện hiện "Thiếu AI".
  - PANNs tải model bằng Python, không cần `wget`. Bỏ biến model Demucs không dùng tới.
  - Sau review: hủy render thì hủy luôn việc tách và trả GPU. Thời gian xếp hàng và các giai đoạn trước đoạn đầu (tải model, tách WAV) không bị tính là đứng yên. Sidecar dọn thư mục tạm của tiến trình bị tắt ngang khi khởi động.
  - `requirements-sep3.txt` ghim PyTorch 2.11 cu128, torchvision 0.26, audio-separator 0.49.1, audioread, onnxruntime-gpu 1.26. `install.ps1 -Sep3` cài vào `.venv-gpu-audio`.
- **Còn lại:** người dùng nghe duyệt chỗ ghép và render thử TT142422 bằng 3 lớp trong app. Chưa chạy `install.ps1 -Sep3` trọn vẹn trên máy trắng. Tải sẵn model RoFormer và PANNs khi cài `-Sep3`. Merge vào `dev` ngày 2026-12-22. Tăng tốc AI (fp16, overlap, cỡ lô) chưa đo.
- **Phạm vi:** 2 file mới (`scripts/sep3_chunking.py`, `src/client/utils/sep3Status.ts`), sửa sidecar, client tách âm, router render, 2 file giao diện, kiểu dữ liệu, cài đặt (`requirements-sep3.txt`, `install.ps1`, `.gitignore`, `.env.example`, `SETUP.md`), 4 file test, 4 tài liệu. Có thêm trường API `sep3AiReady`, không đổi DB, không có migration.
- **Kiểm tra:** `backend/tests/modules/render` và `backend/tests/contracts` 91 đạt (gồm `test_sep3_sidecar.py` 18 đạt), `lint-imports` đạt, `sep3Status.test.js` và `uiCopyGuardrail.test.js` 8 đạt, `tsc` 0 lỗi. Cài lại `.venv-gpu-audio` từ đầu: 165 giây, CUDA dùng được, `pip check` sạch. Chạy thật TT142422 (88 phút): 18 đoạn, 3657 giây, RAM 4,6 GB (cấp phát 7,9 GB), VRAM 4,7 GB, 3 file đầu ra dài đúng bằng nguồn. Nhạc nền ở 15/17 chỗ ghép nhảy âm lượng giống hệt bản 2 lớp không có ghép. Chỗ 4 và 5 cần nghe. Toàn bộ trước merge (2026-12-22): backend 517 đạt, `lint-imports` đạt, frontend 66 đạt, build đạt, E2E 9 đạt.

## feat/supabase-drop-dead-tables
- **Trạng thái:** Đã merge vào dev | **Từ:** feat/hardware-modes-local | **Ngày:** 2026-12-22
- **Mục tiêu:** dọn bảng và cột trên Supabase không còn code nào dùng (bước 1 của việc dọn Supabase).
- **Đã xong:**
  - Migration `0029_drop_dead_tables`: xóa `transvoice_videos` (18 dòng), `transvoice_upload_sessions` (trống), cột `transvoice_event_logs.video_id` (44 dòng có giá trị, dòng log giữ nguyên) và cột `profiles.hardware_mode`. Mọi lệnh xóa có `IF EXISTS`; quay lui chỉ dựng lại cấu trúc rỗng.
  - Model `Profile` bỏ `hardware_mode`.
  - `.gitignore` thêm `backups/` cho file sao lưu.
- **Còn lại:** chưa chạy migration trên Supabase. Thứ tự: merge `feat/hardware-modes-local` rồi nhánh này; mọi máy kéo dev và khởi động lại (máy chạy code cũ sẽ lỗi khi đọc hồ sơ); sao lưu ra `backups/2026-12-22-supabase-dead-tables.json`; người dùng đồng ý rồi mới `alembic upgrade head`. Bước 2 (nhánh riêng): bỏ chế độ `LOCAL_STATE_MODE=postgres` và 5 bảng xử lý cũ trên Supabase.
- **Phạm vi:** mới `alembic/versions/0029_drop_dead_tables.py` và test của nó; sửa `models/profile.py`, 2 file test, `.gitignore`. Có migration (xóa dữ liệu trên Supabase).
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. Test migration sinh SQL ở chế độ offline, không kết nối Supabase. `contracts`, `test_hardware_policy.py`, `modules/auth`: 28 đạt. `alembic heads` chỉ có `0029_drop_dead_tables`. Review độc lập: không lỗi nghiêm trọng; đã sửa 2 điểm quan trọng (quay lui dựng lại bảng có bật RLS, chặn quyền `anon`/`authenticated`, đủ mặc định và ràng buộc như bản gốc; `lock_timeout` 5 giây để không làm kẹt đăng nhập khi khóa `profiles`). Điểm quan trọng thứ ba là thứ tự triển khai (mọi máy cập nhật trước), giữ bằng bước kiểm tra lúc triển khai. Để sau: test "một đầu migration" nên dùng `ScriptDirectory`, so khớp câu lệnh đầy đủ thay vì chuỗi con. Khi merge (2026-12-22): backend 492 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## feat/hardware-modes-local
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** chế độ Tối đa dùng hết CPU và card đồ họa, Cân bằng chừa một phần cả hai cho việc khác, Nhẹ dùng vừa đủ; chế độ lưu trên từng máy.
- **Đã xong:**
  - `hardware_policy`: thêm `gpu_rest_ratio` (0 / 0,25 / 1,0), `omnivoice_batch_size` (`OMNIVOICE_BATCH_SIZE`, Nhẹ tối đa 6), `gpu_batches_in_flight` (3 / 1 / 1).
  - `resource_lanes`: làn GPU nghỉ `t` × tỷ lệ sau mỗi lượt (tối đa 30 giây) và tại mỗi điểm dừng của lượt dài (OCR và tách âm nền gọi mỗi 60 giây), kể cả khi không ai chờ; hủy thì thoát ngay; lỗi thì không nghỉ.
  - Ghi file chế độ thử lại khi Windows đang giữ file.
  - `machine_settings.py`: lưu chế độ trong `data/.nozvi_machine.json`. API cài đặt phần cứng và worker dùng file này, thôi đọc và ghi `profiles.hardware_mode` (không migration).
  - Tạo giọng lấy cỡ lô và số lô chờ theo chế độ.
  - Trang Cài đặt: ghi "Chỉ áp dụng cho máy này", hiện thời gian card nghỉ và cỡ lô tạo giọng, cập nhật mô tả 3 chế độ.
- **Còn lại:** máy đã chọn chế độ trên cloud sẽ về Cân bằng tới khi chọn lại. Whisper, tách âm 3 lớp và xóa chữ trên hình giữ card một mạch, chỉ nghỉ ở cuối (tối đa 30 giây), nên với các bước này card nghỉ ít hơn con số trên giao diện. Khoảng nghỉ cũng làm chính việc đó chờ trước bước kế tiếp. Chưa mở thử trang Cài đặt trên trình duyệt.
- **Phạm vi:** mới `shared/machine_settings.py`; sửa `hardware_policy.py`, `resource_lanes.py`, `worker/runner.py`, `auth/router.py`, `narration_render.py`, `HardwareSettingsField.tsx`; test và snapshot OpenAPI (thêm `gpuRestPercent`, `omnivoiceBatchSize`, `gpuBatchesInFlight`). Không đổi DB.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. Review độc lập: không treo, không giữ lượt mãi; đã sửa điểm quan trọng (lượt dài chỉ nghỉ một lần ở cuối) bằng nghỉ tại điểm dừng, và 2 điểm nhỏ (ghi file trên Windows, ngưỡng thời gian trong test). Chạy thật 40 câu KR (lô 16): Tối đa 5,7 giây, card bận 85%; Cân bằng 7,5 giây, 65%; Nhẹ 9,8 giây, 35%. Khi merge (2026-12-22): backend 492 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## feat/market-form-redesign
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** làm lại biểu mẫu và danh sách trang Thị trường.
- **Đã xong:** biểu mẫu sửa thị trường làm lại; danh sách nhận trạng thái biểu mẫu; ngưỡng cao trào và mức tăng âm lượng đổi sang thanh kéo có hiện giá trị; bỏ ô tải giọng mẫu cao trào (người dùng xác nhận không cần).
- **Còn lại:** chưa thử trên trình duyệt. Phần `variant="climax"` trong `VoiceSampleEditor.tsx` và API tải giọng mẫu cao trào không còn chỗ dùng trên giao diện, có thể dọn sau.
- **Phạm vi:** 5 file trong `src/client/features/markets`. Không đổi backend, API hay DB.
- **Kiểm tra:** `npm run build` đạt; `uiCopyGuardrail`, `router`, `roadmapV15Refactor`: 9 đạt. Toàn bộ trước merge: backend 470 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## feat/natural-pacing
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** giọng đọc tự nhiên hơn: chỉ tăng tốc câu thật sự quá dài.
- **Nguyên nhân:** người dùng nghe bộ so sánh và chọn bản không ép khung. Đo TT142422 (KR): 28,5% dòng bị kéo nén, có chỗ 3,5-4,5 lần, vì phụ đề cắt một câu nói thành nhiều dòng khoảng 0,8 giây và app đọc từng dòng riêng.
- **Đã xong:**
  - `narration_grouping.py`: gộp các dòng liền nhau cùng nhân vật và cùng giọng (cách tối đa 0,6 giây, câu tối đa 8 giây và 100 ký tự) thành một câu. Nối chữ bằng dấu cách, trừ chữ Hán, kana, Thái. Khung thời gian tối thiểu 200 ms như trước.
  - `narration_render.py`: OmniVoice tạo giọng theo câu gộp (cả đường lô và từng câu). Tiến độ và số đếm trong báo cáo cảnh báo tính theo dòng. Cảnh báo chất lượng và cảnh báo không có âm thanh gắn vào mọi dòng của câu gộp.
  - Bước dịch: bản rút gọn sai ngôn ngữ thì bỏ, giữ bản dịch lần đầu (trước đây được nhận vào âm thầm).
  - Đã thử rồi bỏ: siết ngân sách ký tự khi dịch (ngưỡng 10%). Không giảm dòng đọc dồn ở đoạn khó, bản dịch đổi tên riêng và cắt ý.
- **Còn lại:** người dùng đặt tốc độ đọc KR 1.15, PH 1.1, VI 1.15 về 1.0. Tạo giọng lại video cũ. Có thể thêm lùi thời gian nhẹ cho các dòng còn quá dài.
- **Phạm vi:** mới `narration_grouping.py`; sửa `narration_render.py`, `translation_engine.py`; test mới `test_narration_grouping.py`, thêm 1 test vào `test_srt_translation.py`; tài liệu. Không đổi API, DB hay giao diện. Gemini không đổi.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. narration, tts, worker, dịch và 3 test tích hợp: 221 đạt. `lint-imports` đạt. Đo bằng hàm gộp trên 2.367 dòng TT142422: 1.247 lần tạo giọng thay vì 2.367; dòng cần nhanh hơn 1,2 / 1,5 / 2 lần: 24,2% / 5,4% / 0,5% (trước 27,9% / 13,0% / 3,0%). Tạo giọng thật 4 đoạn 15 dòng: số lần tăng tốc trên 1,25 lần 1/8/8/10 thành 1/2/2/2, cao nhất 3,4 lần thành 2,1 lần. Review độc lập: không có lỗi nghiêm trọng; đã sửa 3 điểm nhỏ (giới hạn 100 ký tự để không gộp ngược bước tự tách dòng dài, khung tối thiểu 200 ms, số đếm báo cáo theo dòng). Để lại: bản nháp tạo trước khi có mã nhân vật sẽ gộp lời hai người cùng giọng nếu nói sát nhau; chuẩn bị lại bản nháp là hết. Toàn bộ trước merge: backend 470 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## fix/narration-mp3-bitrate
- **Trạng thái:** Đang làm | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** giọng đọc trong video cuối không còn rè.
- **Nguyên nhân:** lệnh xuất file giọng đọc không đặt chất lượng, FFmpeg nén MP3 ở 32 kbps. Render dùng file này và nén tiếp sang AAC. Đã loại trừ bằng đo: bộ giữ âm lượng từng câu, trộn nhạc và ghép câu hầu như không chạm ngưỡng. Người dùng nghe bộ file so sánh: giọng gốc và bản 128 kbps sạch, bản 32 kbps và bản giống video cuối bị rè.
- **Đã xong:** nén file giọng đọc ở 128 kbps (`NARRATION_MP3_BITRATE`).
- **Còn lại:** video cũ phải tạo giọng lại rồi render lại.
- **Phạm vi:** `narration_render.py`, 1 file test mới, 3 tài liệu. Không đổi API, DB hay giao diện.
- **Kiểm tra:** test mới đỏ trước khi sửa, xanh sau. narration, tts, worker, render và 2 test tích hợp: 221 đạt, `lint-imports` đạt. Đo thật: nén giọng 88 phút mất 6,7 s ở 128 kbps so với 7,0 s ở 32 kbps, file 85 MB so với 21 MB. Toàn bộ trước merge: backend 451 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## fix/omnivoice-voice-ready
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** tạo giọng bằng giọng mẫu không còn âm thầm đọc bằng giọng khác khi máy chủ OmniVoice chưa sẵn sàng.
- **Nguyên nhân:** máy khác mở app lúc 11:53:05, worker chạy tiếp ngay video dở, trong khi máy chủ OmniVoice đến 11:53:26 mới nạp xong model. Đăng ký giọng mẫu lỗi kết nối, `register_omnivoice_voice` nuốt lỗi và trả chuỗi rỗng. Cả lần chạy đó đọc bằng giọng ngẫu nhiên: 2.249 câu bị đánh dấu (chủ yếu `voice_drift`) và tạo lại từng câu, mất 97 phút. Lần chạy sau đăng ký được giọng thì chỉ có 2 câu bị đánh dấu.
- **Đã xong:**
  - `register_omnivoice_voice`: thử lại khi lỗi kết nối hoặc 502/503/504, tối đa 180 giây. Lỗi khác hoặc hết giờ thì báo lỗi rõ, không trả chuỗi rỗng.
  - Render: không nạp được giọng mẫu thì dừng với thông báo, không tạo câu nào.
  - Khóa bộ nhớ đệm từng câu thêm `v2`, bỏ âm thanh có thể đã tạo bằng giọng sai.
- **Còn lại:** thử trên máy khác. Video `tt011912` (PH) render lúc 13:44 trên máy đó gần như toàn giọng sai, cần tạo giọng lại.
- **Phạm vi:** `tts_omnivoice.py`, `narration_render.py`, `narration_cache.py`, 2 file test mới, 3 tài liệu. Không đổi API, DB hay giao diện.
- **Kiểm tra:** 9 test mới (đỏ trước khi sửa, xanh sau). narration, tts, worker: 130 đạt. Tích hợp liên quan, gpu sharing, render: 59 đạt. `lint-imports` đạt. Chạy thật: gửi giọng mẫu khi máy chủ chưa bật, app chờ 12 giây rồi nạp được. Máy chủ tắt thì báo lỗi rõ sau thời gian chờ. Toàn bộ trước merge: backend 450 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## fix/narration-empty-audio
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** tạo giọng không còn dừng cả video với lỗi "Không nhận được âm thanh cho câu đã chọn".
- **Nguyên nhân:** dòng chú thích như `(Cười)` hay `ー` vẫn được gửi đi đọc. Với giọng nhân bản, OmniVoice đôi khi trả 0 byte, kể cả sau 4 lần thử lại, và render ném lỗi cho cả video. Tái hiện trên máy dev: 2/72 lần chạy qua đường của app vẫn rỗng.
- **Đã xong:**
  - `speakable_text`: bỏ chú thích trong `()`, `[]`, `（）`, `【】`, nốt nhạc, và dòng không còn chữ hay số (kể cả `ー`). Cả OmniVoice và Gemini chỉ đọc phần còn lại.
  - Câu không có âm thanh: để im lặng, ghi log `event=tts_cue_no_audio`, gắn cảnh báo `empty` ở màn hình duyệt.
  - Báo cáo cảnh báo không còn bị xóa sau khi render xong.
- **Còn lại:** lỗi đăng ký giọng mẫu không có lời thoại (cần Whisper khi không có mạng).
- **Phạm vi:** `narration_draft.py`, `narration_render.py`, `narration_cache.py`, 1 file test mới, 3 tài liệu. Không đổi API, DB hay giao diện.
- **Kiểm tra:** narration, tts, worker và 2 test tích hợp: 146 đạt, `lint-imports` đạt. Chạy thật với OmniVoice: 6 dòng phụ đề còn 3 câu được đọc, ra MP3, báo cáo cảnh báo còn sau khi xong. Toàn bộ trước merge: backend 441 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## fix/setup-model-download
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-21
- **Mục tiêu:** máy mới cài bằng setup có sẵn đúng model giọng đọc, thiếu model thì báo rõ cách sửa.
- **Đã xong:**
  - `scripts/fetch_models.py`: tải model OmniVoice (`k2-fsa/OmniVoice`, phiên bản `3fc979d`) vào `models/omnivoice`, kiểm SHA-256 3 file lớn, khớp bản đang chạy tốt trên máy dev. Có `--check` để chỉ kiểm.
  - `install.ps1`: máy có card NVIDIA tải model sau bước cài OmniVoice, bỏ qua khi đã có. Kiểm tra mạng thêm `huggingface.co`, ổ đĩa thêm 4 GB.
  - Server OmniVoice: `OMNIVOICE_MODEL_ID` dạng đường dẫn mà không có thư mục thì ghi một dòng hướng dẫn và thoát, thay vì lỗi `HFValidationError`.
- **Còn lại:** thử trên máy mới. Tải sẵn model tách 3 lớp sau khi `fix/sep3-long-video` vào `dev`. Chưa giải thích được thông báo "Không nhận được âm thanh cho câu đã chọn" trên máy mới.
- **Phạm vi:** 1 script mới, sửa `omnivoice_server.py`, `install.ps1`, 2 file test mới, `SETUP.md`, `.env.example`, 3 tài liệu. Không đổi API, DB hay code app chính.
- **Kiểm tra:** `backend/tests/scripts` 19 đạt. Server với đường dẫn model thiếu: in dòng hướng dẫn, thoát mã 1. Tải thật model vào thư mục tạm: 717 giây, mã băm khớp, server nạp bản đó và tạo được 2 câu thử. Toàn bộ trước merge: backend 422 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## feat/single-window-launcher
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** mở app bằng một cửa sổ, và cài đặt dừng sớm khi máy thiếu điều kiện.
- **Đã xong:**
  - `start-nozvi.bat` gọi `setup\launch.ps1`. Backend, worker, OmniVoice, sidecar 3-stem (nếu bật) và frontend chạy ẩn, log ghi vào `logs\<tên>.log` (lần trước ở `.prev.log`). Frontend sẵn sàng thì tự mở trình duyệt.
  - Cửa sổ chính gắn các dịch vụ nó mở vào một Job Object của Windows: nhấn Q hoặc đóng cửa sổ thì tắt hết. Dịch vụ đang chạy sẵn từ trước thì bỏ qua và không tắt. Dịch vụ nào dừng giữa chừng thì báo và in cuối log.
  - `setup\install.ps1` kiểm tra trước khi cài: driver NVIDIA từ 570.65 (thấp hơn thì cài bản CPU và báo cập nhật), dung lượng ổ trống (20 GB lần đầu có GPU, 10 GB không GPU, 5 GB khi cập nhật), và kết nối tới đúng các trang mà bước còn lại cần tải.
- **Còn lại:** thử trên một máy Windows trắng thật.
- **Phạm vi:** 1 script mới, sửa `install.ps1`, `start-nozvi.bat`, `.gitignore` (`logs/`), 3 tài liệu. Không đổi code app.
- **Kiểm tra:** clone sạch, ẩn Node.js của máy. Lần 1: nhận driver 616.56, ổ 866 GB, mạng tới 6 trang, cài xong trong 3,7 phút. Lần 2: "không cần tải thêm", bỏ qua mọi phần. Giả lập driver cũ (cài bản CPU), ổ thiếu chỗ và một trang không truy cập được: đều dừng trước khi tải. Khởi động thật bằng `start-nozvi.bat` mới: backend, worker, OmniVoice, frontend lên đủ, log ghi vào `logs/`. Dừng tiến trình cửa sổ chính thì không còn tiến trình con nào và các cổng đều trống. Toàn bộ trước merge: backend 403 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## feat/one-click-setup
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** máy Windows mới chỉ cần clone, chép `.env` và bấm đúp một file là chạy được app.
- **Đã xong:**
  - `setup-nozvi.bat` gọi `setup\install.ps1`. Script này cài Node.js portable (ghim SHA-256, bỏ qua nếu máy đã có Node 22 trở lên), Python và thư viện qua `bootstrap.ps1`, gói giao diện bằng `npm ci`, FFmpeg và font. Máy có card NVIDIA thì cài thêm PyTorch CUDA 2.11.0, OmniVoice và ONNX Runtime GPU. Chạy lại thì bỏ qua phần đã cài, nhận biết thay đổi qua mã băm của các file requirements và `package-lock.json`.
  - Thiếu `.env` thì báo rõ chỗ cần chép file, không khởi động app. Đủ thì mở `start-nozvi.bat`.
  - `start-nozvi.bat` dùng Node.js portable nếu có, và chỉ sang `setup-nozvi.bat` khi máy chưa cài.
  - `.gitattributes`: `.bat`, `.cmd`, `.ps1` luôn checkout với CRLF.
  - `SETUP.md`: hướng dẫn cho người không gõ lệnh.
- **Còn lại:** thử trên một máy Windows trắng thật.
- **Phạm vi:** 2 script mới, `start-nozvi.bat`, `.gitattributes`, 3 tài liệu. Không đổi code app.
- **Kiểm tra:** clone sạch nhánh này với `core.autocrlf=false` và ẩn Node.js của máy. Lần 1 cài Node portable, Python, thư viện, `npm ci`, FFmpeg, font trong khoảng 2 phút (pip có cache sẵn), dừng đúng ở thông báo thiếu `.env`. Lần 2 (đã sửa lỗi nhận card NVIDIA) cài PyTorch CUDA, OmniVoice, ONNX Runtime GPU, chạy được CUDA, bỏ qua phần đã cài, mất khoảng 4 phút. `start-nozvi.bat --check` qua đủ điều kiện với Node portable. Chưa thử trên máy Windows trắng thật.

## perf/render-video-loading
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** video thành phẩm mở, tua và tải về nhanh hơn.
- **Đã xong:**
  - Luồng phát MP4 chỉ đọc DB trên máy, không gọi cloud ở mỗi đoạn Range. Token tạo lần đầu lưu luôn đường dẫn file vào lệnh render.
  - Thêm tham số `download` cho API stream (đổi API, đã cập nhật snapshot OpenAPI). Tải về dùng thẳng luồng stream thay vì nạp cả file vào bộ nhớ trình duyệt.
  - Giao diện giữ link stream đến gần hết hạn token, xóa link cũ khi render lại.
  - Kiểm tra sidecar tách nhạc và inpaint chạy song song.
- **Còn lại:** không.
- **Phạm vi:** 1 file backend, 2 file giao diện, 1 file test, snapshot OpenAPI.
- **Kiểm tra:** thêm 2 test trong `test_video_render.py`. Toàn bộ test chạy trên bản gộp trước merge.

## feat/render-mask-select
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** người dùng thấy rõ video có bị che chữ gốc không và che kiểu gì. Ô tick "Xóa hardsub" được tick sẵn theo Cài đặt nên dễ hiểu nhầm là đang tắt.
- **Đã xong:** thay ô tick ở bước 4 bằng ô chọn: "Theo Cài đặt (<chế độ chung>)", "Làm mờ", "Dải đen", "Xóa AI" (khóa khi máy không chạy được, trừ khi video đã chọn sẵn), "Không che".
- **Còn lại:** không.
- **Phạm vi:** 2 file giao diện, 1 file tiện ích mới, 1 file test mới, 2 tài liệu. Không đổi API hay backend.
- **Kiểm tra:** `renderMaskOptions.test.js` 4 đạt, `uiCopyGuardrail.test.js` đạt, build (có `tsc`) đạt, E2E `phase3MockBoundary` đạt. Toàn bộ trước merge: backend 401 đạt, `lint-imports` đạt, frontend 60 đạt, build đạt, E2E 9 đạt.

## fix/translation-target-language
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** bản dịch luôn đúng ngôn ngữ của thị trường. TT122421 (KR) có 8 lô tiếng Việt và 1 lô chưa dịch lọt vào video.
- **Đã xong:**
  - Lời nhắc hệ thống luôn kết thúc bằng dòng ngôn ngữ đích, kể cả khi mẫu tùy chỉnh bỏ `{lang}`.
  - Câu yêu cầu dịch, điền câu thiếu và rút gọn đều ghi "sang <ngôn ngữ của thị trường>".
  - Kiểm tra chữ viết từng lô (`translation_language.py`). Lô sai dịch lại một lần, vẫn sai thì báo lỗi và không lưu. Lô sai đã nằm trong cache cũng được dịch lại.
  - Chạy thử trên `TT122421.KR.srt`: bắt đúng 9 lô sai, không báo nhầm lô tiếng Hàn nào.
- **Còn lại:** dịch lại TT122421 (KR), lồng tiếng và render lại.
- **Phạm vi:** 4 file backend (1 file mới), 1 file test mới, 4 tài liệu. Không đổi API, giao diện hay DB.
- **Kiểm tra:** `backend/tests/modules/translation`, test tích hợp dịch, markets, narration, TTS QC: 92 đạt. Toàn bộ trước merge: backend 401 đạt, `lint-imports` đạt, frontend 56 đạt, build đạt, E2E 9 đạt.

## fix/mask-follows-ocr-band
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** khung che chữ gốc khi render nằm đúng vùng phụ đề của từng video, không lộ nửa trên của chữ.
- **Đã xong:**
  - Bước OCR lưu vùng phụ đề tự dò vào `ocr_config.detectedBand` khi kết quả OCR được dùng.
  - Render, bản xem trước và thông tin job lấy khung che theo thứ tự: vùng người dùng khoanh (vùng thấp nhất), vùng tự dò, rồi "Cách đáy" và "Cao vùng che" trong Cài đặt. Khung che thêm lề 1% trên và dưới.
  - Khung che theo vùng tự dò bỏ phần lề 5% mà bước dò thêm cho OCR, chỉ chừa khoảng 1,5% quanh chữ. Với TT122421, dải mờ giảm từ 16,8% xuống 7,8% chiều cao khung hình.
  - Vùng nằm quá cao (cạnh dưới cao hơn 40% tính từ đáy) thì dùng Cài đặt, không ép khung che xuống giữa hình.
  - Kiểm tra trên 3 khung hình của TT122421, có phụ đề tiếng Hàn: khung che cũ (14% / 6%) để lộ phần trên của chữ Hán, khung che mới che kín, phụ đề mới nằm đúng chỗ phụ đề gốc.
- **Còn lại:** video đã OCR trước thay đổi này chưa có vùng tự dò, cần chạy lại OCR hoặc khoanh vùng tay.
- **Phạm vi:** 7 file backend, 2 file test, 4 tài liệu. Không đổi API, giao diện hay DB, không có migration.
- **Kiểm tra:** `backend/tests/modules/render`, `backend/tests/modules/ocr`, `test_gpu_sharing.py` và 2 test tích hợp: 134 đạt. `lint-imports` đạt. Toàn bộ trước merge: backend 387 đạt, `lint-imports` đạt, frontend 56 đạt, build đạt, E2E 9 đạt.

## fix/status-tags
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** rút gọn và đồng bộ các tag trạng thái trên Bước 1–4 và Nhật ký để hiển thị đúng trạng thái thực tế.
- **Đã xong:**
  - `getTaskStatusLabel` đổi nhãn bước `transcribing` theo chế độ chạy (`Đang đọc chữ trên hình` cho `hardsub_ocr`, `Đang đọc chữ & giọng nói` cho `hybrid_ocr`, `Đang nhận diện giọng nói` cho ASR).
  - Bảng Bước 1 (`BatchQueueTable`): mỗi hàng đang chạy/chờ chỉ hiện 1 tag trạng thái chính (bỏ tag `Đọc chữ trên hình` và `Đã khoanh OCR` thừa); khi xong hiện `Đã có SRT` + điểm chất lượng `99/100` (chỉ thêm tag cảnh báo vàng khi OCR fallback sang ASR).
  - Bảng Bước 2 (`TranslateQueueTable`), Bước 3 (`TtsQueueTable`), Bước 4 (`RenderQueueStatusCell`): bỏ tag `Đã có SRT` thừa khi có nhiều thị trường ở Bước 2; thêm thanh tiến độ Bước 1 ở Bước 3 và Bước 4 khi video chưa có SRT; sửa màu bị ngược ở Bước 4 (`Sẵn sàng render` màu vàng, `Đang tạo giọng`/`Đang phân tích` màu xanh tím); đồng bộ thanh tiến độ `queued` sang màu vàng.
  - Đồng bộ màu chip ở `LocalDataScanCard`, `VideoListShared` và `SystemLogsWorkspace`.
- **Còn lại:** không.
- **Phạm vi:** 8 file giao diện, 1 file test frontend, 1 tài liệu (`CHANGELOG.md`). Không đổi backend hay API, không có migration.
- **Kiểm tra (toàn bộ, trước merge):** backend 378 đạt, `lint-imports` đạt, frontend 56 đạt, `tsc` và Vite build đạt, E2E Playwright 9 đạt.

## fix/e2e-tests
- **Trạng thái:** Đã merge vào dev | **Từ:** chore/ai-workspace-setup | **Ngày:** 2026-12-17
- **Mục tiêu:** sửa 4 test E2E đang chặn việc merge vào `dev`.
- **Đã xong:**
  - Thanh theo dõi (`GlobalMonitoringBar`) chỉ gọi API sau khi tài khoản được xác minh. Trước đây tài khoản bị khóa cũng gửi yêu cầu.
  - `phase3MockBoundary` và `speakerNarration` viết lại theo giao diện hiện tại. Bỏ bước chọn folder đích và mở link folder Drive vì giao diện không còn.
  - Test E2E chặn mọi API, không còn yêu cầu nào lọt vào backend thật.
- **Còn lại:** không.
- **Phạm vi:** 1 file giao diện, 3 file test, 2 tài liệu. Không đổi backend hay API, không có migration.
- **Kiểm tra:** E2E 9 đạt, `tsc` 0 lỗi, `issue13AuthLifecycle` và `machineStatusPolling` đạt. Khi merge (toàn bộ): backend 378 đạt, frontend 56 đạt, `lint-imports` và build đạt, E2E 9 đạt.

## chore/ai-workspace-setup
- **Trạng thái:** Đã merge vào dev | **Từ:** dev | **Ngày:** 2026-12-17
- **Mục tiêu:** AI mở dự án là hiểu ngay, làm việc an toàn, không phụ thuộc Notion.
- **Đã xong:**
  - `CLAUDE.md` là bộ quy tắc chung, `GEMINI.md` trỏ sang.
  - Thêm `docs/STATUS.md`, `docs/architecture.md`, `docs/decisions.md` và file này.
  - Chuyển 20 ghi chú `.kb-delta` vào `docs/archive/kb-delta/`, giữ nguyên nội dung.
  - Cấu hình GitNexus và quyền an toàn cho Claude Code.
  - Ranh giới test: bình thường chỉ test phần bị ảnh hưởng, có lệnh merge mới test toàn bộ.
  - Sửa README: bỏ Edge TTS và Notion, cập nhật quyền Google Drive.
- **Còn lại:** không. Merge vào `dev` cùng nhánh `fix/e2e-tests`.
- **Phạm vi:** tài liệu và cấu hình. Không đổi code ứng dụng, không có migration.
- **Kiểm tra (toàn bộ, trước merge):** backend 378 đạt, frontend 56 đạt, `lint-imports` và build đạt, E2E 5 đạt và 4 lỗi. Chi tiết ở `docs/STATUS.md`.

## chore/project-setup
- **Trạng thái:** Đã merge vào dev | **Ngày:** 2026-12-17
- **Đã xong:** chuyển code từ `NOZVI-AI-01` (nhánh `refactor/modular`) sang repo này. Sau đó `dev` tạm gỡ file license và notice.

---

## Trước khi chuyển repo

Các nhánh của repo cũ, kết quả đã nằm trong code hiện tại. Mới nhất ở trên. Chi tiết trong [docs/archive/kb-delta](docs/archive/kb-delta/).

| Nhánh | Kết quả chính |
| --- | --- |
| `refactor/modular` (14-16/12) | Chia code theo module, OCR làm mặc định, tự dò vùng phụ đề, chia lượt GPU, tách nhạc nền sớm |
| `fix/drive-revoke-and-tts-states` (14/12) | Sửa việc bị kẹt khi mất quyền Drive, sửa trạng thái TTS trên Postgres |
| `feat/phase3-backend` (14/12) | Chọn vùng OCR, chấm điểm SRT, giọng cao trào, nhận giới tính. Gỡ Edge TTS và AI soát lỗi |
| `feat/phase2-backend` (14/12) | Xóa chữ bằng AI, lọc sâu âm thanh, tỉ lệ khung hình theo video |
| `feat/phase1-backend` (14/12) | Font kèm sẵn, dịch nhiều nhà cung cấp, glossary, dọn ổ đĩa, script cài đặt |
| `feat/phase0-fe-catchup` (14/12) | Xem nhanh 10 giây, hiện chất lượng giọng, quét thư mục local |
| `feat/unify-video-list-ui` (13/12) | Thống nhất bảng video 4 bước, so sánh nhiều thị trường, nút hủy, `start-nozvi.bat` |
| `feat/universal-pipeline-speed` | Tăng tốc theo phần cứng, SQLite trên máy, OCR, theo dõi công việc |
| `feat/local-data-scan-isolation` | Quét `data/`, tách việc theo từng máy |
| `feat/bundled-ffmpeg-render-check` | FFmpeg theo dự án, đo và chọn bộ mã hóa |
| `feat/omnivoice-tts-cloning` | OmniVoice, Gemini TTS, nhiều thị trường song song, bước render |
| `feat/two-voice-narration` | Hai vai đọc nam và nữ |
| `feat/video-speaker-mapping` | Nhận diện người nói trên cả video |
| `feat/speaker-aware-tts` | Duyệt lời đọc theo người nói |
| `fix/machine-status-polling` | Giảm gọi API trạng thái máy |
| `feat/one-click-benchmark` | Đo hiệu năng bằng một nút |
| `feat/worker-benchmark` | Đo hiệu năng máy worker |
| `feat/asr-provider-settings` | Chọn engine nhận dạng theo tài khoản |
| `nhut-branch` | Giám sát, nhật ký, thị trường, dịch bằng Claude, lưu file theo video |
| `feat/faster-whisper-asr` | Nhận dạng giọng nói chạy trên máy |
