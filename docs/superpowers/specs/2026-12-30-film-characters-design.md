# Bảng nhân vật theo bộ phim: thiết kế

**Trạng thái:** người dùng đã duyệt (2026-12-30). **Đã thay cùng ngày:** người dùng bỏ bộ phim và bước duyệt, mỗi video một bảng tự lập. Cách làm hiện tại: `docs/decisions.md`. Phần dưới chỉ còn để tra lịch sử (commit `264c770`). Nhánh `feat/film-characters`, làm sau `feat/activity-log` và `feat/shared-config-lock`.

## Vì sao

App chia phụ đề thành từng đoạn 50 câu và dịch song song, đoạn này không biết đoạn kia dịch thế nào. Tên nhân vật và cách xưng hô vì vậy hay bị lệch, trong một tập và giữa các tập. Prompt có dặn "theo bảng nhân vật nếu có" nhưng chưa có gì tạo ra bảng đó.

**Mục tiêu:** AI tự lập bảng tên và xưng hô, người làm phim duyệt một lần ở tập đầu, mọi đoạn và mọi tập sau dùng chung.

**Không được:** làm chậm hay đổi kết quả của video không chọn bộ phim; tự ghi đè bảng người dùng đã sửa.

## Đã chốt với người dùng (2026-12-30)

- Có bước duyệt và lưu theo bộ phim (hướng 2), không phải chỉ tự động cho từng video (hướng 1).
- Một bộ phim do một người làm hết các tập. Vì vậy bảng lưu trên máy, thành viên tự sửa, không cần nâng cấp database chung.
- Bảng nằm trong app, kèm file bản sao mở được bằng Excel. File nằm ngay trong thư mục của video, không tạo thư mục mới.

## Người dùng thấy gì

1. **Nhập video:** có thêm ô "Bộ phim", chọn bộ có sẵn hoặc gõ tên mới, cho từng video hoặc cả nhóm đang chờ gửi. Để trống thì video chạy như hiện nay. Ô này cũng có trong danh sách video ở bước 1 và bước 2, cho video đã có trên máy.
2. **Tập đầu của bộ:** tách phụ đề xong, AI lập bảng rồi dừng. Bước 2 hiện "Chờ duyệt nhân vật" và nút mở bảng.
3. **Bảng nhân vật**, mỗi thị trường một bảng, vì tên và cách xưng hô khác nhau theo ngôn ngữ:

| Tên gốc | Tên dịch | Giới tính | Xưng hô |
| --- | --- | --- | --- |
| 林动 | Lâm Động | Nam | Gọi 青竹 là "muội", xưng "huynh" |
| 青竹 | Thanh Trúc | Nữ | Gọi 林动 là "huynh", xưng "muội" |

   Sửa, thêm, xóa được từng dòng. Nút "Lưu", thêm "Duyệt và dịch" khi có tập đang chờ. Mở được bảng trước khi dịch tập nào; đã lưu sẵn bảng thì tập đầu không dừng nữa.
4. **Các tập khác gửi cùng lúc** hiện "Chờ duyệt nhân vật" theo. Duyệt xong, tất cả tự dịch tiếp, rồi tự sang giọng đọc và xuất video nếu đã chọn.
5. **Tập sau:** không dừng. Nhân vật mới được thêm vào bảng và đánh dấu "Mới" cho tới khi người dùng lưu bảng.
6. **File bản sao:** `data/<video>/<video>.<mã thị trường>.csv`, cạnh video và SRT, ví dụ `data/Tap 01/Tap 01.VN.csv`. Mỗi tập có một thư mục riêng, nên thư mục của tập nào cũng có một bản, nội dung giống nhau là cả bảng của bộ phim. App ghi lại ở mọi tập mỗi khi bảng đổi. Nút "Nhập bảng" đọc một file CSV vào cửa sổ, người dùng xem rồi bấm Lưu.
7. Sửa bảng sau khi đã dịch thì bản dịch cũ giữ nguyên. Muốn áp dụng thì bấm "Dịch lại".

## Quy tắc

- **Thứ tự ưu tiên:** thuật ngữ của quản trị viên, rồi bảng nhân vật, rồi AI tự chọn. Lúc lập bảng, AI được đưa sẵn các thuật ngữ có trong tập để điền đúng ngay.
- **AI chỉ thêm, không sửa** dòng đã có trong bảng đã duyệt. Tên gốc đã có thì bỏ qua. Dòng người dùng đã xóa cũng không tự thêm lại.
- **Quyền:** ai được cấp thị trường thì xem và sửa bảng của thị trường đó. Các tài khoản dùng chung máy thấy chung bảng, như danh sách video.
- **Chỉ gửi những dòng có tên xuất hiện trong tập** vào prompt. Thêm nhân vật mới ở tập 20 vì vậy không làm tập 1 mất phần dịch đã lưu tạm.
- **Dịch lại một tập** không lập bảng lại, trừ khi phụ đề gốc đã đổi.
- **AI lỗi khi lập bảng:** ở tập đầu thì báo lỗi, bấm dịch lại được. Ở tập sau thì dịch với bảng hiện có và ghi cảnh báo, không dừng.
- **Không tìm thấy nhân vật nào:** không dừng, dịch luôn.
- **Bảng trong app là bản chính.** Sửa file CSV không có tác dụng cho tới khi nhập lại. Excel đang giữ file của tập nào thì app vẫn lưu bảng, báo chưa ghi được file đó và ghi lại ở lần đổi sau. Đổi tên video thì file đổi tên theo, xóa video thì file mất theo nhưng bảng trong app vẫn còn.
- **File CSV mở bằng Excel không được chạy công thức:** ô bắt đầu bằng `=`, `+`, `-`, `@` được thêm dấu nháy đơn ở đầu, và bỏ đi khi nhập.
- **Nhập được file Excel lưu lại:** dấu phẩy, chấm phẩy hoặc tab; UTF-8 hoặc UTF-16. Kiểu khác thì báo cách lưu đúng, không đọc sai chữ.

