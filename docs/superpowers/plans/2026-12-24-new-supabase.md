# Chuyển sang Supabase mới: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** App chạy trên một Supabase mới có 9 bảng, dữ liệu còn dùng được chép sang mà không đổi mã tài khoản và mã thị trường.

**Architecture:** Một migration gốc `1001_baseline` thay 29 migration cũ. Code đọc bản thị trường duy nhất của mỗi mã và dùng `previous_ids` để nối dữ liệu cũ trên máy. Một script riêng dựng, chép, so và làm trắng project mới; app không tự làm việc nào trong số đó.

**Tech Stack:** FastAPI, SQLAlchemy async, asyncpg, Alembic, pytest.

**Spec:** [2026-12-24-new-supabase-design.md](../specs/2026-12-24-new-supabase-design.md)

## Phạm vi

| | Số file | Danh sách |
| --- | --- | --- |
| Backend | 15 (thêm 2, sửa 13), xóa 29 migration cũ | `alembic/versions/1001_baseline.py` (mới), `alembic/env.py`, `models/market.py`, `models/worker_machine.py`, `shared/market_lookup.py`, `shared/market_machine_settings.py`, `shared/machine_identity.py` (mới), `modules/markets/market_service.py`, `modules/pipeline/local_data_scanner.py`, `modules/system/machine_router.py`, `worker/machine.py`, `worker/__main__.py`, `core/config_defaults.py`, `core/database.py`, `main.py` |
| Script | 1 | `scripts/copy_to_new_supabase.py` (mới) |
| Test | 12 (thêm 3, sửa 9), xóa 3 file test migration cũ | Ghi trong từng task |
| Tài liệu | 7 | `CHANGELOG.md`, `README.md`, `SETUP.md`, `.env.example`, `docs/STATUS.md`, `docs/architecture.md`, `docs/decisions.md` |

**Phần bị ảnh hưởng (GitNexus):** `with_machine_settings` CRITICAL (51 nơi: dịch, tạo giọng, trang Thị trường), `replaced_market_ids` và `_adopt_canonical_markets` HIGH (18 và 17 nơi, đều qua lượt quét `data/`), `MachineMonitor` MEDIUM, `WorkerMachine`, `accept_code`, `check_database_connection` LOW. Không đổi API và giao diện.

**Mức rủi ro: cao.** Đụng đăng nhập, và mọi máy phải đổi cùng đợt.

## Global Constraints

- Không đọc hay in `.env`. Script tự nạp biến như app, không in địa chỉ, email, token, mật khẩu.
- Task 1 đến 5 không kết nối Supabase nào. Task 6 và 7 hỏi người dùng trước **từng** bước ghi hoặc xóa trên cloud.
- Không ghi gì lên Supabase cũ, ở mọi task.
- **Không merge vào `dev` trước ngày chuyển.** Code mới từ chối Supabase cũ, nên máy nào lấy `dev` sớm sẽ không mở được app.
- Giữ nguyên `TOKEN_ENCRYPTION_KEY`, mã tài khoản, mã của thị trường được giữ.
- API và snapshot OpenAPI không đổi. 7 trường giọng vẫn có trong response.
- Cột bỏ khỏi `markets`: `tts_voice_male`, `tts_voice_female`, `tts_ref_audio_male`, `tts_ref_text_male`, `tts_ref_audio_female`, `tts_ref_text_female`, `tts_climax_config`.
- Không emoji. Comment tiếng Anh, chữ người dùng thấy bằng tiếng Việt. Không thêm ngoại lệ `.importlinter`.

## Khác với thiết kế

`LOCAL_STATE_MODE=postgres` chỉ bị **tắt trong cấu hình**, chưa gỡ các nhánh code của nó. Nhiều bộ test mô phỏng chế độ này; gỡ hết sẽ sửa test của hầu hết các bước xử lý video, trong khi không giúp gì cho việc chuyển. Gỡ ở nhánh riêng sau.

## Review Focus

1. Máy còn video gắn mã KR hoặc PH cũ, mở app lần đầu sau khi chuyển: lời đọc đã sửa tay và bản render chuyển sang bản đang dùng, không bị dọn.
2. Hai bản thị trường trùng mã có cùng một thuật ngữ của cùng người tạo: script báo trước, không lỗi giữa chừng.
3. `auth.users` hai project khác cột hoặc có cột tự tính: chỉ chép cột cả hai bên cùng có và ghi được.
4. Mất mạng lúc mở app: kiểm tra phiên bản không được chặn app, giống hiện nay.
5. Hai tài khoản dùng chung một máy: cả hai thấy đúng trạng thái máy đó, không báo "đã ghép với tài khoản khác".

---

### Task 1: Migration gốc và model

