# Cài NOZVI Studio trên máy mới

Không cần gõ lệnh nào. Chỉ cần tải mã nguồn, chép một file cấu hình và bấm đúp một file.

## Máy cần có

- Windows 10 hoặc 11, bản 64-bit.
- Mạng Internet cho lần cài đầu.
- Ổ đĩa trống ít nhất 20 GB, chưa tính video sẽ xử lý.
- Card NVIDIA là không bắt buộc, nhưng nên có. Có card thì đọc chữ trên hình và tạo giọng đọc OmniVoice chạy bằng GPU. Không có card thì app vẫn chạy, nhưng đọc chữ chậm hơn và giọng đọc dùng vina-tts hoặc Gemini.

Không cần cài trước Python, Node.js hay FFmpeg. Bước cài đặt tự tải đúng phiên bản vào trong thư mục dự án.

## Bước 1: Tải mã nguồn

Chọn một trong hai cách:

- **Có GitHub Desktop hoặc Git:** clone `nozvi-studio/NOZVI-YOUTUBE-AI`, nhánh `dev`.
- **Không có Git:** trên trang GitHub của dự án, bấm **Code**, chọn **Download ZIP**, rồi giải nén.

Nên đặt thư mục ở đường dẫn ngắn, ví dụ `C:\NOZVI-YOUTUBE-AI`. Không đặt trong OneDrive: OneDrive đồng bộ hàng chục nghìn file thư viện, làm cài đặt chậm và dễ lỗi.

## Bước 2: Chép file `.env`

File `.env` chứa khóa đăng nhập và khóa các dịch vụ dịch, đọc. File này **không có trên GitHub** và không được gửi công khai.

1. Xin file `.env` từ quản trị viên.
2. Chép vào thư mục gốc của dự án, cùng chỗ với `setup-nozvi.bat`.

Nếu quên bước này, bước 3 vẫn cài xong mọi thứ. Cuối cùng nó sẽ báo thiếu `.env` và chỉ đúng chỗ cần chép file vào.

## Bước 3: Bấm đúp `setup-nozvi.bat`

- Trước khi tải, script kiểm tra ổ đĩa còn đủ chỗ (20 GB cho lần đầu với card NVIDIA, 10 GB nếu không có card), có kết nối tới các trang cần tải, và driver NVIDIA đủ mới (từ 570.65). Thiếu điều kiện nào thì dừng ngay và báo cách xử lý. Driver cũ thì vẫn cài, nhưng cài bản CPU.
- Lần đầu mất khoảng 10 đến 30 phút, tùy tốc độ mạng. Máy có card NVIDIA tải thêm khoảng 3 GB thư viện và 3,3 GB model giọng đọc OmniVoice.
- Cài xong, app tự khởi động trong **một cửa sổ** tên "NOZVI Studio", và trình duyệt tự mở `http://localhost:5173`.

Nếu Windows hiện cảnh báo "Windows protected your PC", bấm **More info** rồi **Run anyway**. Cảnh báo này xuất hiện vì file tải từ Internet về.

## Những lần sau

| Việc | Làm gì |
| --- | --- |
| Mở app | Bấm đúp `start-nozvi.bat`. Chỉ có một cửa sổ, các phần khác chạy ẩn, trình duyệt tự mở |
| Vừa cập nhật mã nguồn mới | Bấm đúp lại `setup-nozvi.bat`. Phần đã cài sẽ được bỏ qua, chỉ cài phần thay đổi. Mỗi lần chạy, setup cũng so thư viện Python đã cài với danh sách cần có, thiếu thì tự cài bổ sung |
| Tắt app | Nhấn Q trong cửa sổ "NOZVI Studio", hoặc đóng cửa sổ đó. Mọi phần chạy ẩn tắt theo |
| Xem log khi có lỗi | Thư mục `logs`: mỗi phần một file (`backend.log`, `worker.log`, `frontend.log`...). Lần chạy trước nằm ở file `.prev.log` |

