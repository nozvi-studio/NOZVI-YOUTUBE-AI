# Tách âm 3 lớp cho video dài: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sidecar tách âm 3 lớp chạy xong video 2 giờ với RAM cố định, báo tiến độ, không lặng lẽ giảm chất lượng, và cài được bằng một lệnh.

**Architecture:** Sidecar chia âm thanh thành đoạn chồng nhau, chạy AI gỡ lời thoại + bộ lọc nhạc/tiếng động trên từng đoạn, ghép bằng crossfade và ghi dần ra đĩa. Việc tách chạy nền trong sidecar (`/jobs`), backend hỏi tiến độ và chỉ dừng khi quá lâu không tiến triển. Thiếu AI thì sidecar từ chối, backend dùng cách 2 lớp.

**Tech Stack:** FastAPI, NumPy, soundfile, `audio-separator` (BS-RoFormer), PANNs, httpx, React 19, PowerShell 5.1.

**Spec:** `docs/superpowers/specs/2026-12-18-sep3-long-video-design.md`

## Global Constraints

- Nhánh `fix/sep3-long-video`. Chỉ commit khi người dùng yêu cầu: các bước "Commit" bên dưới là điểm dừng để `git add`, commit chỉ khi đã được cho phép.
- Không emoji. Chữ trên giao diện là tiếng Việt tự nhiên, code và comment tiếng Anh. Không lộ thuật ngữ nội bộ trên giao diện.
- Test backend chạy bằng `.venv/Scripts/python -m pytest ...` từ thư mục gốc. Sidecar được import trong test bằng `import scripts.audio_sep3_server as srv` (môi trường chính có fastapi, numpy, soundfile; không có `audio_separator`).
- Đoạn mặc định 600 giây, chồng 2 giây: `AUDIO_SEP3_CHUNK_SECONDS=600`, `AUDIO_SEP3_OVERLAP_SECONDS=2`.
- `AUDIO_SEP3_TIMEOUT_SECONDS` (mặc định 900, tối thiểu 60) nghĩa mới: số giây không có tiến độ thì dừng.
- Phiên bản ghim: `torch==2.11.0+cu128`, `torchvision==0.26.0+cu128`, `torchaudio==2.11.0+cu128`, `onnxruntime-gpu==1.26.0`, `audio-separator[gpu]==0.49.1`, `audioread==3.1.0`, `panns-inference==0.1.1`. Kho PyTorch: `https://download.pytorch.org/whl/cu128`.
- PANNs: file nhãn và model nằm ở `Path.home() / "panns_data"` (gói đọc cứng đường dẫn này lúc import). Nhãn: `http://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv`. Model SED: `https://zenodo.org/record/3987831/files/Cnn14_DecisionLevelMax_mAP%3D0.385.pth?download=1`, lưu tên `Cnn14_DecisionLevelMax.pth`, hợp lệ khi lớn hơn 3e8 byte.
- Không đổi cách trộn âm ở render. Chế độ 2 lớp không đổi.

## Review Focus

1. Video ngắn hơn một đoạn hoặc ngắn hơn phần chồng (ví dụ 1,5 giây): phải ra đúng 1 đoạn, file đầu ra dài bằng nguồn. Test ở Task 1.
2. Đoạn cuối rất ngắn (ví dụ 600,5 giây): ghép không được mất hoặc nhân đôi mẫu, tổng độ dài bằng nguồn. Test ở Task 1.
3. Sidecar khởi động lại giữa chừng (backend hỏi job thì nhận 404): backend phải báo lỗi ngay và dùng 2 lớp, không chờ hết thời gian. Test ở Task 4.
4. Hai render cùng gửi việc: sidecar chạy lần lượt, việc thứ hai ở trạng thái `queued` và không làm hỏng việc đầu. Test ở Task 3.
5. Người dùng bật làm sạch sâu khi máy không mạng: tải PANNs lỗi thì vẫn ra file, `cleanup.speechGate` là `false`, không làm hỏng việc. Test ở Task 2.

---

### Task 1: Chia đoạn và ghép crossfade

Agent: tự làm (Opus). Thuật toán ghép phải chính xác từng mẫu.

