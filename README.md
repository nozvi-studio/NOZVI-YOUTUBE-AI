# NOZVI-YOUTUBE-AI

An internal video translation and dubbing tool developed and used by Nozvi.

Ứng dụng web xử lý kịch bản YouTube và trích xuất phụ đề batch SRT qua Google Drive / Local TUS.

- **Sản phẩm làm gì, cho ai (PRD):** [docs/PRD.md](docs/PRD.md)
- **Tình trạng hiện tại:** [docs/STATUS.md](docs/STATUS.md)
- **Kiến trúc và lý do chọn:** [docs/architecture.md](docs/architecture.md), [docs/decisions.md](docs/decisions.md), [docs/nozvi-pipeline.md](docs/nozvi-pipeline.md)
- **Tiến độ theo nhánh:** [CHANGELOG.md](CHANGELOG.md)
- **Quy tắc cho AI coding agent:** [CLAUDE.md](CLAUDE.md)

## Cài trên máy Windows mới

Xem [SETUP.md](SETUP.md): chép file `.env` rồi bấm đúp `setup-nozvi.bat`. Script tự cài Node.js, Python, thư viện, FFmpeg và font vào trong thư mục dự án, xong thì khởi động app. Những lần sau chỉ cần bấm `start-nozvi.bat`.

Tùy chọn của `setup\install.ps1` (chạy bằng `powershell -ExecutionPolicy Bypass -File setup\install.ps1 <tùy chọn>`):
- `-CpuOnly`: không cài bản GPU, kể cả khi máy có card NVIDIA.
- `-Force`: cài lại mọi phần, không bỏ qua phần đã cài.

## Yêu cầu cài đặt

- **Docker (khuyến nghị):** Docker Engine `>= 24` và Docker Compose v2+.
- **Local Dev:** Python `>= 3.12`, Node.js `>= 22`, npm, `ffmpeg` và `ffprobe` trong `PATH`.
- **Dịch vụ ngoài:**
  - **Supabase Cloud:** PostgreSQL + Auth (dùng Session Pooler cổng `5432`).
  - **Google Cloud Console:** Bật `YouTube Data API v3`, `Google Drive API`, `Google Picker API`; cấu hình OAuth Consent Screen (`External`, `In Production`, dùng hai scope `https://www.googleapis.com/auth/drive.file` và `https://www.googleapis.com/auth/drive.readonly`); tạo OAuth Web Client ID và Browser API Key + Project Number (`VITE_GOOGLE_APP_ID`).
  - **Groq Cloud:** `GROQ_API_KEY`.

## Thiết lập ban đầu

1. **Tạo `.env`:** Sao chép mẫu từ `.env.example` (đã chú thích đầy đủ biến bắt buộc và tùy chọn) và sinh `TOKEN_ENCRYPTION_KEY`:

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

> Lưu ý: `DATABASE_URL` phải dùng Session Pooler cổng `5432` kèm `?sslmode=require` (không dùng cổng `6543`).

2. **Chạy migration cơ sở dữ liệu** (trước khi tạo tài khoản, vì hồ sơ chỉ được tạo cho tài khoản mới):

```bash
pip install -r backend/requirements.txt
alembic -c backend/alembic.ini upgrade head
```

> Migration bắt đầu lại từ `1001_baseline` và chỉ chạy trên project trống. App từ chối chạy với cơ sở dữ liệu trước mốc này.

3. **Supabase Auth:** Tắt đăng ký công khai (`Authentication -> Providers -> Email -> Allow new users to sign up = OFF`), tạo tài khoản quản trị viên đầu tiên trong `Authentication -> Users` và gán `role = 'admin'` trong bảng `public.profiles`.

### Chuyển dữ liệu từ project cũ

Đặt `NEW_DATABASE_URL` trong `.env` rồi chạy từ thư mục gốc. Project cũ chỉ được đọc. Không tạo tài khoản nào trên project mới trước khi chép:

```bash
python -m scripts.copy_to_new_supabase migrate   # tạo bảng trên project mới
python -m scripts.copy_to_new_supabase check     # chỉ đọc, xem sẽ chép gì
python -m scripts.copy_to_new_supabase copy      # chép trong một lần, lỗi thì hủy hết
python -m scripts.copy_to_new_supabase verify    # so lại hai bên
python -m scripts.copy_to_new_supabase reset --project-ref <mã project mới>   # xóa sạch project mới để chép lại
```

