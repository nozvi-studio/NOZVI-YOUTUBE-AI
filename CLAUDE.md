# NOZVI Studio: hướng dẫn cho AI

Web app dịch và lồng tiếng video: tạo SRT (OCR/ASR), dịch theo thị trường, tạo giọng đọc, render MP4.
FastAPI + media worker (Python 3.12), React 19 + Vite + Tailwind, SQLite trên máy và Supabase trên cloud.

Đây là bộ quy tắc duy nhất cho mọi AI. Trả lời người dùng bằng tiếng Việt.

## 1. Đọc gì trước

1. [docs/STATUS.md](docs/STATUS.md): đang có gì, đang dở gì, nợ kỹ thuật. **Luôn đọc đầu tiên.**
2. [docs/architecture.md](docs/architecture.md): bản đồ module, chỗ cần sửa cho từng loại việc.
3. [docs/decisions.md](docs/decisions.md): lý do đằng sau các lựa chọn. Đọc trước khi đổi cách làm hiện có.
4. [docs/nozvi-pipeline.md](docs/nozvi-pipeline.md): chi tiết từng bước xử lý, chỉ đọc mục liên quan.

Sau đó dùng GitNexus (mục 4) để tìm đúng file rồi mới mở code. Không đọc cả thư mục.
`docs/archive/` là ghi chú cũ, chỉ để tra lịch sử. Đường dẫn và số liệu trong đó có thể đã sai.

## 2. Lệnh thường dùng

Chạy từ thư mục gốc. Trên Windows dùng `.venv\Scripts\python`.

| Việc | Lệnh |
| --- | --- |
| Mở toàn bộ app | `start-nozvi.bat`: một cửa sổ, dịch vụ chạy ẩn, log ở `logs/` (kiểm tra trước: `start-nozvi.bat --check`) |
| Test phần bị ảnh hưởng (mặc định) | `.venv/Scripts/python -m pytest backend/tests/modules/render -q` |
| Test một file frontend | `node --test tests/client/<tên>.test.js` |
| Test toàn bộ backend (chỉ khi merge) | `.venv/Scripts/python -m pytest backend/tests -q` |
| Ranh giới module | `.venv/Scripts/lint-imports` |
| Test toàn bộ frontend (chỉ khi merge) | `npm test` |
| Kiểm tra kiểu và build | `npm run build` |
| E2E (chỉ khi merge) | `npm run test:e2e` |
| Cập nhật snapshot API (chỉ khi cố ý đổi API) | `UPDATE_OPENAPI_SNAPSHOT=1` rồi chạy `test_openapi_snapshot.py` |

## 3. Quy trình làm việc

Dùng skill của superpowers, mức độ theo cỡ việc:

| Cỡ việc | Cách làm |
| --- | --- |
| Câu hỏi | Trả lời luôn. |
| Nhỏ: rõ ràng, 1-2 file, không đổi hành vi chung | Làm luôn, kiểm tra, báo lại. |
| Lỗi | `systematic-debugging`: tìm nguyên nhân trước, rồi đưa 2 hướng sửa. |
| Vừa và lớn | `brainstorming`, đưa 2 hướng, **chờ duyệt**, `writing-plans`, rồi làm. |

Trước khi báo xong, luôn dùng `verification-before-completion`: chạy test thật trong phạm vi dưới đây và báo đúng kết quả.

### Ranh giới test

| Lúc nào | Chạy gì |
| --- | --- |
| Đang làm, báo xong, commit | Chỉ test của chức năng bị ảnh hưởng |
| Chỉ đổi tài liệu, chữ, màu, khoảng cách | Không chạy, trừ khi có test kiểm tra đúng phần đó (ví dụ `uiCopyGuardrail.test.js`) |
| **Người dùng ra lệnh merge** | Toàn bộ: backend, `lint-imports`, frontend, build, E2E |

- Chọn test bằng `GN impact <tên> --include-tests`, đối chiếu bằng Grep. Gồm test của phần vừa sửa và của nơi gọi trực tiếp.
- Ví dụ: sửa cỡ chữ phụ đề khi render thì chạy `backend/tests/modules/render`, không chạy test Drive hay đăng nhập.
- Đổi phần dùng chung (`shared`, `core`, `models`, `schemas`) thì phạm vi rộng hơn, nhưng vẫn chỉ chạy test của những nơi dùng nó. Đổi API thì thêm `backend/tests/contracts`.
- Viết test mới cũng vậy: chỉ cho hành vi chức năng có thể hỏng thật. Không viết test cho đủ số lượng.
- Không tự chạy toàn bộ test trước lệnh merge, kể cả khi skill yêu cầu. Nếu thấy thật sự cần, hỏi người dùng.
- Khi báo cáo, ghi rõ đã chạy test nào và phần nào chưa chạy. Không nói "tất cả test đạt" khi mới chạy một phần.
- Khi merge: chạy hết trước, có test lỗi thì dừng và báo, không merge.

### Cách trình bày giải pháp

Ngắn, từ ngữ dễ hiểu, kèm một ví dụ đời thường. Luôn có **2 hướng** và một đề xuất:

> **Vấn đề:** phụ đề lệch tiếng. Giống đồng hồ chạy nhanh 2 giây.
>
> | | Sửa nhanh | Làm chính quy |
> | --- | --- | --- |
> | Cách làm | Vặn lại 2 giây | Sửa chỗ tính giờ |
> | File sửa | 1 | 3, thêm 1 file test |
> | Ảnh hưởng | Chỉ bước render | Bước SRT và render |
> | Rủi ro | Video khác có thể lệch lại | Phải chạy lại test render |
>
> **Đề xuất:** làm chính quy, vì lỗi này sẽ lặp lại. Bạn chọn hướng nào?

