# Trang dịch SRT: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trang `/translate-srt` nhận file SRT, dịch sang nhiều thị trường, có tiến độ, danh sách và xem chi tiết.

**Architecture:** Hai bảng mới trong SQLite trên máy và thư mục `data/.srt-jobs/`. Lõi dịch theo thị trường tách thành một hàm trong `srt_translator.py`, bước dịch video và trang mới cùng gọi. Giao diện dùng lại `SrtCompareModal`, `MarketProgressRow` và kết nối SSE đang có.

**Tech Stack:** FastAPI, SQLAlchemy async (SQLite), React 19, pytest, node:test.

**Spec:** [2026-12-28-srt-translate-design.md](../specs/2026-12-28-srt-translate-design.md)

## Global Constraints

- Không migration, không đổi bảng trên Supabase. Test dùng thư mục tạm và nhà cung cấp giả, không gọi dịch vụ thật, không đụng `data/` thật.
- Tối đa 20 file mỗi lượt, 5 MB mỗi file, 3 thị trường dịch cùng lúc.
- Chữ giao diện tiếng Việt tự nhiên, không emoji, không thuật ngữ nội bộ. Code và comment tiếng Anh.
- Import backend từ `backend.app...`. Test patch module thật sự gọi hàm.
- Không commit cho đến khi người dùng yêu cầu. Chỉ chạy test bị ảnh hưởng.

## Phạm vi

24 file code, nhiều hơn ước tính 17 lúc đưa hướng: phần nhận sự kiện tiến độ đi qua 5 file giao diện và `sse_hub.py`.

- **Backend, mới (5):** `models/srt_job.py`, `schemas/srt_job.py`, `modules/translation/srt_upload.py`, `modules/translation/srt_jobs.py`, `modules/translation/srt_jobs_router.py`
- **Backend, sửa (5):** `modules/translation/srt_translator.py`, `core/local_db.py`, `shared/sse_hub.py`, `api/v1/router.py`, `main.py`
- **Frontend, mới (5):** trong `features/srtTranslate/`: `components/SrtTranslateWorkspace.tsx`, `components/SrtIntakePanel.tsx`, `components/SrtJobTable.tsx`, `services/srtJobsApi.ts`, `srtJobs.ts`
- **Frontend, sửa (9):** `App.tsx`, `components/layout/Sidebar.tsx`, `utils/router.ts`, `types/transvoice.ts`, `services/transVoiceApi.ts`, `contexts/TransVoiceUploadContext.tsx`, `contexts/transVoiceUpload/types.ts`, `contexts/transVoiceUpload/useTransVoiceEventListeners.ts`, `features/transvoice/components/SrtCompareModal.tsx`
- **Tài liệu (5):** `CHANGELOG.md`, `docs/STATUS.md`, `docs/PRD.md`, `docs/architecture.md`, `docs/decisions.md`

Test (5, tính riêng): mới `modules/translation/test_srt_upload.py`, `modules/translation/test_srt_jobs.py`, `tests/client/srtJobs.test.js`; sửa `tests/client/router.test.js`, `contracts/snapshots/openapi.json`.

**Phần bị ảnh hưởng (GitNexus):** `_execute_task_translation` mức CRITICAL vì worker, API dịch và bước nối tiếp đều đi qua nó. Rủi ro nằm ở task 2. Phần còn lại là code mới hoặc thêm nhánh.

**Test sẽ chạy:** backend `modules/translation`, `modules/pipeline`, `modules/tts`, `modules/narration`, `core`, `contracts`, `worker`, `integration`, và `lint-imports`; frontend `srtJobs`, `router`, `phase3UploadContext`, `phase3TransVoiceContract`, `uiCopyGuardrail`, `phase3SecurityAudit`, và build.

## Review Focus

1. File có số thứ tự trùng hoặc nhảy cóc: mỗi câu vẫn nhận đúng bản dịch (task 1).
2. File GBK hoặc UTF-16: đọc ra đúng chữ Trung (task 1).
3. Hai thị trường của một file xong cùng lúc: không trạng thái nào bị ghi đè (task 3).
4. Bấm "Dừng" khi thị trường còn xếp hàng: không được chạy khi tới lượt (task 3).
5. Tên file chứa `../` hoặc ký tự lạ: không ghi ra ngoài thư mục của file đó (task 4).

---

### Task 1: Đọc file SRT tải lên

**Files:** Create `backend/app/modules/translation/srt_upload.py`. Test `backend/tests/modules/translation/test_srt_upload.py`.