**Files:**
- Create: `scripts/sep3_chunking.py`
- Test: `backend/tests/modules/render/test_sep3_sidecar.py` (mới)

**Interfaces:**
- Produces:
  - `plan_chunks(n_samples: int, sample_rate: int, chunk_sec: float, overlap_sec: float) -> list[tuple[int, int]]`: các cặp `(start, stop)` theo mẫu, đoạn sau bắt đầu ở `stop_trước - overlap`, đoạn cuối kết thúc đúng `n_samples`. `n_samples <= chunk` thì 1 đoạn `(0, n_samples)`. Nếu đoạn cuối ngắn hơn `overlap` thì gộp vào đoạn trước.
  - `class OverlapJoiner(path: Path, sample_rate: int, channels: int, overlap: int)`: `push(block: np.ndarray) -> None` nhận đúng khối của từng đoạn theo thứ tự, `close() -> None`. Ghi PCM_16 dần ra `path` bằng `soundfile.SoundFile(mode="w")`, chỉ giữ `overlap` mẫu cuối trong bộ nhớ. Vùng chồng trộn tuyến tính: mẫu thứ `i` = `prev*(1-w) + cur*w`, `w = (i+0.5)/overlap`.

- [ ] **Step 1: Viết test thất bại**

```python
from scripts import sep3_chunking as ch

def test_plan_chunks_covers_source_with_overlap():
    sr = 100
    chunks = ch.plan_chunks(n_samples=2500, sample_rate=sr, chunk_sec=10, overlap_sec=1)
    assert chunks[0] == (0, 1000)
    assert chunks[-1][1] == 2500
    for (a0, a1), (b0, b1) in zip(chunks, chunks[1:]):
        assert a1 - b0 == 100

def test_plan_chunks_short_source_is_one_chunk():
    assert ch.plan_chunks(150, 100, chunk_sec=10, overlap_sec=2) == [(0, 150)]

def test_plan_chunks_tiny_tail_is_merged():
    chunks = ch.plan_chunks(n_samples=1050, sample_rate=100, chunk_sec=10, overlap_sec=1)
    assert chunks[-1][1] == 1050
    assert all(b - a > 100 for a, b in chunks)

def test_overlap_joiner_preserves_length_and_constant_signal(tmp_path):
    # Split a constant signal by plan_chunks, push each slice, read back: length equal, all values equal.
    ...

def test_overlap_joiner_crossfades_linearly(tmp_path):
    # Chunk A ones, chunk B zeros, overlap 100: output in the overlap region decreases monotonically
    # from ~1 to ~0; before it 1.0, after it 0.0 (tolerance 1/32768 for PCM_16).
    ...
```

Hai test cuối viết đủ assertions như chú thích, tín hiệu 2 kênh, `sample_rate=100`.

- [ ] **Step 2: Chạy, phải lỗi**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_sep3_sidecar.py -q`
Expected: FAIL, `ModuleNotFoundError: scripts.sep3_chunking`

- [ ] **Step 3: Viết `plan_chunks` và `OverlapJoiner` trong `scripts/sep3_chunking.py`**

- [ ] **Step 4: Chạy lại, phải đạt**

Run: như Step 2. Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add scripts/sep3_chunking.py backend/tests/modules/render/test_sep3_sidecar.py
git commit -m "feat(sep3): plan audio chunks and join them with a crossfade"
```

### Task 2: Sidecar tách theo đoạn, chế độ nghiêm, health

Agent: tự làm (Opus).

**Files:**
- Modify: `scripts/audio_sep3_server.py`
- Test: `backend/tests/modules/render/test_sep3_sidecar.py`