**Không chạy `reset` sau khi cả nhóm đã dùng project mới:** lệnh này xóa mọi dữ liệu và tài khoản ở đó.

Việc cần làm trên từng máy: xem mục "Chuyển máy sang cơ sở dữ liệu mới" trong [SETUP.md](SETUP.md).

### Phân quyền bằng Google Sheet

Quản trị viên quản lý tài khoản, thị trường của từng người và bật tắt thị trường trong một file Google Sheet. Cài một lần:

1. **Nâng cấp database:** đóng app trên mọi máy, chạy `alembic -c backend/alembic.ini upgrade head`, rồi cập nhật code trên các máy. Báo `lock timeout` nghĩa là còn máy đang mở app; chưa có gì thay đổi, đóng nốt rồi chạy lại. Thành viên đang có giữ nguyên mọi thị trường.
2. **Tạo Sheet:** tạo file Google Sheet mới, mở `Tiện ích mở rộng > Apps Script`, xóa code mẫu, dán toàn bộ `scripts/market_access_sheet.gs`, lưu và tải lại file Sheet. Để file riêng tư, chỉ chia sẻ cho quản trị viên: ai sửa được file thì đổi được quyền và mật khẩu của thành viên.
3. **Cài hàm trên Supabase:** mở `Edge Functions`, tạo hàm tên `market-access` bằng trình soạn thảo trên trang, dán toàn bộ `supabase/functions/market-access/index.ts` và deploy. Trong cài đặt của hàm, tắt mục kiểm tra JWT, vì hàm tự kiểm tra mã bí mật. Nếu trang không cho tắt, dùng CLI: `supabase functions deploy market-access --no-verify-jwt --project-ref <mã dự án>`.
4. **Nối hai bên:** trong Sheet, chọn `Phân quyền > Thiết lập`, dán địa chỉ hàm. Sheet hiện một mã bí mật; thêm nó vào phần Secrets của Edge Functions với tên `MARKET_ACCESS_SECRET`.
5. Chọn `Phân quyền > Tải danh sách`. Bỏ tick thị trường không muốn cấp rồi chọn `Áp dụng`.

Lần đầu nên thử với một tài khoản tạo riêng để thử. Sheet báo lỗi 401 thì mã bí mật chưa khớp hoặc mục kiểm tra JWT chưa tắt; báo không đọc được dữ liệu thì khóa của hàm chưa có quyền trên bảng `profiles` và `markets`.

**Theo dõi ai đang dùng máy nào:** chọn `Phân quyền > Tải theo dõi`, hoặc mở lại file. Trang `Máy` cho biết tài khoản nào đang đăng nhập trên máy nào; gõ tên dễ nhớ vào cột `Tên gọi`, không cần Áp dụng. Vừa mở file thì chờ tải xong rồi hãy gõ. Muốn sắp xếp thì chọn cả bảng, đừng sắp riêng cột `Tên gọi`. Trang `Công việc` và `Đăng nhập` chỉ để xem. Phần này cần database ở bản `1003_activity_log`. Nâng cấp từ bản trước thì dán lại cả `market_access_sheet.gs` và `index.ts`; địa chỉ hàm và mã bí mật giữ nguyên.

**Xem sự kiện giống trang Nhật ký của app:** trang `Sự kiện` hiện 200 sự kiện mới nhất, cập nhật cùng lúc với phần theo dõi. Bật tắt thị trường trong Sheet cũng được ghi vào Nhật ký của app. Phần này cần database ở bản `1004_sheet_events`. Làm theo thứ tự: một người chạy `alembic -c backend/alembic.ini upgrade head`, dán lại `index.ts` lên Supabase, dán lại `market_access_sheet.gs` vào Sheet. Không cần tắt app trên các máy.

Báo cho nhóm biết app có ghi lại đăng nhập và máy đang dùng.

Lộ mã bí mật: chạy lại `Thiết lập`, chọn tạo mã mới, dán mã mới lên Supabase.

## Chạy ứng dụng