**Interfaces:** Produces `class SrtUploadError(ValueError)`, `read_uploaded_srt(raw: bytes) -> list[SrtCue]`.

- [x] **Step 1: Viết test đỏ**

```python
SRT = "7\n00:00:01,000 --> 00:00:02,000\n你好\n\n7\n00:00:03,000 --> 00:00:04,000\n再见\n"

@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "gb18030"])
def test_reads_common_encodings_and_renumbers(encoding):
    cues = read_uploaded_srt(SRT.encode(encoding))
    assert [(c.index, c.text) for c in cues] == [(1, "你好"), (2, "再见")]

def test_accepts_dot_milliseconds_and_short_hours():
    cues = read_uploaded_srt(b"1\n0:00:01.500 --> 0:00:02.000\nHi\nthere\n")
    assert [(c.start, c.end, c.text) for c in cues] == [("00:00:01,500", "00:00:02,000", "Hi there")]

@pytest.mark.parametrize("raw", [b"", b"hello", b"\xff\xfe\x00"])
def test_rejects_files_without_cues(raw):
    with pytest.raises(SrtUploadError, match="không có dòng phụ đề hợp lệ"):
        read_uploaded_srt(raw)
```

- [x] **Step 2:** Chạy `.venv/Scripts/python -m pytest backend/tests/modules/translation/test_srt_upload.py -q`. Expected: lỗi import.
- [x] **Step 3:** Viết hàm. Chỉ dùng UTF-16 khi có BOM, sau đó UTF-8, cuối cùng GB18030. Chuẩn hóa dòng mốc giờ trước khi gọi `parse_srt_cues`.
- [x] **Step 4:** Chạy lại. Expected: 8 passed.

### Task 2: Tách lõi dịch theo thị trường

**Files:** Modify `backend/app/modules/translation/srt_translator.py`. Test `test_srt_translation.py` (đã có, không sửa phần kiểm tra).

**Interfaces:** Produces, trong `srt_translator.py`:

```python
@dataclass(slots=True)
class MarketTranslation:
    result: TranslationExecutionResult
    glossary_count: int
    cache_root: Path          # caller removes it after saving the output

async def translate_text_for_market(
    original_text: str,
    cues: list[SrtCue],
    *,
    job_id: UUID,
    market: Market,
    global_cfg: Any,
    provider_configs: list,
    data_dir: Path,
    speaker_roles: dict[int, str] | None = None,
    on_progress: Callable[[int], Awaitable[None]],
    should_pause: Callable[[], bool],
) -> MarketTranslation

async def record_translation_usage(
    db: AsyncSession, result: TranslationExecutionResult,
    *, user_id: UUID, market_id: UUID, job_id: UUID,
) -> None
```

- [x] **Step 1:** Chạy `pytest backend/tests/modules/translation backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py -q`, ghi số test đạt làm mốc.
- [x] **Step 2:** Chuyển prompt, thuật ngữ, khóa cache, lệnh gọi `translate_srt_cues_with_claude` và vòng ghi chi phí vào hai hàm trên. `_execute_task_translation` gọi lại chúng. Công thức `cache_hash` giữ nguyên từng ký tự, để phần dịch dở của video đang có vẫn dùng được.
- [x] **Step 3:** Chạy lại đúng lệnh ở step 1. Expected: cùng số test đạt, không sửa test nào.

### Task 3: Lưu và chạy việc dịch SRT

**Files:** Create `backend/app/models/srt_job.py`, `backend/app/modules/translation/srt_jobs.py`. Modify `core/local_db.py`, `shared/sse_hub.py`, `main.py`. Test `backend/tests/modules/translation/test_srt_jobs.py`.

**Interfaces:**
- Consumes: `read_uploaded_srt`, `translate_text_for_market`, `record_translation_usage`, `with_machine_settings`, `request_pause_translation`, `is_translation_active`.
- Produces:
  - `SrtJob(id, user_id, file_name, cue_count, created_at)`; `SrtJobMarket(job_id, market_id, market_code, status, progress_pct, error_message, updated_at)`, khóa chính `(job_id, market_id)`, xóa theo `srt_jobs`.
  - `create_job(db, *, user_id, file_name, cues, markets) -> SrtJob`
  - `list_jobs(db) -> list[tuple[SrtJob, list[SrtJobMarket]]]`
  - `run_markets(job_id, market_ids, *, actor_user_id) -> None`
  - `queue_markets(db, job, markets) -> list[UUID]`, trả các thị trường thật sự được xếp hàng
  - `cancel(db, job) -> None`, `delete(db, job) -> None` (đang chạy thì ném `SrtJobBusyError`)
  - `build_compare(db, cloud_db, job, *, market_code, all_markets) -> TaskSrtCompareResponse`
  - `job_dir(job_id) -> Path`, `recover_interrupted_jobs() -> int`
  - `MAX_PARALLEL_MARKETS = 3`