**Interfaces:**
- Consumes: `plan_chunks`, `OverlapJoiner` (Task 1).
- Produces:
  - `class AiUnavailable(RuntimeError)` có thuộc tính `reason: str`.
  - `ai_status() -> tuple[bool, str]`: `(True, "")` khi import được `audio_separator.separator` và `torch.cuda.is_available()`, nếu không thì `(False, <lý do tiếng Anh ngắn>)`.
  - `class VocalRemover(Protocol)`: `split(chunk_wav: Path, work_dir: Path) -> tuple[Path, Path | None]` trả `(instrumental, vocals)`.
  - `RoformerRemover(model_dir: Path, model_name: str)`: nạp `Separator` một lần trong `__init__`, `split` gọi `separate`.
  - `_separate_video_to_3stem(video_path, music_out, sfx_out, dialogue_out=None, *, deep_clean=False, remover: VocalRemover | None = None, on_chunk: Callable[[int, int], None] | None = None, should_cancel: Callable[[], bool] | None = None, chunk_sec: float = CHUNK_SEC, overlap_sec: float = OVERLAP_SEC) -> dict`. `remover=None` thì gọi `ai_status()`, chưa sẵn sàng thì raise `AiUnavailable`, sẵn sàng thì tạo `RoformerRemover`. Trả `{"engine": ..., "dialogue": bool, "cleanup": {...}, "chunks": int}`. `on_chunk(done, total)` gọi sau mỗi đoạn. `should_cancel()` đúng thì raise `JobCancelled` (lớp mới) giữa hai đoạn.
  - `/health` thêm `aiReady: bool`, `aiReason: str`, bỏ `stemModel`.
  - `ensure_panns_files() -> Path | None`: tải 2 file PANNs bằng `urllib.request` vào `Path.home()/"panns_data"` (ghi file tạm rồi `os.replace`), trả đường dẫn model hoặc `None` khi lỗi.

Cách chạy mỗi đoạn: tách WAV 44,1 kHz stereo của cả video ra đĩa một lần (ffmpeg), đọc từng đoạn bằng `soundfile.read(start=, stop=)`, ghi đoạn ra WAV tạm, `remover.split`, bộ lọc `_split_harmonic_percussive_wav` trên phần nhạc nền của đoạn, làm sạch nếu bật, rồi `push` vào 3 `OverlapJoiner` (nhạc, tiếng động, thoại). Xóa file tạm của đoạn trước khi sang đoạn sau. Mã hóa m4a sau khi ghép xong. `_has_panns()` đổi sang `importlib.util.find_spec("panns_inference") is not None`, không import (import sẽ gọi `wget`). Chỉ import `panns_inference` sau khi `ensure_panns_files()` thành công. Bỏ `BANDIT_MODEL`. Endpoint cũ `/separate-3stem` và `/separate-3stem/upload` dùng hàm mới, `AiUnavailable` thì trả 503 `{"code": "ai_unavailable", "reason": ...}`.

- [ ] **Step 1: Viết test thất bại**

```python
def test_separate_requires_ai_when_no_remover(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "ai_status", lambda: (False, "audio_separator not installed"))
    with pytest.raises(srv.AiUnavailable):
        srv._separate_video_to_3stem(make_tone_video(tmp_path, seconds=3), tmp_path/"m.m4a", tmp_path/"s.m4a")

def test_separate_in_chunks_keeps_duration(tmp_path):
    # FakeRemover returns (chunk_wav, chunk_wav). 25 s source, chunk_sec=10, overlap_sec=1.
    calls = []
    result = srv._separate_video_to_3stem(src, music, sfx, dialogue, remover=FakeRemover(),
                                          on_chunk=lambda d, t: calls.append((d, t)), chunk_sec=10, overlap_sec=1)
    assert result["chunks"] == 3 and calls[-1] == (3, 3)
    assert abs(probe_duration(music) - 25.0) < 0.1 and abs(probe_duration(dialogue) - 25.0) < 0.1

def test_separate_stops_between_chunks_when_cancelled(tmp_path):
    with pytest.raises(srv.JobCancelled):
        srv._separate_video_to_3stem(src, music, sfx, remover=FakeRemover(), should_cancel=lambda: True,
                                     chunk_sec=10, overlap_sec=1)

def test_deep_clean_without_panns_files_still_produces_stems(monkeypatch, tmp_path):
    monkeypatch.setattr(srv, "_has_panns", lambda: True)
    monkeypatch.setattr(srv, "ensure_panns_files", lambda: None)
    result = srv._separate_video_to_3stem(src, music, sfx, remover=FakeRemover(), deep_clean=True,
                                          chunk_sec=10, overlap_sec=1)
    assert result["cleanup"]["speechGate"] is False and music.is_file()

def test_health_reports_ai_readiness(monkeypatch):
    monkeypatch.setattr(srv, "ai_status", lambda: (False, "torch has no CUDA"))
    body = TestClient(srv.app).get("/health").json()
    assert body["aiReady"] is False and body["aiReason"] == "torch has no CUDA"
```

