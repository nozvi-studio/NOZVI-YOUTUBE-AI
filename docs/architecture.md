# Kiến trúc

Bản đồ để tìm đúng chỗ. Chi tiết xử lý từng bước: [nozvi-pipeline.md](nozvi-pipeline.md). Lý do chọn: [decisions.md](decisions.md).

## Tổng quan

```mermaid
flowchart LR
    FE["React :5173"] -->|REST, SSE, TUS| API["FastAPI :8000"]
    API --> LDB[("SQLite<br/>data/.nozvi_local.db")]
    WK["Media worker"] --> LDB
    WK -->|tiến độ| API
    API --> SB[("Supabase<br/>tài khoản, thị trường, log")]
    WK --> SB
    WK --> FS["data/&lt;video&gt;/"]
    API --> FS
    WK -.-> OV["OmniVoice :8880"]
    WK -.-> VT["vina-tts :8088"]
    API -.->|nghe thử| VT
    WK -.-> SEP["Tách âm 3 lớp :8882"]
    WK -.-> INP["Xóa chữ AI :8883"]
```

Ví dụ: API là quầy nhận đơn, worker là bếp. Quầy ghi đơn vào sổ (SQLite), bếp lấy đơn ra làm và báo tiến độ về quầy.

- API và worker là hai tiến trình riêng, phải dùng chung `MEDIA_DATA_DIR`.
- Nét đứt là server tùy chọn. Các server GPU nằm trong `scripts/`; vina-tts chạy bằng CPU, cài ở `tools/vina-tts` và `models/vina`.

## Dữ liệu nằm ở đâu

| Nơi | Nội dung |
| --- | --- |
| SQLite trên máy | `dub_batches`, `dub_tasks`, `dub_task_chunks`, `narrations`, `render_jobs`, `srt_jobs`, `srt_job_markets` |
| Supabase | `profiles`, `user_drive_credentials`, `markets`, `market_global_config`, glossary, `api_usage_logs`, `transvoice_event_logs`, `worker_machines`, `job_runs`, `user_activity` |
| `data/<video>/` | `<video>.mp4`, `<video>.srt`, `<video>.<MARKET>.srt`, `.mp3`, `.mp4`, `<video>.<MARKET>.csv` (bảng nhân vật) |
| `data/.nozvi_machine.json` | Chế độ phần cứng, nhà cung cấp giọng đọc, giọng và tốc độ đọc của máy này (`shared/machine_settings.py`) |
| `data/.worker-machine-id` | Mã của máy này, khóa chính của `worker_machines` (`shared/machine_identity.py`) |
| `data/_SRT/<tên>/` | File SRT dịch riêng, không gắn với video: `<tên>.srt`, `<tên>.<MARKET>.srt`, `<tên>.<MARKET>.csv` (bảng nhân vật của file). Phần quét video bỏ qua folder này |
| `data/.narration`, `.translation-cache`, `.models`, `.voices`, `.vina_preview` | Cache, model, giọng mẫu và câu nghe thử của vina-tts |

Supabase có đúng 9 bảng trên, tạo bởi `alembic/versions/1001_baseline.py`. Nhóm đầu chỉ có trên máy. Chế độ `LOCAL_STATE_MODE=postgres` đã tắt, code của nó chưa gỡ.
Backend và worker kiểm tra mốc này khi khởi động (`ensure_schema_revision`) và dừng nếu gặp cơ sở dữ liệu cũ hoặc trống.

## Backend: `backend/app`

Tầng trên được gọi tầng dưới, không ngược lại:
`main` > `api`, `worker` > `modules` > `shared` > `schemas` > `models` > `core`

| Module | Việc |
| --- | --- |
| `pipeline` | Batch, task, tải file, quét `data/`, log, theo dõi |
| `asr`, `ocr` | Bước 1: nghe lời thoại, đọc chữ trên hình |
| `speakers` | Tách người nói, vai nam/nữ, câu cao trào. `sidecar/` chạy ở tiến trình con |
| `translation` | Bước 2: dịch, glossary, cache theo lô, so sánh SRT. `srt_jobs.py` dịch file SRT không có video. `characters.py` lập và dùng bảng nhân vật |
| `narration`, `tts` | Bước 3: duyệt lời đọc và tổng hợp, các engine giọng và kiểm tra chất lượng |
| `render` | Bước 4: tách nhạc nền, trộn âm, phụ đề, mã hóa |
| `markets` | Thị trường và cấu hình chung (cả nhóm dùng chung), giọng và tốc độ riêng từng máy, chi phí. Khóa dịch vụ chỉ đọc từ `.env` |
| `drive`, `research` | Google Drive, YouTube |
| `auth`, `storage`, `system` | Tài khoản, dọn ổ đĩa, health và máy worker |