Nếu một phần của app dừng giữa chừng, cửa sổ chính báo tên phần đó và in vài dòng cuối của log.

Model giọng đọc OmniVoice và model nhận dạng giọng nói (Whisper, khoảng 1,6 GB) được tải sẵn khi cài. Model Whisper được tải sau khi đã có `.env`, vì `.env` quyết định tên model và chỗ lưu. Lần đầu xử lý video, app tải thêm các model nhỏ còn lại (phân biệt người nói, nhận giới tính, tách 2 lớp).

## Bước cài đặt làm những gì

Mọi thứ được cài **bên trong thư mục dự án**. Máy không bị cài thêm gì, PATH và registry không đổi. Muốn gỡ thì chỉ cần xóa thư mục.

| Thành phần | Chỗ cài | Ghi chú |
| --- | --- | --- |
| Node.js 26.15.0 | `.runtime\node` | Bỏ qua nếu máy đã có Node.js 22 trở lên. Có kiểm tra mã SHA-256 |
| Python 3.12.10 | `.runtime\python-3.12.10` | Có kiểm tra mã SHA-256 |
| Thư viện Python | `.venv` | Gồm backend và đọc chữ trên hình. Máy NVIDIA thêm PyTorch CUDA, OmniVoice và ONNX Runtime GPU |
| Gói giao diện | `node_modules` | Cài đúng phiên bản theo `package-lock.json` |
| FFmpeg | `tools\ffmpeg` | Lấy từ máy nếu đã có, nếu không thì tải về và kiểm tra mã SHA-256 |
| Font phụ đề | `backend\assets\fonts` | Có kiểm tra mã SHA-256 |
| Model giọng đọc OmniVoice | `models\omnivoice` | Chỉ máy có card NVIDIA. Đúng phiên bản đã thử, có kiểm tra mã SHA-256 |
| vina-tts | `tools\vina-tts`, `models\vina` | Giọng đọc 10 ngôn ngữ, chạy bằng CPU. Khoảng 235 MB trên ổ đĩa. Lần đầu mất thêm khoảng 5 phút. Cài lỗi thì app vẫn chạy với OmniVoice hoặc Gemini |
| Model nhận dạng giọng nói (Whisper) | Theo `FASTER_WHISPER_DOWNLOAD_ROOT` trong `.env`, để trống thì bộ nhớ đệm chung của máy | Chỉ tải khi chưa có |

Bước cài đặt không đụng tới cơ sở dữ liệu, không chạy migration. Nó chỉ sửa `.env` trong một trường hợp: chạy `-Sep3` mà `.env` chưa có dòng `AUDIO_SEP3_API_URL` thì thêm dòng đó vào cuối file. Các dòng khác giữ nguyên.

## Chuyển máy sang cơ sở dữ liệu mới

Chỉ làm khi quản trị viên báo đã chuyển. Làm đúng thứ tự:

1. Chờ mọi video chạy xong, rồi đóng cửa sổ app.
2. Cập nhật mã nguồn (`git pull`, hoặc tải bản ZIP mới), rồi bấm đúp `setup-nozvi.bat`.
3. Mở `.env`, thay ba dòng bằng giá trị quản trị viên gửi: `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `DATABASE_URL`. Nếu file có dòng `SUPABASE_URL` hoặc `SUPABASE_JWT_SECRET` không bắt đầu bằng `#` thì thay luôn hai dòng đó. Nếu có dòng `VITE_SUPABASE_PUBLISHABLE_KEY` thì thay cả dòng này, vì app ưu tiên nó.
4. **Giữ nguyên** `TOKEN_ENCRYPTION_KEY`. Đổi dòng này thì phải kết nối lại Google Drive.
5. Mở app và đăng nhập lại bằng email và mật khẩu cũ. Video, lời đọc đã sửa và giọng đã chọn trên máy vẫn còn.

Cửa sổ app báo `May nay dang ket noi co so du lieu cu` nghĩa là bước 3 chưa đúng.