`make_tone_video` dùng ffmpeg `lavfi sine` tạo m4a/mp4 có âm thanh; `probe_duration` dùng ffprobe. Đặt cả hai trong file test, dùng `resolve_ffmpeg_bin` như các test render khác.

- [ ] **Step 2: Chạy, phải lỗi**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_sep3_sidecar.py -q`
Expected: 5 test mới FAIL (`AttributeError: ai_status` ...).

- [ ] **Step 3: Sửa `scripts/audio_sep3_server.py` theo Interfaces**

- [ ] **Step 4: Chạy test sidecar và test cổng tiếng nói cũ**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_sep3_sidecar.py backend/tests/modules/render/test_render_quality.py -q`
Expected: tất cả đạt.

- [ ] **Step 5: Đo RAM thật trên GPU**

Chạy sidecar bằng `.venv-gpu-audio`, gọi `/separate-3stem` với đoạn 10 phút đã dùng khi chạy thử (`clip600`). Đo RAM cao nhất của tiến trình sidecar. Expected: dưới 8 GB, `engine` bắt đầu bằng `roformer:`.

- [ ] **Step 6: Commit**

```bash
git add scripts/audio_sep3_server.py backend/tests/modules/render/test_sep3_sidecar.py
git commit -m "fix(sep3): separate audio in chunks and refuse to run without the AI model"
```

### Task 3: Việc chạy nền trong sidecar

Agent: tự làm (Opus).

**Files:**
- Modify: `scripts/audio_sep3_server.py`
- Test: `backend/tests/modules/render/test_sep3_sidecar.py`

**Interfaces:**
- Consumes: `_separate_video_to_3stem`, `AiUnavailable`, `JobCancelled`, `ai_status` (Task 2).
- Produces (backend Task 4 dùng):
  - `POST /jobs`, body giống `LocalSeparateRequest`. `ai_status()` chưa sẵn sàng thì 503 `{"detail": {"code": "ai_unavailable", "reason": str}}`. Được nhận thì 202 `{"jobId": str}`.
  - `GET /jobs/{job_id}` trả `{"jobId", "state": "queued"|"running"|"done"|"failed"|"cancelled", "chunksDone": int, "chunksTotal": int, "progress": int (0-100), "result": dict | None, "error": str | None}`. `result` giống phản hồi `/separate-3stem` hiện nay. Không có thì 404.
  - `DELETE /jobs/{job_id}`: đặt cờ hủy, trả 202. Không có thì 404.

Một luồng worker duy nhất (`threading.Thread`, daemon) lấy việc từ `queue.Queue`, nên các việc chạy lần lượt. Trạng thái giữ trong dict có khóa. Việc đã xong được giữ 1 giờ rồi xóa. Tất cả endpoint kiểm tra `X-API-Key` như hiện nay.

- [ ] **Step 1: Viết test thất bại** (dùng `TestClient`, thay `srv._separate_video_to_3stem` bằng hàm giả chạy nhanh, có `threading.Event` để giữ việc)

```python
def test_job_runs_and_reports_result(monkeypatch): ...
    # POST -> 202 jobId; poll GET until state == "done"; result["engine"] == "fake"; progress == 100
def test_second_job_waits_for_first(monkeypatch): ...
    # first job blocked on an Event; second job state == "queued"; release; both end "done"
def test_cancel_marks_job_cancelled(monkeypatch): ...
    # fake raises JobCancelled when should_cancel() is True; DELETE -> 202; final state "cancelled"
def test_job_rejected_when_ai_missing(monkeypatch): ...
    # ai_status -> (False, "x"); POST /jobs -> 503, detail.code == "ai_unavailable"
def test_unknown_job_is_404(): ...
```

- [ ] **Step 2: Chạy, phải lỗi.** Run: như Task 2 Step 2. Expected: 5 test mới FAIL (404 ở `/jobs`).

- [ ] **Step 3: Thêm job API theo Interfaces**