- [x] **Step 1: Viết test đỏ**, dùng SQLite tạm và `translate_text_for_market` giả:
  - `test_translates_each_market_and_keeps_every_line`: 2 thị trường, 3 câu, câu 2 trả về trống. Mỗi file có 3 khối, câu 2 là câu gốc, cả hai dòng `completed` và 100.
  - `test_one_failed_market_does_not_affect_the_other`: một thị trường `failed` có `error_message`, thị trường kia `completed`.
  - `test_markets_finishing_together_keep_both_states`: chặn cả hai bằng `asyncio.Event` rồi thả cùng lúc, cả hai `completed`.
  - `test_never_runs_more_than_three_markets_at_once`: 5 thị trường, đỉnh đồng thời là 3.
  - `test_cancelled_while_queued_never_starts`: dừng khi còn xếp hàng, hàm dịch không được gọi cho thị trường đó, trạng thái `idle`.
  - `test_delete_is_refused_while_translating_then_removes_everything`: đang chạy thì `SrtJobBusyError` và file còn nguyên. Xong rồi thì mất cả dòng, `job_dir` và `.translation-cache/<id>`.
  - `test_interrupted_jobs_become_failed_on_startup`: `queued` và `translating` thành `failed`, `completed` giữ nguyên.
  - `test_compare_pairs_lines_by_position`: dòng gốc thứ n đi với bản dịch thứ n, `translations_by_market` có đủ mã khi `all_markets=True`.
- [x] **Step 2:** Chạy file test. Expected: lỗi import.
- [x] **Step 3:** Viết model, hai lệnh tạo bảng trong `_LOCAL_DDL_STATEMENTS`, và `srt_jobs.py`. Cập nhật trạng thái bằng lệnh `UPDATE` trên đúng một dòng. Ghi file qua `.tmp` rồi `os.replace`.
- [x] **Step 4:** Thêm `srt_job_update` vào danh sách sự kiện ở `sse_hub.dispatch_raw_payload`. Nội dung sự kiện: `userId`, `jobId`, `marketId`, `status`, `progressPct`, `errorMessage`.
- [x] **Step 5:** `main.py` gọi `recover_interrupted_jobs()` cạnh `recover_orphaned_translations()`.
- [x] **Step 6:** Chạy file test và `backend/tests/core`. Expected: đạt hết.

### Task 4: API

**Files:** Create `backend/app/schemas/srt_job.py`, `backend/app/modules/translation/srt_jobs_router.py`. Modify `api/v1/router.py`. Test `test_srt_jobs.py`, `contracts/snapshots/openapi.json`.

**Interfaces:** Produces `SrtJobResponse {id, fileName, cueCount, createdAt, markets: [{marketId, marketCode, status, progressPct, errorMessage}]}` và `SrtJobCreateResponse {jobs, rejected: [{fileName, reason}]}`. Các đường dẫn theo bảng API trong thiết kế.

- [x] **Step 1: Viết test đỏ:**
  - `test_upload_accepts_good_files_and_names_bad_ones`: gửi 1 file tốt, 1 file hỏng, 1 file trên 5 MB. Nhận 1 job và 2 mục `rejected` có đúng tên.
  - `test_upload_needs_a_market_and_at_most_twenty_files`: không có thị trường hoặc 21 file thì 422.
  - `test_upload_name_cannot_leave_the_job_folder`: tên `../../x.srt` chỉ ghi `source.srt` trong `job_dir`, `fileName` là `x.srt`.
  - `test_download_checks_market_code`: mã không thuộc job thì 404, không dùng mã để ghép đường dẫn trước khi đối chiếu với dòng trong bảng.
  - `test_requires_login`: mọi đường dẫn trả 401 khi không có token.
- [x] **Step 2:** Chạy. Expected: 404 vì chưa có đường dẫn.
- [x] **Step 3:** Viết router với `Depends(get_current_profile)`, gắn prefix `/srt-jobs`. Đọc tối đa 5 MB + 1 byte mỗi file.
- [x] **Step 4:** Cập nhật snapshot bằng `UPDATE_OPENAPI_SNAPSHOT=1`, kiểm tra diff chỉ có thêm. Chạy `backend/tests/contracts` và `lint-imports`. Expected: đạt.