**Files:** Create `backend/alembic/versions/1001_baseline.py`; delete `0001` đến `0029`; Modify `alembic/env.py`, `models/market.py`, `models/worker_machine.py`; Test: create `backend/tests/contracts/test_alembic_baseline.py`, delete `test_alembic_0001_profiles_contract.py`, `test_alembic_0002_transvoice_contract.py`, `test_alembic_0029_drop_dead_tables.py`.

**Interfaces — Produces:** `Market.previous_ids: list[str]` (JSONB, `NOT NULL DEFAULT '[]'`); `WorkerMachine.machine_id` khóa chính, `WorkerMachine.user_id: UUID | None` (`ON DELETE SET NULL`); `revision = "1001_baseline"`, `down_revision = None`.

- [ ] **Step 1:** Viết test đỏ, dựng SQL ở chế độ offline như `test_alembic_0029` đang làm:
  - `test_baseline_is_the_only_migration`: thư mục có đúng một file, `down_revision is None`.
  - `test_baseline_creates_exactly_the_nine_tables`: tập tên bảng bằng `profiles`, `user_drive_credentials`, `worker_machines`, `markets`, `translation_glossary_terms`, `market_global_config`, `api_usage_logs`, `job_runs`, `transvoice_event_logs`.
  - `test_baseline_columns_match_the_models`: với mỗi bảng, tập cột trong SQL bằng tập cột của model.
  - `test_every_table_is_closed_to_the_browser_key`: mỗi bảng có `ENABLE ROW LEVEL SECURITY` và `REVOKE ALL ... FROM public, anon, authenticated`; không có `CREATE POLICY`.
  - `test_one_market_per_code`: có unique trên `code` và `CHECK (code = upper(code))`.
  - `test_deleting_an_account_never_deletes_team_data`: khóa ngoại tới `profiles` của `markets`, `translation_glossary_terms`, `api_usage_logs` là `RESTRICT`.
  - `test_new_accounts_still_get_a_member_profile`: có 3 hàm và 3 trigger của `0001`, `SET search_path = ''`, thu hồi quyền `EXECUTE`.
- [ ] **Step 2:** Chạy `pytest backend/tests/contracts/test_alembic_baseline.py -q`. Expected: FAIL vì chưa có file.
- [ ] **Step 3:** Viết migration và sửa model. Lấy index, check, giá trị mặc định từ model và migration hiện tại, gồm `uq_glossary_owner_scope_term`. `profiles.id` tham chiếu `auth.users(id) ON DELETE CASCADE`. Chèn dòng `market_global_config` id 1. `env.py` bỏ qua 5 bảng chỉ có trên máy: `dub_batches`, `dub_tasks`, `dub_task_chunks`, `narrations`, `render_jobs`.
- [ ] **Step 4:** Chạy lại. Expected: PASS. Các test khác dùng `Market` sẽ đỏ tới hết Task 2, nên hai task chung một commit ở Task 2.

### Task 2: Thị trường một dòng mỗi mã

**Files:** Modify `shared/market_lookup.py`, `shared/market_machine_settings.py`, `markets/market_service.py`, `pipeline/local_data_scanner.py`; Test: `modules/markets/test_markets_api.py`, `shared/test_machine_settings.py`, `modules/pipeline/test_local_data_scanner.py`, `modules/translation/test_srt_translation.py`, `modules/narration/test_speaker_narration.py`, `integration/test_ocr_tuning_climax_and_speaker_knn.py`, `integration/test_translation_chain_glossary_and_disk_cleaner.py`, `core/test_local_sqlite_and_job_runs.py`.

**Interfaces:**
- Consumes: `Market.previous_ids`.
- Produces: `replaced_market_ids(markets) -> dict[str, str]` đọc từ `previous_ids`; `with_machine_settings(market)` luôn trả đủ 9 trường đọc, mặc định `""` cho 6 trường giọng và `None` cho `tts_climax_config`.

- [ ] **Step 1:** Viết test đỏ:
  - `test_previous_ids_point_to_the_market_in_use`: `replaced_market_ids([kr])` với `previous_ids=[a, b]` trả `{a: kr.id, b: kr.id}`.
  - `test_work_of_a_merged_market_moves_to_the_one_in_use` (scanner): chỉ có một dòng KR, SQLite có lời đọc đã sửa và render ở mã cũ; sau khi quét cả hai nằm ở mã mới, file MP3 còn. Đây là Review Focus 1.
  - `test_unchosen_voices_have_empty_defaults`: thị trường không có cột giọng vẫn trả đủ 9 trường.
  - `test_a_code_can_only_be_created_once`: tạo mã đang tạm tắt, bởi người khác, trả 409 và nhắc bấm Kích hoạt.
  - `test_voices_entered_at_creation_stay_on_this_machine`: tạo với `ttsVoiceMale="Puck"`, response có `Puck`, `Market` không có trường đó.