- [ ] **Step 4: Chạy lại, phải đạt.** Expected: toàn bộ `test_sep3_sidecar.py` đạt, chạy 3 lần liên tiếp không lỗi (`-p no:randomly` không cần, chỉ chạy lại 3 lần để bắt lỗi do luồng).

- [ ] **Step 5: Commit**

```bash
git add scripts/audio_sep3_server.py backend/tests/modules/render/test_sep3_sidecar.py
git commit -m "feat(sep3): run separation as background jobs with progress and cancel"
```

### Task 4: Backend hỏi tiến độ, dừng khi đứng yên, báo `sep3AiReady`

Agent: tự làm (Opus).

**Files:**
- Modify: `backend/app/modules/render/audio_separator_3stem.py`, `backend/app/modules/render/router.py`, `backend/app/core/config.py` (chỉ comment nghĩa mới)
- Test: `backend/tests/modules/render/test_render_presets_and_3stem_mix.py`, `backend/tests/modules/render/test_video_render.py` (chỉ nếu test capabilities cần trường mới)

**Interfaces:**
- Consumes: job API của Task 3.
- Produces: `separate_3stem(...)` giữ nguyên chữ ký, thêm tham số `poll_interval_sec: float = 3.0`. Sidecar trên máy (`_is_local_sidecar_url`) đi đường `/jobs`. Sidecar ở xa vẫn dùng `/separate-3stem/upload`.

Hành vi: `POST /jobs`. 503 thì raise `AudioSep3Error("3-stem AI unavailable: <reason>")`. Sau đó cứ `poll_interval_sec` thì `GET /jobs/{id}`, `progress_cb(5 + progress * 85 // 100)`. Đồng hồ đứng yên reset mỗi khi `chunksDone` tăng. Lỗi mạng tạm thời được bỏ qua, chỉ tính vào đồng hồ đứng yên. 404 thì raise ngay (sidecar đã khởi động lại). Đứng yên quá `AUDIO_SEP3_TIMEOUT_SECONDS` thì `DELETE /jobs/{id}` rồi raise `AudioSep3Error("3-stem sidecar made no progress for N s")`. `failed` hoặc `cancelled` thì raise kèm `error`. `done` thì dùng `result` như phản hồi cũ (giữ nguyên phần kiểm file và ghi `sep3.json`, thêm `"chunks"` vào meta). Giữ `resource_lanes.lanes.gpu_compute.hold` quanh cả quá trình như hiện nay. `/render/capabilities` thêm `"sep3AiReady": bool(sep3_health and sep3_health.get("aiReady"))`.

- [ ] **Step 1: Viết test thất bại** (`httpx.MockTransport` như test hiện có, URL `http://127.0.0.1:8882`, `poll_interval_sec=0.01`)

```python
def test_local_sidecar_job_reports_progress_and_writes_meta(tmp_path): ...
    # GET returns running 1/3, then 2/3, then done with musicPath/sfxPath pointing at real >1 KB files;
    # progress_cb values increasing, last before return >= 90; sep3.json has "chunks": 3
def test_local_sidecar_stall_cancels_job(tmp_path, monkeypatch): ...
    # settings.AUDIO_SEP3_TIMEOUT_SECONDS patched to 0.05 (bypass the 60 floor by patching the attribute);
    # GET always running 1/3 -> AudioSep3Error "no progress"; a DELETE /jobs/<id> was sent
def test_local_sidecar_restart_fails_fast(tmp_path): ...
    # GET returns 404 -> AudioSep3Error immediately (elapsed < 1 s)
def test_local_sidecar_ai_unavailable(tmp_path): ...
    # POST /jobs 503 detail.code ai_unavailable -> AudioSep3Error containing "AI unavailable"
```

Thêm vào test capabilities hiện có (`test_video_render.py` dòng có `fake_sep3`): health giả có `"aiReady": True` thì phản hồi có `sep3AiReady is True`.

- [ ] **Step 2: Chạy, phải lỗi.** Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_render_presets_and_3stem_mix.py backend/tests/modules/render/test_video_render.py -q`. Expected: test mới FAIL.

- [ ] **Step 3: Sửa theo Interfaces**

- [ ] **Step 4: Chạy test bị ảnh hưởng**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render backend/tests/contracts -q` và `.venv/Scripts/lint-imports`
Expected: đạt hết. Nếu `test_openapi_snapshot` lỗi vì capabilities, cập nhật snapshot bằng `UPDATE_OPENAPI_SNAPSHOT=1` và xem diff chỉ có trường mới.