### Task 5: Đường dẫn, menu và sự kiện tiến độ

**Files:** Create `features/srtTranslate/srtJobs.ts`, `services/srtJobsApi.ts`. Modify `utils/router.ts`, `Sidebar.tsx`, `App.tsx`, `types/transvoice.ts`, `transVoiceApi.ts`, `TransVoiceUploadContext.tsx`, `transVoiceUpload/types.ts`, `useTransVoiceEventListeners.ts`. Test `srtJobs.test.js`, `router.test.js`.

**Interfaces:** Produces `WorkspaceView` có thêm `"srt-translate"`; `subscribeSrtJobUpdates(listener) => unsubscribe`; trong `srtJobs.ts`: `applySrtJobEvent(jobs, event)`, `deriveJobStatus(job): "running" | "completed" | "failed" | "stopped"`, `filterJobs(jobs, {query, status})`, `validateSrtFiles(files): {accepted, rejected}`.

- [x] **Step 1: Viết test đỏ:**
  - `/translate-srt` đi và về đúng `{ workspace: "srt-translate", pipelineStep: 1 }`; `/translate` vẫn là bước 2.
  - `applySrtJobEvent` chỉ đổi đúng thị trường của đúng file, sự kiện của file lạ trả về nguyên mảng cũ.
  - `deriveJobStatus`: có thị trường đang chạy hoặc chờ là `running`; hết chạy mà có lỗi là `failed`; có thị trường đã dừng là `stopped`; tất cả xong là `completed`.
  - `validateSrtFiles` bỏ file không phải `.srt`, file trên 5 MB và file thứ 21, kèm lý do tiếng Việt.
- [x] **Step 2:** Chạy `node --test tests/client/srtJobs.test.js tests/client/router.test.js`. Expected: đỏ.
- [x] **Step 3:** Viết phần trên. `srt_job_update` đi tới listener riêng và không vào `applyTransVoiceSseEvent`.
- [x] **Step 4:** Chạy lại, thêm `phase3UploadContext` và `phase3TransVoiceContract`. Expected: đạt.

### Task 6: Giao diện trang

**Files:** Create `SrtTranslateWorkspace.tsx`, `SrtIntakePanel.tsx`, `SrtJobTable.tsx`. Modify `SrtCompareModal.tsx`.

- [x] **Step 1:** `SrtCompareModal`: `onDownloadLabeled` thành tùy chọn, không truyền thì ẩn mục đó. Bước dịch video không đổi.
- [x] **Step 2:** `SrtIntakePanel`: vùng kéo thả dùng được bằng bàn phím, danh sách file chờ gửi, ô tick thị trường, nút "Bắt đầu dịch" khóa khi thiếu file hoặc thị trường. Báo từng file bị bỏ kèm lý do.
- [x] **Step 3:** `SrtJobTable`: dùng `MarketProgressRow`, `StageStatusBadge`, `PaginationBar`. Có ô tìm, bộ lọc, các nút theo trạng thái. Xóa qua `ConfirmModal`.
- [x] **Step 4:** `SrtTranslateWorkspace`: tải danh sách, nghe `subscribeSrtJobUpdates`, tải lại khi kết nối tiến độ nối lại, mở cửa sổ so sánh bằng `/compare`.
- [x] **Step 5:** Chạy `uiCopyGuardrail`, `phase3SecurityAudit` và `npm run build`. Expected: đạt.
- [x] **Step 6:** Thử trên trình duyệt với thư mục dữ liệu tạm và nhà cung cấp dịch giả: gửi 2 file, 2 thị trường, xem tiến độ chạy, dừng, dịch lại, xem chi tiết, tải, xóa. Chụp giao diện tối và sáng.

### Task 7: Tài liệu và kiểm tra cuối

- [x] **Step 1:** Cập nhật `CHANGELOG.md`, `STATUS.md`, `PRD.md` (US-37, F-26), `architecture.md` (hai bảng, thư mục, "muốn sửa gì"), `decisions.md` (vì sao không dùng `dub_tasks`).
- [x] **Step 2:** Chạy toàn bộ test trong mục "Test sẽ chạy", các nhóm song song. Expected: đạt.
- [x] **Step 3:** `GN detect-changes --scope all`, so với danh sách file ở trên. Khác thì báo người dùng.
- [x] **Step 4:** Một lượt review độc lập bằng Opus trên toàn bộ diff, sửa lỗi nghiêm trọng và quan trọng kèm test.