Chỉ chạy **1 chế độ** tại một thời điểm trên cùng máy để tránh xung đột cổng và hàng đợi job.

### 1. Local Dev (Windows Native)

```bash
npm install
pip install -r backend/requirements.txt

# Terminal 1 - Backend API (:8000)
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend/app

# Terminal 2 - Media Worker
python -m backend.app.worker

# Terminal 3 - Frontend Vite (:5173)
npm run dev
```

- Giao diện: `http://localhost:5173`
- Swagger API Docs (`APP_ENV=development`): `http://127.0.0.1:8000/api/v1/docs`

#### Bảng nhân vật khi dịch

Trước khi dịch, app tự đọc nhân vật trong phụ đề và lập một bảng cho từng thị trường, dùng cho cả video và trang Dịch SRT. Bảng nằm cạnh bản dịch: `data/<video>/<video>.<mã thị trường>.csv` hoặc `data/_SRT/<tên>/<tên>.<mã thị trường>.csv`.

- Tên sai: mở file bằng Excel, sửa, lưu kiểu CSV UTF-8, rồi bấm **Dịch lại**.
- Xóa file thì lần dịch sau app lập lại bảng.
- Mỗi video có bảng riêng. Muốn tập sau dùng tên của tập trước thì chép bảng sang thư mục của tập sau, đổi tên cho khớp, sau khi tách phụ đề và trước khi dịch.

#### Phân biệt người nói và tạo bản đọc

Worker tự phân biệt người nói bằng 3D-Speaker CAM++ sau khi cài `backend/requirements.txt`. Lần đầu cần mạng để tải mô hình vào `data/.models/3dspeaker`. Worker kiểm tra SHA-256 trước khi sử dụng. Có thể cài thêm `backend/requirements-diarization.txt` trong môi trường riêng, đặt `DIARIZATION_PYTHON` và cấu hình quyền truy cập [Community-1](https://huggingface.co/pyannote/speaker-diarization-community-1) qua `HF_TOKEN` hoặc `DIARIZATION_MODEL`. Worker ưu tiên Community-1 khi có cấu hình và dùng CAM++ nếu Community-1 gặp lỗi.

Phụ đề có nhãn dùng hai vai đọc «Giọng nam» và «Giọng nữ». Hệ thống ưu tiên lựa chọn đã lưu, sau đó đề xuất vai từ cao độ của mẫu thoại và đo riêng những câu còn mơ hồ. Câu chưa đủ tín hiệu được đánh dấu để nghe lại. Trong `/tts`, đặt mã của hai giọng một lần cho thị trường. Có thể nghe đoạn gốc, sửa vai đọc hoặc tách câu trước khi tạo bản đọc. Khi chuyển bản rà soát cũ, hệ thống giữ lời dịch và mốc tách đã chỉnh.

API và worker TTS cần truy cập cùng thư mục `MEDIA_DATA_DIR`. Khi chọn TTS trong danh sách bước, bản dịch hoàn tất sẽ tự vào hàng đợi chuẩn bị lời thoại. Tại `/tts`, chọn video và thị trường, gán giọng và xác nhận cảnh báo trước khi tạo MP3. Giọng đọc mặc định dùng OmniVoice. Gemini TTS là lựa chọn thay thế, cần kết nối mạng và khóa API.

### 2. Local Docker Smoke-Test (`APP_ENV=development`)

```bash
docker compose config -q
docker compose up -d --build --remove-orphans
docker compose ps
docker compose logs -f web-api media-worker
docker compose down
```

- Giao diện: `http://localhost:8000`

### 3. Production VPS Linux (`APP_ENV=production` + Nginx TLS)

```bash
alembic -c backend/alembic.ini upgrade head
docker compose up -d --build --remove-orphans

# Cập nhật web-api không ngắt batch đang chạy trên worker
docker compose up -d --no-deps --build web-api
```

## Kiểm thử và Build

```bash
pip install -r backend/requirements-dev.txt   # Một lần, công cụ test và lint
python -m pytest backend/tests -v   # Backend unit, API & worker tests
lint-imports                        # Ranh giới giữa các module
npm test                            # Frontend unit tests & guardrails
npm run build                       # Frontend TypeCheck & production bundle
npm run test:e2e                    # Playwright Chromium E2E
```