- `api/v1/router.py` gom các router. `worker/runner.py` là vòng lặp nhận việc, `worker/stages/` là từng chặng của bước 1.
- `shared/resource_lanes.py` chia lượt GPU, CPU, bộ mã hóa và mạng.
- `shared/market_access.py` cho biết tài khoản được dùng thị trường nào (`profiles.allowed_market_ids`). Mọi yêu cầu khởi chạy hoặc sửa việc của một thị trường phải hỏi nó. Worker không hỏi.
- `shared/video_activity.py` cho biết video nào đang xử lý. Hỏi nó trước khi xóa file của video.
- `tts/provider_choice.py` quyết định nhà cung cấp giọng đọc của một thị trường theo tên ngôn ngữ đích: lựa chọn đã lưu trên máy, rồi tới cấu hình chung, rồi chuyển sang OmniVoice nếu vina-tts không đọc được ngôn ngữ đó. Lựa chọn được chép vào bản duyệt lời đọc, nên việc đang chờ không đổi theo.
- `video_renderer.py`, `drive_client.py`, `tts_engines.py`, `srt_translator.py`, `ocr_hardsub.py`, `narration.py` re-export tên từ các file cùng module. Tìm code thật ở file cạnh nó.

## Frontend: `src/client`

| Thư mục | Nội dung |
| --- | --- |
| `features/<tên>/` | `auth`, `research`, `transvoice` (4 bước), `srtTranslate`, `markets`, `logs`, `settings`. Mỗi nơi có `components/`, `hooks/`, `services/` khi cần |
| `services/`, `types/` | Gọi API và kiểu dữ liệu dùng chung |
| `contexts/` | Đăng nhập, upload và trạng thái realtime |
| `components/` | Layout và thành phần dùng chung |

Tất cả realtime dùng **một** kết nối SSE trong `TransVoiceUploadContext`. Không mở thêm kết nối hay polling riêng.

## Muốn sửa gì thì tới đâu

| Muốn | Bắt đầu từ |
| --- | --- |
| Thêm trường vào API | `schemas/`, router của module, `src/client/types/`, `services/`, rồi cập nhật snapshot OpenAPI |
| Thêm cột cho task, narration, render | `models/`, `core/local_db.py`. Không cần migration, các bảng này không có trên cloud |
| Thêm cột cho bảng trên Supabase | `models/`, migration mới sau `1001_baseline` |
| Đổi cách dịch một thị trường (prompt, thuật ngữ, cache) | `translate_text_for_market` trong `translation/srt_translator.py`, dùng cho cả video và trang Dịch SRT |
| Đổi cách AI đọc nhân vật, hay file CSV của bảng nhân vật | `translation/characters.py`, `translation/characters_csv.py`, dùng cho cả video và trang Dịch SRT |
| Thêm nhà cung cấp dịch | `translation/translation_providers.py` |
| Thêm engine giọng | `tts/`, `narration/narration_render.py`, `markets/` |
| Đổi cách gộp dòng thành câu khi tạo giọng | `narration/narration_grouping.py` |
| Đổi cách nhận diện phụ đề | `ocr/ocr_quality.py`, `ocr/ocr_roi_detect.py` |
| Xóa từng file của video, đổi trạng thái bước sau khi xóa | `pipeline/video_files.py`, popup `DeleteVideoModal.tsx`. Xóa cả video ở `transvoice_service.delete_task` |
| Thêm cài đặt đọc riêng từng máy | `shared/market_machine_settings.py`. Nơi nào dịch hoặc tạo giọng phải đọc thị trường qua `with_machine_settings` |
| Thêm API khởi chạy hoặc sửa việc của một thị trường | `shared/market_access.py` ở router, `utils/marketAccess.ts` ở giao diện để khóa nút |
| Đổi cách quản lý tài khoản, quyền bằng Google Sheet | `scripts/market_access_sheet.gs` (chạy trong Google), `supabase/functions/market-access/index.ts` (chạy trên Supabase, giữ khóa toàn quyền). App không gọi hai file này. Tên các loại sự kiện trong Sheet phải giống `SystemLogsWorkspace.tsx`, có test so hai bên |
| Đổi cách ghi đăng nhập, máy đang dùng | `modules/auth/activity.py`, `src/client/services/activityApi.ts`. Bảng `user_activity` trên cloud, một dòng cho mỗi người trên mỗi máy |
| Đổi cách nối video cũ với thị trường đã gộp | `shared/market_lookup.py` (cột `markets.previous_ids`), dùng ở `pipeline/local_data_scanner.py` và `translation/srt_compare.py` |
| Đổi bộ lọc hoặc mã hóa video | `render/render_filters.py`, `render/render_encoders.py` |
| Thêm biến cấu hình | `core/config_defaults.py`, `core/config.py`, `.env.example` |
| Đổi bảng danh sách video | `VideoListShared.tsx`, ảnh hưởng cả 4 bước |