## Cài thêm: tách giọng, nhạc và tiếng động (3 lớp)

Phần này không có sẵn khi bấm đúp `setup-nozvi.bat`, vì nặng và chỉ chạy được trên máy có card NVIDIA. Cần thêm vài GB ổ đĩa trống. Máy không có card NVIDIA (hoặc driver quá cũ) thì script báo và bỏ qua.

1. Mở PowerShell trong thư mục dự án, chạy:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File setup\install.ps1 -Sep3
   ```

2. Chờ cài xong. Phần này nằm riêng trong thư mục `.venv-gpu-audio`, không ảnh hưởng `.venv`. Chạy lại lệnh trên thì phần đã cài được bỏ qua.

Setup tải sẵn model tách giọng vào `models\audio-sep3` (khoảng 640 MB) và model lọc sạch sâu (khoảng 320 MB), rồi tự thêm dòng `AUDIO_SEP3_API_URL=http://127.0.0.1:8882` vào `.env` nếu chưa có. Có dòng này, `start-nozvi.bat` tự bật phần tách 3 lớp cùng với app. Nếu `.env` đã có dòng này với địa chỉ khác (ví dụ tách 3 lớp chạy ở máy khác), setup để nguyên.

## Khi gặp lỗi

| Thông báo | Cách xử lý |
| --- | --- |
| `CON THIEU FILE .env` | Làm bước 2, rồi bấm đúp lại `setup-nozvi.bat` |
| `O C: con ... GB trong, can it nhat ...` | Dọn bớt ổ đĩa, hoặc chuyển thư mục dự án sang ổ khác còn trống, rồi chạy lại |
| `Khong ket noi duoc: ...` | Mạng, proxy hoặc tường lửa đang chặn trang được nêu. Mở cho các trang đó rồi chạy lại |
| `... co driver ..., can tu 570.65` | Cập nhật driver NVIDIA, rồi bấm đúp lại `setup-nozvi.bat` để chuyển sang bản GPU |
| `Checksum ... khong khop` | File tải về bị hỏng hoặc bị chặn. Kiểm tra mạng hoặc phần mềm diệt virus, rồi chạy lại |
| Lỗi khi tải (timeout, không kết nối được) | Kiểm tra mạng rồi chạy lại. Phần đã tải xong được giữ lại |
| `ONNX Runtime chua chay duoc tren CUDA` | Cập nhật driver NVIDIA bản mới. App vẫn chạy, nhưng đọc chữ dùng CPU |
| `Khong tim thay thu muc model OmniVoice` (trong log OmniVoice) | Thiếu model giọng đọc. Bấm đúp lại `setup-nozvi.bat` để tải. Nếu máy không có card NVIDIA, xóa dòng `OMNIVOICE_MODEL_ID` trong `.env` |
| `Model omnivoice tai ve khong khop ma kiem tra` | File tải về bị hỏng. Chạy lại `setup-nozvi.bat`, phần đã đúng được giữ lại |
| `vina-tts chua duoc cai` khi mở app, hoặc bước Giọng đọc ghi "chưa chạy trên máy này" | Bấm đúp lại `setup-nozvi.bat` để cài phần còn thiếu, rồi mở lại app. Nếu đã cài mà vẫn báo, xem `logs\vina.log` |
| App mở nhưng không đăng nhập được | File `.env` sai hoặc đã cũ. Xin lại bản mới từ quản trị viên |
| Cửa sổ ghi `dang chay san (khong do cua so nay quan ly)` | Một bản app khác đang chạy và giữ cổng đó. Cửa sổ này không tắt được bản kia. Tắt bản kia (hoặc khởi động lại máy) rồi mở lại |

Muốn cài lại từ đầu thì xóa thư mục `.runtime`, `.venv` và `node_modules`, rồi bấm đúp `setup-nozvi.bat`.

Máy có card NVIDIA nhưng muốn cài bản CPU (bản nhẹ hơn): xem phần chạy `setup\install.ps1 -CpuOnly` trong [README.md](README.md).