Nếu chỉ có một cách hợp lý, nói rõ như vậy và lý do. Không bịa thêm hướng cho đủ.

## 4. Phạm vi ảnh hưởng (GitNexus)

Mọi plan phải ghi: **số file sửa, danh sách file, phần bị ảnh hưởng, mức rủi ro, test sẽ chạy**.

Dùng công cụ MCP `gitnexus` nếu có. Nếu không, dùng CLI (viết tắt `GN` = `npx -y gitnexus@1.6.12`):

| Khi nào | Lệnh |
| --- | --- |
| Đầu phiên, sau khi đổi nhánh hoặc commit | `GN status`, nếu cũ thì `GN analyze --index-only` |
| Trước khi sửa một hàm hoặc class | `GN impact <tên> --include-tests` |
| Xem ai gọi và nó gọi ai | `GN context <tên>` |
| Trước khi commit | `GN detect-changes --scope all`, so với plan |

- Luôn giữ `--index-only`. Thiếu cờ này, GitNexus sẽ ghi đè vào `CLAUDE.md` và cài thêm hook.
- `query` (tìm theo từ khóa) hiện không dùng được trên Windows, dùng Grep thay thế.
- GitNexus có thể không nối đủ frontend với backend. Khi đổi API, thử thêm công cụ MCP `api_impact` và tìm trong `src/client/services/` và `src/client/types/`.
- "Không có kết quả" chưa chắc là "không ai dùng". Kiểm tra lại bằng Grep.
- Nếu lúc làm phải sửa nhiều file hơn plan, dừng lại và báo.

## 5. Chọn agent cho task

Tự đánh giá từng task. Nói một câu đã chọn gì và vì sao.

| Chọn | Khi nào | Ví dụ |
| --- | --- | --- |
| Tự làm | Việc nhỏ, vài lệnh là xong | Đổi chữ trên nút |
| Sonnet (`model: "sonnet"`) | Đơn giản, hoặc đã có plan rõ | Làm từng bước của plan, viết test, tìm code |
| Opus (`model: "opus"`) | Phức tạp, nhiều module, chưa rõ nguyên nhân | Lỗi tranh chấp GPU, thiết kế lại hàng đợi |
| `agy` | Cần góc nhìn thứ hai cho quyết định khó đảo ngược | Chọn kiến trúc, review thiết kế |

- Chỉ chạy song song khi các task không sửa chung file.
- Giao việc phải kèm: mục tiêu, file liên quan, phạm vi, cách kiểm tra. Agent chính kiểm tra lại kết quả.
- `agy` gửi nội dung ra dịch vụ bên ngoài. Chạy nó **trong một thư mục tạm trống**, chỉ dán phần cần hỏi:
  `agy -p "<câu hỏi và đoạn code>" --mode plan`. Không gửi `.env`, khóa, dữ liệu khách hàng hay `data/`.
  Ý kiến của `agy` là tham khảo, phải đối chiếu với code.

## 6. Tài liệu và changelog

Code đổi thì tài liệu đổi trong cùng nhánh:

| Thay đổi | Cập nhật |
| --- | --- |
| Mọi nhánh | `CHANGELOG.md`: mục của nhánh đó (đã xong, còn lại, kiểm tra) |
| Tính năng, lỗi đã biết, nợ kỹ thuật | `docs/STATUS.md` |
| Thêm hoặc chuyển module, đổi luồng | `docs/architecture.md`, `docs/nozvi-pipeline.md` |
| Chọn một cách làm có đánh đổi | `docs/decisions.md` |
| Cài đặt, biến môi trường | `README.md`, `.env.example` |

Thiết kế và plan của superpowers lưu ở `docs/superpowers/`. Không tạo thêm file trạng thái ở nơi khác.
Notion không còn là nguồn chính. Chỉ dùng khi người dùng yêu cầu.

## 7. Quy tắc bắt buộc

**Sản phẩm**
- Không dùng emoji ở bất cứ đâu: code, comment, log, commit, tài liệu.
- Chữ người dùng thấy phải là tiếng Việt tự nhiên. Code, API, schema và comment dùng tiếng Anh.
- Giao diện chỉ có những gì được yêu cầu. Không thêm badge trang trí, phụ đề giải thích hay thẻ lấp chỗ trống. Badge chỉ dùng cho dữ liệu thật.
- Không để lộ thuật ngữ nội bộ trên giao diện: Supabase, JWT, FastAPI, `.env`, Phase, Roadmap, Mock. `uiCopyGuardrail.test.js` kiểm tra việc này.

**Code**
- Import backend luôn từ `backend.app...`, chạy từ thư mục gốc.
- Tầng trên gọi tầng dưới: `main` > `api`, `worker` > `modules` > `shared` > `schemas` > `models` > `core`. Không thêm ngoại lệ vào `.importlinter`.
- Test phải patch module thật sự gọi hàm, không patch file re-export.
- Thêm cột cho bảng pipeline (`dub_tasks`, `narrations`, `render_jobs`...): sửa model và `core/local_db.py`, không cần migration vì các bảng này chỉ nằm trên máy. Thêm cột cho bảng trên cloud (tài khoản, thị trường, chi phí...): cần migration Alembic.

**An toàn**
- Không đọc hay in nội dung `.env`. Cần biết có biến nào thì xem `.env.example`.
- `DATABASE_URL` trỏ tới Supabase **dùng chung, dữ liệu thật**. Không chạy `alembic upgrade/downgrade` hay SQL ghi dữ liệu khi chưa được đồng ý.
- Không xóa hay sửa `data/`, `models/`, `voices/`.
- Tạo nhánh từ `dev` trước khi sửa code. Chỉ commit và push khi người dùng yêu cầu.