## Cách làm

- **Lưu trữ:** SQLite trên máy. Bảng `films` (tên bộ phim, không phân biệt hoa thường) và bảng `film_characters`. Mỗi dòng của bảng sau ứng với một bộ phim và một thị trường, gồm danh sách nhân vật, trạng thái `none`, `review` hoặc `ready`, số phiên bản, các tập đã đọc, và quyền lập bảng có hạn giờ. `dub_tasks` thêm cột `film_id`.
- **Điểm chèn:** `srt_translator.run_task_translation`, nơi mọi đường dịch đều đi qua (tự động sau bước 1, bấm tay, dịch lại, đổi cấu hình video).
- **Lập bảng:** gọi AI qua chuỗi nhà cung cấp dịch sẵn có, với một công cụ trả về riêng. Phim dài thì chia phần và đọc lần lượt, phần sau nhận bảng của phần trước.
- **Chống lập trùng:** dịch tự động chạy ở tiến trình worker, dịch bấm tay chạy ở tiến trình API, nên khóa phải nằm trong SQLite, không phải trong bộ nhớ. Tập nào giành được quyền thì lập bảng, tập khác chờ. Quyền tự hết hạn nếu tiến trình chết giữa chừng, và lần khởi động sau chạy tiếp các tập đang chờ.
- **Trạng thái dịch mới:** `waiting_names`. Khởi động lại app không được coi nó là bị gián đoạn. Dừng, xóa hay đổi bộ phim của một video đang chờ phải làm được.
- **Duyệt:** kiểm tra số phiên bản để hai cửa sổ không ghi đè nhau. Các tập chờ được dịch lần lượt, không bung hết cùng lúc.
- **Chi phí:** ghi vào chi phí dịch như hiện nay, gắn với video và thị trường.

## Các hướng đã cân nhắc

| Hướng | Đánh đổi | |
| --- | --- | --- |
| Tự động cho từng video, không lưu | Ít việc nhất, nhưng tập 2 không biết tập 1 | |
| File CSV ở một thư mục riêng cho cả bộ phim | Chỉ có một file, nhưng thêm một thư mục lạ trong `data/` | |
| Chỉ lưu bằng file CSV | Nhiều tập ghi cùng lúc hoặc Excel giữ file thì mất dòng | |
| Lưu theo bộ phim, có duyệt, trên máy | Thêm giao diện. Đổi máy thì chép thư mục video sang rồi nhập file CSV trong đó | **Người dùng chọn** |
| Như trên nhưng lưu trên cloud | Chia một bộ cho nhiều người được, nhưng cần nâng cấp database và quy tắc ai được sửa | |

## Không làm trong lần này

- Mục Dịch SRT (dịch file riêng).
- Tự đọc lại file CSV khi file đổi.
- Tự đoán bộ phim từ tên file, chia sẻ bảng giữa các máy, giọng riêng cho từng nhân vật.

## Tôi tự quyết, người dùng có thể đổi

- Tập sau không dừng để duyệt nhân vật mới, chỉ đánh dấu.
- Trong Google Sheet và trang Nhật ký, video đang chờ duyệt vẫn hiện là đang chạy ở bước dịch.
- Tên bộ phim gõ sai thì đổi tên được. Chưa có nút xóa bộ phim.

## Giới hạn

- AI có thể đoán sai quan hệ, nhất là khi thân phận chỉ lộ ra ở tập sau. Bước duyệt là để bắt lỗi này.
- Xưng hô thay đổi theo từng giai đoạn quan hệ thì bảng chỉ ghi được quy tắc chính.
- Mỗi tập và mỗi thị trường tốn thêm lượt gọi AI để đọc toàn bộ phụ đề. Cần đo chi phí thật trên một phim trước khi dùng rộng.

## Cách biết là đạt

- Một tập dài hơn 100 câu: tên trong bảng được dịch giống nhau ở mọi đoạn.
- Hai tập gửi cùng lúc: chỉ có một bảng, duyệt một lần, cả hai dịch tiếp.
- Tập 3 có một nhân vật mới: không dừng, dòng mới có dấu "Mới", dòng cũ giữ nguyên.
- Video không chọn bộ phim: prompt giống hệt hiện nay.
- Lưu bảng, mở file bằng Excel, sửa, lưu, nhập lại: tiếng Việt và chữ Hán còn đúng.
- Tắt app lúc đang chờ duyệt rồi mở lại: vẫn đang chờ, duyệt xong dịch tiếp.