- [ ] **Step 2:** Chạy các file test trên. Expected: FAIL đúng lý do.
- [ ] **Step 3:** Sửa code. `_adopt_canonical_markets` gộp `market.id` và `previous_ids` vào `copies`. `market_service` bỏ `_code_used_elsewhere` và nhánh "bản tạm tắt cùng mã". Bỏ các test dựng nhiều bản trùng, vì database không cho nữa; giữ mọi test về lời đọc và render bằng cách chuyển sang `previous_ids`.
- [ ] **Step 4:** Chạy song song `modules/markets`, `modules/pipeline`, `modules/translation`, `modules/narration`, `shared`, `contracts`, `core` và 2 file integration; `lint-imports`. Expected: PASS, snapshot OpenAPI không đổi.
- [ ] **Step 5:** Commit `feat(db): one baseline schema with a single market per code`.

### Task 3: Một tài khoản nhiều máy

**Files:** Create `shared/machine_identity.py`; Modify `worker/machine.py`, `system/machine_router.py`; Test: `worker/test_worker_benchmark.py`.

**Interfaces — Produces:** `machine_identity_path() -> Path` (vẫn là `data/.worker-machine-id`), `local_machine_id(*, create: bool = False) -> UUID | None`.

- [ ] **Step 1:** Viết test đỏ: `test_one_account_can_pair_two_machines` (hai thư mục dữ liệu, hai dòng, không ghi đè nhau), `test_status_shows_the_machine_running_the_app`, `test_two_accounts_share_one_machine` (Review Focus 5), `test_a_code_for_another_machine_is_refused`.
- [ ] **Step 2:** Chạy. Expected: FAIL.
- [ ] **Step 3:** `machine_router` tìm và ghi theo `local_machine_id(create=True)`, `user_id` là người ghép gần nhất. `accept_code` chỉ nhận mã của đúng máy này. `MachineMonitor` giữ cách tìm theo `machine_id`.
- [ ] **Step 4:** Chạy `pytest backend/tests/worker/test_worker_benchmark.py backend/tests/contracts -q` và `lint-imports`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(machines): let one account use several machines`.

### Task 4: Chặn nhầm database

**Files:** Modify `core/database.py`, `core/config_defaults.py`, `main.py`, `worker/__main__.py`; Test: create `backend/tests/core/test_schema_revision.py`.

**Interfaces — Produces:** `SCHEMA_REVISION = "1001_baseline"`; `async ensure_schema_revision() -> None`, ném `RuntimeError`.

- [ ] **Step 1:** Viết test đỏ: `test_constant_matches_the_latest_migration`; `test_old_database_is_refused` (đọc được `0028_remove_edge_tts_default`, thông báo đúng "Máy này đang kết nối cơ sở dữ liệu cũ. Hãy cập nhật file cấu hình theo hướng dẫn."); `test_empty_database_is_refused` (chưa có bảng phiên bản, cùng thông báo); `test_no_network_does_not_block_startup` (Review Focus 4); `test_postgres_state_mode_is_no_longer_accepted`.
- [ ] **Step 2:** Chạy. Expected: FAIL.
- [ ] **Step 3:** Gọi kiểm tra trong `lifespan` và lúc worker khởi động, trước mọi việc ghi. Lỗi kết nối chỉ ghi cảnh báo. `ALLOWED_LOCAL_STATE_MODES = frozenset({"sqlite"})`. Bỏ qua khi chạy test, giống các bước khởi động khác.
- [ ] **Step 4:** Chạy `backend/tests/core`, `backend/tests/worker` và `backend/tests/integration` song song. Expected: PASS.
- [ ] **Step 5:** Commit `feat(db): refuse to start on the old database`.

### Task 5: Script chép dữ liệu

**Files:** Create `scripts/copy_to_new_supabase.py`; Test: create `backend/tests/scripts/test_copy_to_new_supabase.py`.

**Interfaces — Produces:** lệnh `migrate`, `check`, `copy`, `verify`, `reset --project-ref <mã project mới>`. Địa chỉ cũ là `OLD_DATABASE_URL`, không có thì `DATABASE_URL`. Địa chỉ mới là `NEW_DATABASE_URL`, không có thì `DATABASE_URL`. Hai địa chỉ trùng nhau thì từ chối chạy. Hàm thuần: `plan_markets(rows) -> (kept, old_id_to_kept_id)`, `shared_columns(old, new) -> list[str]`, `find_blockers(...) -> list[str]`.

| Lệnh | Việc |
| --- | --- |
| `migrate` | Chạy `alembic upgrade head` trên project mới |
| `check` | Chỉ đọc hai bên, in số dòng sẽ chép và các vấn đề chặn |
| `copy` | Chạy lại `check`, rồi chép trong một giao dịch |
| `verify` | So số dòng từng bảng, tập mã tài khoản, giải mã thử token Drive (chỉ in đạt hay không) |
| `reset` | Xóa dữ liệu 9 bảng và tài khoản trên project mới. Từ chối nếu mã project không khớp `NEW_DATABASE_URL` hoặc trùng bản cũ |

- [ ] **Step 1:** Viết test đỏ cho hàm thuần và thứ tự lệnh SQL với kết nối giả:
  - `test_keeps_the_market_in_use_and_remembers_the_others`: KR 3 bản, giữ bản đang bật và sửa gần nhất, cùng quy tắc với `canonical_markets`.
  - `test_costs_and_terms_follow_the_kept_market`.
  - `test_duplicate_terms_after_merging_are_reported` (Review Focus 2).
  - `test_only_writable_columns_both_sides_have_are_copied` (Review Focus 3).
  - `test_blocks_when_a_dropped_column_has_data`, `test_blocks_when_the_new_side_is_not_empty`, `test_blocks_when_both_addresses_are_the_same`.
  - `test_addresses_before_and_after_this_machine_switches`: đủ hai trường hợp `DATABASE_URL` + `NEW_DATABASE_URL` và `OLD_DATABASE_URL` + `DATABASE_URL`.
  - `test_the_old_side_is_opened_read_only`.
  - `test_nothing_personal_is_printed`: đầu ra không chứa email, token hay địa chỉ kết nối.
  - `test_reset_needs_the_matching_project`.
- [ ] **Step 2:** Chạy. Expected: FAIL.
- [ ] **Step 3:** Viết script. Thứ tự chép: `auth.users`, `auth.identities`, `profiles` (ghi đè dòng trigger vừa tạo), `user_drive_credentials`, `markets`, `translation_glossary_terms`, `market_global_config` (ghi đè dòng id 1, bỏ 3 cột khóa), `api_usage_logs`, `job_runs`, `worker_machines` (chỉ dòng có `machine_id`). Không chép `transvoice_event_logs`.
- [ ] **Step 4:** Chạy `pytest backend/tests/scripts -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(db): script to copy the team's data to a new project`.
- [ ] **Step 6:** Cập nhật 7 tài liệu. README và SETUP có hướng dẫn chuyển từng máy, đúng thứ tự: lấy code, rồi sửa `.env`. Chạy song song các test bị ảnh hưởng, `lint-imports`, build. Review độc lập bằng Opus, sửa lỗi quan trọng một lượt. Commit `docs: how to move each machine to the new project`.