- [ ] **Step 5: Commit**

```bash
git add backend/app/modules/render/audio_separator_3stem.py backend/app/modules/render/router.py backend/app/core/config.py backend/tests/modules/render
git commit -m "fix(render): poll 3-stem jobs, stop on stalls and report AI readiness"
```

### Task 5: Giao diện báo "Thiếu AI"

Agent: Sonnet. Việc đơn giản, đã rõ.

**Files:**
- Create: `src/client/utils/sep3Status.ts`
- Modify: `src/client/types/render.ts`, `src/client/features/settings/components/SettingsWorkspace.tsx`, `src/client/features/transvoice/hooks/useRenderQueueOverrides.ts`
- Test: `tests/client/sep3Status.test.js` (mới)

**Interfaces:**
- Consumes: `sep3AiReady` từ `/render/capabilities` (Task 4).
- Produces: `describeSep3Status(caps: Pick<RenderCapabilitiesResponse, "sep3Configured" | "sep3Available" | "sep3Cuda" | "sep3AiReady">) -> { state: "not_installed" | "not_running" | "no_ai" | "ready_gpu" | "ready_cpu"; selectable: boolean; badgeLabel: string; warning: string }`. Hai component đổi `state` sang lớp badge của mình (`BADGE_NEUTRAL`, `BADGE_ROSE`, `BADGE_AMBER`, `BADGE_EMERALD`), giữ nguyên chữ hiện có cho các trạng thái cũ.

Chữ cố định cho trạng thái mới `no_ai`: `badgeLabel` = "Thiếu AI", `warning` = "Bộ tách 3 lớp chưa có AI gỡ lời thoại. Video sẽ được xử lý bằng chế độ 2 lớp.", `selectable` = true, badge màu hổ phách. Thứ tự xét: chưa cài, chưa chạy, thiếu AI, GPU, CPU. Trong `render.ts`, `sep3AiReady?: boolean` (thiếu thì coi là false).

- [ ] **Step 1: Viết test** `tests/client/sep3Status.test.js` (import từ `../../src/client/utils/sep3Status.ts` như `renderMaskOptions.test.js`): mỗi trạng thái 1 test, gồm trường hợp sidecar cũ không có `sep3AiReady` thì ra `no_ai`.
- [ ] **Step 2: Chạy, phải lỗi.** Run: `node --test tests/client/sep3Status.test.js`. Expected: FAIL, không tìm thấy module.
- [ ] **Step 3: Viết `sep3Status.ts`, thay logic trùng ở 2 component bằng hàm này.**
- [ ] **Step 4: Chạy test liên quan.** Run: `node --test tests/client/sep3Status.test.js tests/client/uiCopyGuardrail.test.js` và `npx tsc --noEmit`. Expected: đạt, 0 lỗi.
- [ ] **Step 5: Commit**

```bash
git add src/client/utils/sep3Status.ts src/client/types/render.ts src/client/features/settings/components/SettingsWorkspace.tsx src/client/features/transvoice/hooks/useRenderQueueOverrides.ts tests/client/sep3Status.test.js
git commit -m "feat(ui): show when the 3-stem separator is missing its AI model"
```

### Task 6: Cài đặt một lệnh

Agent: Sonnet viết, agent chính chạy kiểm tra cài lại từ đầu.

**Files:**
- Modify: `requirements-sep3.txt`, `setup/install.ps1`, `.gitignore`, `.env.example`, `SETUP.md`

**Interfaces:**
- Produces: `setup\install.ps1 -Sep3`. Chỉ chạy khi có card NVIDIA đạt driver tối thiểu, nếu không thì báo và bỏ qua. Gọi `bootstrap.ps1 -VenvDir .venv-gpu-audio -Extras sep3 -NoBackendRequirements -SkipFonts`, rồi kiểm tra bằng `.venv-gpu-audio\Scripts\python -c "import torch, audio_separator.separator; assert torch.cuda.is_available()"`. Lỗi thì `Stop-Setup` với thông báo tiếng Việt không dấu (giống các dòng khác trong script). Ghi trạng thái theo mã băm `requirements-sep3.txt`, cùng cách các phần khác bỏ qua khi đã cài.

