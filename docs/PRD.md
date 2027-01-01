# PRD: NOZVI Studio

Cập nhật: **2026-12-28**, theo code trên nhánh `dev`.

Tài liệu này trả lời: sản phẩm làm gì, cho ai, và thế nào là đạt. Tình trạng kỹ thuật và giới hạn chi tiết nằm ở [STATUS.md](STATUS.md), cách xử lý từng bước ở [nozvi-pipeline.md](nozvi-pipeline.md), lý do các lựa chọn ở [decisions.md](decisions.md).

Nội dung được viết lại từ sản phẩm đang có. Các mục ghi **(đề xuất)** là suy luận, chưa được chủ sản phẩm xác nhận; danh sách đầy đủ ở [mục 9](#9-điểm-cần-xác-nhận).

## 1. Tổng quan

**Vấn đề.** Đưa một video sang nhiều thị trường cần chép phụ đề, dịch, thu giọng, che chữ cũ và dựng lại. Làm tay thì mỗi thị trường phải lặp lại gần như toàn bộ.

**Giải pháp.** Một web app nhận video gốc và cho ra video đã lồng tiếng theo từng thị trường, qua 4 bước. Người dùng có thể dừng ở bước bất kỳ để xem, sửa và chạy lại.

```mermaid
flowchart LR
    N["Nhập video"] --> S["1. Phụ đề gốc<br/>SRT"]
    S --> D["2. Bản dịch<br/>SRT mỗi thị trường"]
    D --> G["3. Giọng đọc<br/>MP3 mỗi thị trường"]
    G --> R["4. Video hoàn chỉnh<br/>MP4 mỗi thị trường"]
```

Ví dụ: một tập phim Trung có phụ đề cứng được nhập một lần. App đọc phụ đề một lần, rồi xuất riêng bản tiếng Hàn, tiếng Việt và bản cho Philippines.

**Bối cảnh.** Công cụ nội bộ của Nozvi, chạy trên nhiều máy (chốt ngày 2026-12-24). Mỗi máy Windows cài một bản app và tự xử lý video của mình; các máy nối với nhau qua cùng một cloud.

| Dữ liệu | Hiện nằm ở đâu |
| --- | --- |
| Tài khoản, kết nối Google Drive, chi phí, nhật ký | Cloud, đăng nhập máy nào cũng thấy |
| Danh sách thị trường (tên, ngôn ngữ, ghi chú dịch), bảng thuật ngữ | Cloud, một bộ cho mọi tài khoản |
| Giọng nam/nữ, tốc độ đọc, số ký tự/giây, câu cao trào của từng thị trường | Riêng từng máy. Máy chưa chỉnh thì dùng số ban đầu trên cloud và giọng khuyên dùng |
| Khóa dịch vụ (Claude, OpenAI, Gemini, OmniVoice) | Riêng từng máy, trong file cấu hình của máy. Không lưu trên cloud |
| Nhà cung cấp dịch và giọng đọc, prompt dịch chung | Cloud, một bản cho mọi máy và mọi tài khoản |
| Video, phụ đề, giọng đọc, MP4, danh sách việc | Riêng từng máy |
| Thư viện giọng mẫu dùng chung (82 giọng, 13 ngôn ngữ) | Trên git, máy nào cập nhật code cũng có cùng bộ giọng |
| File giọng mẫu tự tải lên trong app | Riêng từng máy, không dùng trong quy trình chung |
| Chế độ phần cứng, giao diện tối/sáng | Riêng từng máy |

## 2. Mục tiêu

- Một video gốc tạo được bản lồng tiếng cho nhiều thị trường mà không phải làm lại bước phụ đề gốc.
- Xử lý được video dài (khoảng 2 giờ) và nhiều video xếp hàng.
- Người dùng kiểm tra và sửa được kết quả trước khi tốn thời gian cho bước sau.
- Lỗi ở một câu hoặc một dịch vụ không làm mất cả video.
- Người không biết kỹ thuật tự cài và chạy được.
- Làm ở máy nào cũng có cùng thị trường, bảng thuật ngữ, nhà cung cấp và prompt dịch. Giọng và tốc độ đọc do từng máy tự chỉnh, nên kết quả giữa các máy có thể khác nhau.

**Ngoài phạm vi hiện tại**

- Đăng video lên YouTube hay nền tảng khác. Sản phẩm kết thúc ở file MP4.
- Khớp khẩu hình.
- Nhiều hơn hai vai đọc (nam và nữ) cho mỗi thị trường.
- Cung cấp cho khách hàng bên ngoài: đăng ký công khai, thanh toán, gói dịch vụ.
- Chia một video cho nhiều máy cùng xử lý, hoặc chuyển việc đang dở sang máy khác.
- Bước AI soát lỗi phụ đề gốc và giọng Edge TTS: đã có, sau đó gỡ bỏ có chủ đích.

## 3. Người dùng

| Vai | Họ cần gì | Quyền trong app |
| --- | --- | --- |
| **Người làm video** | Tìm video đáng làm, chạy 4 bước, duyệt bản dịch và giọng đọc, xuất file | Thành viên |
| **Quản trị viên** | Theo dõi mọi công việc, dọn ổ đĩa, giữ máy chạy ổn | Quản trị viên |

Hai vai khớp với hai quyền trong app. Quản trị viên cũng làm được mọi việc của Người làm video.

**Quy tắc đã chốt (2026-12-24):**

- Mỗi người một tài khoản riêng, không dùng chung.
- Nhà cung cấp và prompt dịch chung: một bản cho mọi máy, chỉ quản trị viên được sửa (đổi ngày 2026-12-30).
- Khóa dịch vụ chỉ nằm trong file cấu hình của từng máy, không nhập hay xem được trong app.
- Danh sách thị trường, bảng thuật ngữ và thư viện giọng dùng chung cho cả nhóm.
- Giọng, tốc độ đọc, số ký tự/giây và câu cao trào do từng máy tự chỉnh, không ảnh hưởng máy khác. Giao diện không ghi chú mục nào chung, mục nào riêng.
- Mỗi mã thị trường chỉ có một bản đang bật. Chỉ quản trị viên được thêm, xóa, bật và tắt thị trường.
- Thành viên chỉ làm việc với thị trường được quản trị viên cấp (chốt 2026-12-29), và chỉ chỉnh giọng, tốc độ đọc, hệ số độ dài, câu cao trào của thị trường đó. Mã, tên, ngôn ngữ, ghi chú dịch và bảng thuật ngữ do quản trị viên sửa (chốt 2026-12-30). Quản trị viên dùng được mọi thị trường. Quyền và tài khoản quản lý bằng Google Sheet.
- Quản trị viên xem được tài khoản nào đăng nhập trên máy nào và ai đang làm video gì, trong Google Sheet và trang Nhật ký. Thành viên chỉ xem được của mình (chốt 2026-12-30).
- Các tài khoản dùng chung một máy được thấy video của nhau.

## 4. User story

Mức ưu tiên **(đề xuất)**: **P0** thiếu thì không ra được video, **P1** cần cho công việc hằng ngày, **P2** hỗ trợ thêm.
Tiêu chí nghiệm thu mô tả hành vi app phải giữ. Mã trong cột "Chức năng" trỏ tới [mục 5](#5-chức-năng).

### Nhập video

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-01 | Là người làm video, tôi muốn lấy video từ Google Drive để khỏi tải về rồi tải lên lại. | Chọn được file, hoặc dán link folder/file để quét. File không hợp lệ hoặc quá 15 GB bị bỏ qua và app báo số lượng. | P1 | F-01 |
| US-02 | Là người làm video, tôi muốn tải video từ máy lên và không phải làm lại từ đầu khi rớt mạng. | Kéo thả hoặc chọn file MP4. Việc tải tiếp tục được sau gián đoạn. | P0 | F-01 |
| US-03 | Là người làm video, tôi muốn app nhận ra video và kết quả đã có sẵn trong thư mục dữ liệu. | Quét xong thấy từng video đã có phụ đề, bản dịch, giọng đọc hay MP4. | P1 | F-01 |
| US-04 | Là người làm video, tôi muốn chọn trước các bước và thị trường để nhiều video tự chạy tiếp. | Áp dụng được một lựa chọn cho cả nhóm video đang chờ gửi. Xong một bước, bước kế tiếp đã chọn tự vào hàng đợi. | P0 | F-02 |

### Bước 1: Phụ đề gốc

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-05 | Là người làm video, tôi muốn app đọc phụ đề có sẵn trên hình để lời gốc chính xác hơn. | Tạo được SRT từ chữ trên hình. Khi kết quả kém, app tự chuyển sang nghe giọng nói và ghi rõ đã chuyển. | P0 | F-03 |
| US-06 | Là người làm video, tôi muốn tạo phụ đề từ giọng nói cho video không có chữ. | Chọn được chế độ giọng nói. SRT có mốc giờ bắt đầu và kết thúc. | P0 | F-03 |
| US-07 | Là người làm video, tôi muốn khoanh đúng vùng phụ đề khi app đọc sai chỗ. | Khoanh vùng trên khung hình, đọc thử, rồi tách lại. Áp dụng được cho cả lô. | P1 | F-04 |
| US-08 | Là người làm video, tôi muốn biết câu nào đáng ngờ để không phải đọc lại hết. | Mỗi video có điểm chất lượng. Câu nghi ngờ được đánh dấu kèm lý do. | P1 | F-05 |

### Bước 2: Dịch

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-09 | Là người làm video, tôi muốn dịch một video sang nhiều thị trường. | Mỗi thị trường có một SRT riêng, giữ mốc giờ gốc. | P0 | F-06 |
| US-10 | Là người làm video, tôi muốn bản dịch vừa thời lượng câu nói để giọng đọc không bị dồn. | Độ dài mỗi câu dựa trên thời lượng câu và số ký tự/giây của thị trường. Câu quá dài có thể được rút gọn. | P1 | F-06 |
| US-11 | Là người làm video, tôi muốn tên nhân vật và địa danh luôn được dịch giống nhau. | Quản trị viên thêm được thuật ngữ cho mọi thị trường hoặc một thị trường. Quy tắc của thị trường được ưu tiên. App tự lập bảng nhân vật cho từng video và dùng trong cả bản dịch. Tôi sửa được bảng. | P1 | F-07 |
| US-12 | Là người làm video, tôi muốn đối chiếu bản gốc với các bản dịch. | Xem từng thị trường hoặc nhiều thị trường cạnh nhau. Tải được SRT gốc, SRT có nhãn người nói và SRT dịch. | P1 | F-08 |
| US-13 | Là người làm video, tôi muốn việc dịch vẫn tiếp tục khi một nhà cung cấp lỗi. | App chuyển sang nhà cung cấp kế tiếp đã cấu hình. Đoạn trả về sai ngôn ngữ được dịch lại một lần, vẫn sai thì báo lỗi và không lưu. | P1 | F-06 |

### Bước 3: Giọng đọc

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-14 | Là người làm video, tôi muốn nhân vật nam và nữ có giọng khác nhau mà không phải gán từng câu. | App tự đề xuất giọng nam/nữ. Câu chưa chắc được đánh dấu để nghe lại. | P0 | F-09 |
| US-15 | Là người làm video, tôi muốn sửa lời đọc và giọng trước khi tạo âm thanh. | Sửa lời, đổi giọng, tách câu, nghe đoạn gốc và xác nhận từng câu. App cảnh báo khi rời đi mà chưa lưu. | P0 | F-10 |
| US-16 | Là người làm video, tôi muốn giọng đọc tự nhiên và liền mạch. | Các dòng ngắn liền nhau của cùng nhân vật được đọc như một câu (OmniVoice). Không có tiếng rè hay lách tách nghe thấy được. | P1 | F-11 |
| US-17 | Là người làm video, tôi muốn chạy tiếp việc tạo giọng bị gián đoạn. | Câu đã tạo được dùng lại, tiến độ hiện số câu đã xong. | P1 | F-11 |
| US-18 | Là người làm video, tôi muốn nghe và tải riêng file giọng đọc. | Nghe được trong app và tải được MP3 của từng thị trường. | P1 | F-11 |

### Bước 4: Xuất video

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-19 | Là người làm video, tôi muốn thay lời gốc nhưng giữ nhạc nền. | Video cuối có giọng mới trên nhạc nền gốc. Chỉnh được âm lượng từng phần. | P0 | F-12 |
| US-20 | Là người làm video, tôi muốn chữ gốc được che và phụ đề dịch hiện đúng chỗ. | Vùng che theo vùng phụ đề của từng video. Phụ đề mới nằm trong vùng đó. Tắt che được cho từng video. | P0 | F-13 |
| US-21 | Là người làm video, tôi muốn xem thử trước khi xuất cả video dài. | Tạo được đoạn 10 giây hoặc một khung hình tại thời điểm tự chọn, theo cấu hình đang chọn. | P1 | F-14 |
| US-22 | Là người làm video, tôi muốn có bản dọc cho video ngắn. | Chọn giữ tỷ lệ gốc hoặc 9:16, với viền đen, cắt bớt hoặc nền mờ. Đặt riêng được cho từng video. | P2 | F-15 |
| US-23 | Là người làm video, tôi muốn chọn tách âm nhanh hay kỹ cho từng video. | Chọn 2 lớp hoặc 3 lớp ở bước 4. Nếu tách 3 lớp không chạy được, app dùng 2 lớp và vẫn xuất video. | P2 | F-12 |
| US-24 | Là người làm video, tôi muốn xem và tải video hoàn chỉnh theo từng thị trường. | Xem được trong app và tải được MP4 của từng thị trường. | P0 | F-15 |

### Nghiên cứu, cấu hình và vận hành

| Mã | User story | Tiêu chí nghiệm thu | Ưu tiên | Chức năng |
| --- | --- | --- | --- | --- |
| US-25 | Là người làm video, tôi muốn biết video nào của một kênh đang lên nhanh. | Quét nhiều kênh một lượt. Xếp hạng theo view/giờ, tổng view, tương tác hoặc mới nhất. | P2 | F-16 |
| US-26 | Là người làm video, tôi muốn đọc và tải kịch bản của các video đó. | Đọc, tìm từ khóa, sao chép, tải TXT từng video hoặc ZIP cả danh sách. | P2 | F-16 |
| US-27 | Là người làm video, tôi muốn cấu hình mỗi thị trường một lần rồi dùng lại. | Người làm video lưu được tốc độ đọc, hệ số độ dài, câu cao trào và giọng nam/nữ. Quản trị viên lưu ngôn ngữ và ghi chú dịch. | P0 | F-17 |
| US-28 | Là người làm video, tôi muốn biết chi phí dịch vụ mỗi ngày. | Xem được chi phí và số lượt gọi trong 7, 14 hoặc 30 ngày. | P1 | F-18 |
| US-29 | Là người làm video, tôi muốn biết việc nào đang chạy, xong hay lỗi. | Tiến độ tự cập nhật. Nhật ký lọc được theo bước và trạng thái, có chi tiết lỗi. Hủy và thử lại được. | P0 | F-19 |
| US-30 | Là người làm video, tôi muốn vẫn dùng được máy trong lúc app xử lý. | Có ba chế độ Tối đa, Cân bằng, Nhẹ; lựa chọn chỉ áp dụng cho máy đó. | P1 | F-20 |
| US-31 | Là quản trị viên, tôi muốn dọn ổ đĩa mà không lo xóa nhầm. | Xem trước dung lượng thu hồi. Mục đã dọn vào thùng rác và khôi phục được trong thời gian lưu giữ. Riêng nút "Dọn cache" xóa hẳn file tạm và bộ nhớ đệm, không khôi phục được, và không chạy khi có video đang xử lý. | P1 | F-21 |
| US-32 | Là quản trị viên, tôi muốn chỉ người có tài khoản mới vào được app. | Không có đăng ký công khai. Chức năng dọn ổ đĩa chỉ mở cho quản trị viên. | P0 | F-22 |
| US-33 | Là người làm video không biết kỹ thuật, tôi muốn tự cài app trên máy mới. | Chép file cấu hình rồi bấm đúp một file là cài xong. Chạy lại chỉ bổ sung phần còn thiếu. | P1 | F-23 |
| US-34 | Là người làm video, tôi muốn đổi sang máy khác mà không phải tạo lại thị trường. | Đăng nhập máy khác thấy đủ thị trường và thuật ngữ. Giọng và tốc độ bắt đầu từ mức ban đầu, chỉnh lại được trên máy đó. | P1 | F-25 |
| US-35 | Là quản trị viên, tôi muốn xem việc của mọi máy ở một nơi. | Lịch sử công việc gộp từ các máy, tìm được theo tên máy, tên video hoặc người chạy. | P1 | F-19 |
| US-36 | Là người làm video, tôi muốn chọn từng file của video để xóa, để làm lại một bước hoặc lấy lại chỗ trống mà không mất cả video. | Thấy danh sách file kèm dung lượng. Chọn file nào xóa file đó, bước tương ứng về "chưa làm". Không chọn hoặc chọn hết thì xóa cả video. Không xóa được khi video đang xử lý. | P1 | F-02 |
| US-37 | Là người làm video, tôi muốn dịch file SRT có sẵn sang nhiều thị trường mà không cần video. | Thả tối đa 20 file vào là lên danh sách ngay, chọn thị trường riêng cho từng file rồi dịch. Mỗi thị trường có tiến độ riêng, dừng và dịch lại được. Xem câu gốc cạnh bản dịch, tải SRT. Số dòng bằng file gốc. File hỏng được báo tên và lý do, không chặn file khác. | P1 | F-26 |

## 5. Chức năng

Tình trạng: **Có** là đang dùng được. **Cần kiểm chứng** là đã có code nhưng còn phần chưa thử thật.

### TransVoice

| Mã | Chức năng | Mô tả | Tình trạng |
| --- | --- | --- | --- |
| F-01 | Nhập video | Google Drive (chọn file hoặc quét link, tối đa 200 video mỗi lần quét), tải từ máy, quét thư mục dữ liệu. Mặc định tối đa 15 GB mỗi video. | Có |
| F-02 | Hàng đợi và chạy nối tiếp | Chọn bước và thị trường cho từng video hoặc cả nhóm. Tìm, lọc, đổi tên, hủy, thử lại, xóa cả video hoặc từng file. | Có |
| F-03 | Tạo phụ đề gốc | Bốn chế độ: chữ trên hình (mặc định), kết hợp chữ và giọng nói, giọng nói trên máy, giọng nói qua Groq. | Có |
| F-04 | Vùng đọc chữ | Tự dò vùng phụ đề. Khoanh tay, đọc thử, áp dụng cả lô. | Có |
| F-05 | Chấm điểm phụ đề | Điểm từng video, đánh dấu câu nghi ngờ, tùy chọn đọc lại câu điểm thấp. | Có |
| F-06 | Dịch theo thị trường | Chuỗi nhà cung cấp Claude, OpenAI, Gemini theo thứ tự tự chọn. Kiểm tra ngôn ngữ đầu ra, dùng lại phần đã dịch. | Có |
| F-07 | Bảng thuật ngữ | Từ gốc, bản dịch bắt buộc, phạm vi, phân biệt hoa thường, bật/tắt. | Có |
| F-08 | Đối chiếu phụ đề | So sánh gốc và bản dịch, một hoặc nhiều thị trường. Tải SRT. | Có |
| F-09 | Nhận diện người nói | Tách nhân vật, đoán giới tính, chấm câu cao trào. Chỉnh tay hoặc phân tích lại được. | Có |
| F-10 | Duyệt lời đọc | Sửa lời, đổi giọng, tách câu, bật/tắt cao trào, nghe đoạn gốc, xác nhận cảnh báo. | Có |
| F-11 | Tạo giọng đọc | OmniVoice (mặc định, dùng giọng mẫu), vina-tts (10 ngôn ngữ, giọng có sẵn) hoặc Gemini TTS. Chọn và lưu trên từng máy. Kiểm tra chất lượng, chạy tiếp phần dở, xuất MP3. | Có |
| F-12 | Tách và trộn âm | 2 lớp (nhanh) hoặc 3 lớp (kỹ). Chỉnh âm lượng nhạc nền, hiệu ứng, thoại gốc, giọng lồng. | 2 lớp: Có. 3 lớp: Cần kiểm chứng (chưa nghe duyệt chỗ ghép) |
| F-13 | Che chữ gốc và ghi phụ đề | Làm mờ, dải đen, xóa bằng AI hoặc không che. Chỉnh cỡ chữ, font và vị trí. | Làm mờ, dải đen: Có. Xóa bằng AI: Cần kiểm chứng (chưa chạy với model thật) |
| F-14 | Xem nhanh | Đoạn 10 giây hoặc một khung hình. | Có |
| F-15 | Xuất video | MP4 theo thị trường, tỷ lệ gốc hoặc 9:16, chỉnh tốc độ video. Xem và tải trong app. | Có |

### Nghiên cứu, cấu hình và vận hành

| Mã | Chức năng | Mô tả | Tình trạng |
| --- | --- | --- | --- |
| F-16 | Nghiên cứu kênh YouTube | Tối đa 20 kênh mỗi lượt, 200 video mỗi kênh; giữ lại tối đa 10 video dài từ 60 giây. Đọc và tải kịch bản. | Có, **chưa đạt US-25** (xem mục 8) |
| F-17 | Thị trường | Ngôn ngữ, ký tự/giây, tốc độ đọc (0,5 đến 2 lần), ghi chú dịch, giọng mẫu nam/nữ từ thư viện hoặc tự tải lên. Prompt dịch dùng chung và xem trước. Cả nhóm dùng chung, chỉ quản trị viên được thêm, xóa và sửa mã, tên, ngôn ngữ, ghi chú, prompt chung. | Có |
| F-18 | Chi phí | Thống kê theo ngày và theo model. Số tiền là ước tính theo đơn giá trong cấu hình. | Có, đơn giá OpenAI và Gemini cần đối chiếu |
| F-19 | Tiến độ và nhật ký | Trạng thái tự cập nhật, bảng giám sát CPU, ổ đĩa và việc đang chạy, lịch sử và chi tiết lỗi. | Có |
| F-20 | Phần cứng và kiểm tra máy | Ba chế độ sử dụng máy. Đo máy để gợi ý bộ mã hóa và số video chạy cùng lúc. | Có |
| F-21 | Dọn ổ đĩa | Báo cáo dung lượng, xem trước, thùng rác, dọn tự động, nút dọn cache (xóa hẳn, không qua thùng rác). Mặc định giữ dữ liệu trung gian 72 giờ, thùng rác 7 ngày. | Có |
| F-22 | Tài khoản | Đăng nhập bằng email và mật khẩu, hai quyền. Kết nối và ngắt Google Drive. | Có |
| F-23 | Cài đặt và khởi động | `setup-nozvi.bat` và `start-nozvi.bat`. | Cần kiểm chứng (chưa thử bản mới nhất trên máy mới hoàn toàn) |
| F-24 | Giao diện tối và sáng | Mặc định tối, lưu theo máy. | Có |
| F-25 | Dùng nhiều máy | Thị trường, thuật ngữ, nhà cung cấp và prompt dịch dùng chung. Giọng, tốc độ đọc và khóa dịch vụ riêng từng máy. Mỗi máy chỉ nhận việc của mình. | Có, khi dùng giọng từ thư viện chung |
| F-26 | Dịch file SRT riêng | Trang riêng, không cần video. Cùng prompt, thuật ngữ và nhà cung cấp với F-06. Mỗi file tối đa 5 MB, 3 thị trường chạy cùng lúc. Có bảng chi phí dịch (tổng video và SRT), chi phí từng file và nhật ký riêng. | Có |

## 6. Yêu cầu phi chức năng

| Nhóm | Yêu cầu |
| --- | --- |
| **Ổn định** | Hủy hoặc gián đoạn không làm mất phần đã xong. Câu không tạo được tiếng thì để im lặng kèm cảnh báo, không dừng cả video. |
| **Đúng kết quả** | Không lặng lẽ thay bằng kết quả sai: không nạp được giọng mẫu hoặc dịch sai ngôn ngữ thì dừng và báo lỗi. |
| **Bảo mật** | Phải đăng nhập mới dùng được dữ liệu. Khóa dịch vụ chỉ nằm trên từng máy, giao diện chỉ cho biết đã có hay chưa. |
| **Dữ liệu** | Video và file kết quả nằm trên máy xử lý. Riêng phần cần dịch vụ ngoài sẽ được gửi đi: phụ đề khi dịch, âm thanh khi dùng Groq, lời đọc khi dùng Gemini TTS. |
| **Phần cứng** | Windows 10/11 64-bit, trống ít nhất 20 GB chưa tính video. Nên có card NVIDIA. Không có card thì đọc chữ chậm hơn và giọng đọc dùng vina-tts hoặc Gemini. |
| **Giao diện** | Tiếng Việt tự nhiên, không lộ thuật ngữ nội bộ, không emoji. |

**Tốc độ đã đo** trên máy có RTX 5060 Ti 16 GB, dùng để tham khảo, không phải cam kết:

| Việc | Kết quả |
| --- | --- |
| Tách âm 2 lớp, video 2 giờ | Khoảng 8,4 phút (ước tính từ đoạn 2 phút) |
| Tách âm 3 lớp, video 88 phút | 61 phút |

## 7. Chỉ số thành công (đề xuất)

App chưa đặt mục tiêu bằng số. Nên theo dõi các chỉ số sau rồi mới chốt ngưỡng:

| Chỉ số | Cho biết |
| --- | --- |
| Tỷ lệ video đi từ nhập đến MP4 mà không gặp lỗi | Độ ổn định |
| Thời gian xử lý cho mỗi phút video, theo từng bước | Bước nào đang chậm |
| Tỷ lệ câu phải sửa tay ở bước 3 | Chất lượng dịch và nhận diện người nói |
| Tỷ lệ câu phải đọc nhanh hơn 1,5 lần | Độ tự nhiên. Mốc đã đo: 5,4% trên một video tiếng Hàn |
| Chi phí dịch vụ cho mỗi phút video | Hiệu quả chi phí |

## 8. Rủi ro và giới hạn chính

Danh sách đầy đủ ở [STATUS.md](STATUS.md).

- **Cấu hình chung áp dụng cho mọi máy.** Quản trị viên sửa thì mọi máy đổi theo, nên cần báo nhau trước khi đổi.
- **"Kiểm tra máy" luôn áp dụng cho máy đang chạy app.** Mỗi máy giữ kết quả và bộ mã hóa riêng, các tài khoản dùng chung máy thấy cùng kết quả.
- **Các máy có thể chạy khác phiên bản.** Mỗi máy phải tự cập nhật code. Quên cập nhật thì kết quả có thể khác nhau, và giọng mới thêm vào thư viện chưa có trên máy đó. Đã chọn giọng mà máy thiếu file thì app dừng và báo.
- **Cùng một video, hai máy có thể ra kết quả khác nhau** cả về giọng và độ dài bản dịch, vì giọng, tốc độ và số ký tự/giây là riêng từng máy.
- **Khóa dịch vụ nằm trên từng máy.** Máy thiếu khóa của nhà cung cấp đang chọn thì không chạy được bước đó. Khi có người nghỉ hoặc mất máy, cần đổi khóa và tắt tài khoản.
- **Nghiên cứu kênh xếp hạng thiếu.** App chỉ giữ 10 video có view/giờ cao nhất rồi mới sắp lại, nên chọn Top 20 hoặc 50 vẫn chỉ có 10, và xếp theo tổng view, tương tác hay mới nhất có thể bỏ sót video.
- **Phụ đề gốc đổi vị trí giữa video có thể bị cắt chữ.** Vùng đọc áp dụng cho cả video, nên vùng khoanh sát chữ ở một cảnh có thể cắt mất chữ ở cảnh khác. Cần đọc thử ở nhiều cảnh trước khi chạy.
- **Đồ vật có thể bị đọc thành một chữ Hán**, ví dụ cúc áo thành "福". App đã tự bỏ chữ cái Latin đơn lẻ, chữ Hán đơn thì phải xóa tay.
- **Điểm phụ đề là điểm trung bình cả video**, nên video điểm cao vẫn có thể có một đoạn sai. Cần xem các câu bị đánh dấu.
- **Bản dịch làm trước ngày 2026-12-28 có thể lệch dòng** ở vài đoạn 15-35 câu, vì model gộp câu. App đã tự phát hiện và dịch lại, bản cũ cần dịch lại bằng tay.
- **Tách 3 lớp chậm** và chiếm card đồ họa suốt quá trình, giọng đọc của video khác phải chờ.
- **Kiểm tra ngôn ngữ dựa vào chữ viết**, nên không phân biệt được hai ngôn ngữ cùng dùng chữ Latin, ví dụ Anh và Indonesia.
- **Đoán giới tính có thể sai** khi có nhạc nền, cần nghe và duyệt lại.
- **Video xử lý bằng bản cũ không tự cập nhật.** Bản sửa lỗi âm thanh chỉ có tác dụng khi tạo giọng và xuất lại.
- **Phụ thuộc dịch vụ ngoài** về giá, giới hạn lượt gọi và thay đổi model.
- **Tiếng Việt chưa có giọng nam** trong thư viện chung, chỉ có 1 giọng nữ. Cần thêm giọng nam thì US-14 mới đạt cho thị trường Việt Nam.
- **Giọng nữ tiếng Việt có nguồn ghi là `vbee-clone`** trong `voices/omnivoice/vi/voices.json`. Cần kiểm tra quyền sử dụng trước khi dùng cho video kiếm tiền.
- **Giọng của vina-tts là giọng máy.** Giấy phép yêu cầu cho người nghe biết điều này và cấm giả giọng người thật. Người đăng video phải tự ghi chú.
- **Bản quyền và giấy phép** của video nguồn, giọng mẫu và model chưa được rà soát. Dùng nội bộ vẫn có thể bị coi là thương mại nếu video làm ra để kiếm tiền.

## 9. Điểm cần xác nhận

| # | Câu hỏi | Ảnh hưởng tới |
| --- | --- | --- |
| 1 | Mức ưu tiên P0, P1, P2 có đúng không? | Thứ tự làm việc |
| 2 | Chỉ số nào quan trọng nhất và ngưỡng bao nhiêu là đạt? | Mục 7 |