### Task 6: Chạy thử trên project mới

Cần người dùng: tạo project (cùng khu vực, tắt đăng ký công khai) và dán địa chỉ kết nối vào dòng `NEW_DATABASE_URL=` đã có sẵn ở cuối `.env` máy này.

- [ ] **Step 1:** `check` phía cũ (chỉ đọc). Báo số dòng và vấn đề chặn, nếu có.
- [ ] **Step 2:** **Hỏi**, rồi `migrate` và `copy` lên project mới. Expected: `verify` đạt hết.
- [ ] **Step 3:** Sao lưu `data/.nozvi_local.db` và `data/.nozvi_machine.json` ra `backups/`. Người dùng đổi `.env` máy này: đổi tên dòng `DATABASE_URL` thành `OLD_DATABASE_URL`, đổi tên `NEW_DATABASE_URL` thành `DATABASE_URL`, thay `VITE_SUPABASE_URL` và `VITE_SUPABASE_ANON_KEY`.
- [ ] **Step 4:** Mở app từ nhánh này. Kiểm tra: đăng nhập mật khẩu cũ, 3 thị trường, đủ video, lời đọc đã sửa còn nguyên, Drive còn kết nối, dịch và tạo giọng một đoạn ngắn.
- [ ] **Step 5:** Gọi API dữ liệu của Supabase bằng khóa công khai cho cả 9 bảng. Expected: đều bị từ chối.
- [ ] **Step 6:** Có lỗi thì đổi `.env` về cũ, sửa, làm lại. Không qua Task 7 khi còn lỗi.

### Task 7: Ngày chuyển

- [ ] **Step 1:** Lập danh sách máy. Mọi máy chạy hết việc dở rồi tắt app.
- [ ] **Step 2:** Chạy toàn bộ test. **Hỏi**, rồi merge vào `dev` và push.
- [ ] **Step 3:** **Hỏi**, rồi `reset`, `copy`, `verify` lần cuối trên project mới.
- [ ] **Step 4:** Từng máy: lấy `dev`, sửa `.env`, mở app, đăng nhập, kiểm tra như Task 6 Step 4. Đánh dấu vào danh sách.
- [ ] **Step 5:** Người dùng xóa `OLD_DATABASE_URL` khỏi `.env` máy này. Ghi ngày chuyển vào STATUS. Supabase cũ giữ ít nhất 30 ngày, muốn xóa thì hỏi riêng.