`requirements-sep3.txt`: dòng đầu `--extra-index-url https://download.pytorch.org/whl/cu128`, rồi các phiên bản ghim ở Global Constraints cùng fastapi, uvicorn, pydantic, python-multipart, numpy, soundfile hiện có. Bỏ dòng ghi chú về DeepFilterNet, thay bằng ghi chú: không hỗ trợ trên Windows vì cần Rust. `.gitignore` thêm `.venv-gpu-audio/` và `.venv-gpu-inpaint/`. `.env.example` thêm `AUDIO_SEP3_CHUNK_SECONDS`, `AUDIO_SEP3_OVERLAP_SECONDS` (dạng comment) và sửa mô tả `AUDIO_SEP3_TIMEOUT_SECONDS`. `SETUP.md` thêm mục ngắn: cài tách 3 lớp, bật bằng dòng `AUDIO_SEP3_API_URL=http://127.0.0.1:8882` trong `.env`.

- [ ] **Step 1: Sửa các file**
- [ ] **Step 2: Cài lại từ đầu.** Đổi tên `.venv-gpu-audio` hiện có thành `.venv-gpu-audio.old`, chạy `powershell -NoProfile -ExecutionPolicy Bypass -File setup\install.ps1 -Sep3`. Expected: báo thành công, `pip check` không lỗi, `torch.__version__` là `2.11.0+cu128`, CUDA dùng được. Chạy lại lần 2: báo đã cài, bỏ qua. Đạt thì xóa `.venv-gpu-audio.old`.
- [ ] **Step 3: Commit**

```bash
git add requirements-sep3.txt setup/install.ps1 .gitignore .env.example SETUP.md
git commit -m "chore(setup): install the 3-stem separator with pinned GPU packages"
```

### Task 7: Chạy thật trên video 88 phút và cập nhật tài liệu

Agent: tự làm (Opus). Cần GPU và nghe thử.

**Files:**
- Modify: `docs/STATUS.md`, `docs/decisions.md`, `CHANGELOG.md`

- [ ] **Step 1: Chạy thật.** Bật sidecar mới ở cổng 8892, model tải vào `models/audio-sep3` (nơi app dùng thật). Gọi `POST /jobs` với `data/TT142422/TT142422.mp4`, đầu ra trong thư mục tạm của phiên (không ghi vào `data/`), bật làm sạch sâu. Theo dõi `GET /jobs/{id}` tới khi xong. Ghi: tổng thời gian, RAM cao nhất (phải dưới 8 GB), VRAM cao nhất, số đoạn.
- [ ] **Step 2: Kiểm tra chỗ ghép.** Cắt 6 giây quanh mỗi điểm ghép từ file thoại và nhạc, đưa đường dẫn cho người dùng nghe. Đo nhanh: không có bước nhảy biên độ lớn hơn 6 dB trong 50 ms quanh điểm ghép.
- [ ] **Step 3: Cập nhật tài liệu.** `STATUS.md`: bỏ dòng "chưa chạy thử với model thật" cho tách âm, thêm kết quả đo, giới hạn còn lại (không DeepFilterNet trên Windows, sidecar ở xa vẫn dùng đường tải lên cũ, render giữ lượt GPU suốt quá trình tách). `decisions.md`: thiếu AI thì dùng 2 lớp, không dùng bộ lọc. Bộ lọc cho nhạc và tiếng động vì không có model 3 lớp. Môi trường riêng. `CHANGELOG.md`: mục `fix/sep3-long-video`.
- [ ] **Step 4: Kiểm tra phạm vi.** Run: `npx -y gitnexus@1.6.12 analyze --index-only` rồi `npx -y gitnexus@1.6.12 detect-changes --scope all`. So danh sách file với Phạm vi trong spec. Có file ngoài danh sách thì dừng và báo.
- [ ] **Step 5: Commit**

```bash
git add docs/STATUS.md docs/decisions.md CHANGELOG.md
git commit -m "docs: record 3-stem long video results and decisions"
```
