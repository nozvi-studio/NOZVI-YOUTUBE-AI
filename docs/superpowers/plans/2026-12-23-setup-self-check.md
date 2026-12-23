# Setup tự kiểm tra và tải sẵn model: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chạy `setup-nozvi.bat` một lần là máy đủ thư viện, có sẵn model Whisper (và model tách 3 lớp khi `-Sep3`), tách 3 lớp được bật trong `.env`.

**Architecture:** Logic kiểm tra nằm trong Python để test được: `scripts/setup_checks.py` (so thư viện với requirements, thêm dòng `.env`), `scripts/fetch_models.py` (thêm Whisper), `scripts/audio_sep3_server.py` (thêm lệnh tải sẵn). `setup/install.ps1` chỉ gọi các lệnh này và quyết định bước nào chạy lại.

**Tech Stack:** Python 3.12 (`packaging`, `importlib.metadata`, `faster_whisper.utils.download_model`, `audio_separator`), Windows PowerShell 5.1.

**Spec:** `docs/superpowers/specs/2026-12-23-setup-self-check-design.md`

## Phạm vi (GitNexus và Grep)

| | |
| --- | --- |
| Số file sửa | 9 (3 code, 1 script cài đặt, 3 test, 2 tài liệu) + plan này |
| Tạo | `scripts/setup_checks.py`, `backend/tests/scripts/test_setup_checks.py` |
| Sửa | `scripts/fetch_models.py`, `scripts/audio_sep3_server.py`, `setup/install.ps1`, `backend/tests/scripts/test_fetch_models.py`, `backend/tests/modules/render/test_sep3_sidecar.py`, `CHANGELOG.md`, `docs/STATUS.md` |
| Phần bị ảnh hưởng | Chỉ quá trình cài đặt. `audio_sep3_server.py` chỉ thêm hàm và khối `__main__`, không đổi API của sidecar. Backend, worker, giao diện không đổi |
| Rủi ro | Trung bình thấp. Sai sót làm setup chạy lại bước cài Python không cần thiết, hoặc dừng ở bước tải model. Không đụng dữ liệu. `.env` chỉ được nối thêm một dòng |
| Test | `backend/tests/scripts`, `backend/tests/modules/render/test_sep3_sidecar.py`. Chạy thật `setup\install.ps1 -Sep3` trên máy này **khi người dùng đồng ý** (sẽ nối dòng vào `.env` và tải khoảng 1 GB) |

## Global Constraints

- Bước tải model chạy **sau** khi xác nhận có `.env`.
- Tương thích Windows PowerShell 5.1 và PowerShell 7.
- Script kiểm tra không cần mạng và không import thư viện nặng (không torch, không backend).
- Lỗi tải model là lỗi setup (exit 1), thông báo tiếng Việt không dấu như các bước khác (`[LOI] ...`, `[OK] ...`).
- Có `onnxruntime-gpu` thì yêu cầu `onnxruntime` coi như đã thỏa.
- Dòng thêm vào `.env`: đúng `AUDIO_SEP3_API_URL=http://127.0.0.1:8882`. Không thêm nếu đã có dòng bắt đầu bằng `AUDIO_SEP3_API_URL=` (bỏ khoảng trắng đầu dòng), kể cả khi giá trị khác. Dòng bị comment (`# AUDIO_SEP3_API_URL=...`) không tính là đã có.
- Không dùng emoji. Comment và code bằng tiếng Anh.

## Review Focus

1. `.env` không kết thúc bằng xuống dòng: dòng mới phải nằm trên dòng riêng, không dính vào dòng cuối. (Test ở Task 1.)
2. `.env` có BOM UTF-8 hoặc dòng CRLF: vẫn nhận ra dòng đã có, không thêm trùng, không làm hỏng BOM. (Test ở Task 1.)
3. Requirement có marker không áp dụng cho Windows (`; sys_platform != "win32"`) hoặc dòng tùy chọn pip (`--extra-index-url`): bỏ qua, không báo thiếu. (Test ở Task 1.)
4. `FASTER_WHISPER_DOWNLOAD_ROOT` trống: tải vào bộ nhớ đệm mặc định giống lúc chạy thật (`cache_dir=None`), không tạo thư mục rỗng tên `""`. (Test ở Task 2.)
5. Model Whisper đã có trong máy: không gọi mạng (`local_files_only=True` thành công thì dừng). (Test ở Task 2.)

---

### Task 1: `scripts/setup_checks.py`

**Files:**
- Create: `scripts/setup_checks.py`
- Test: `backend/tests/scripts/test_setup_checks.py`

**Interfaces:**
- Produces:
  - `find_requirement_problems(req_files: list[Path], installed: dict[str, str] | None = None) -> list[str]`: mỗi phần tử là một dòng mô tả, ví dụ `"requirements-ocr.txt: thieu jieba>=0.42.1"` hoặc `"...: sai phien ban x (co 1.0, can >=2)"`. `installed` là map tên chuẩn hóa (`packaging.utils.canonicalize_name`) sang phiên bản; `None` thì đọc từ `importlib.metadata.distributions()`.
  - `ensure_env_line(env_path: Path, key: str, value: str) -> bool`: trả `True` nếu đã nối thêm dòng, `False` nếu đã có.
  - CLI: `python scripts/setup_checks.py requirements <file>...` (in từng vấn đề, exit 1 nếu có, exit 0 và in `[OK] Thu vien day du.` nếu không); `python scripts/setup_checks.py env-line <env_path> <KEY> <value>` (in `[OK] Da them KEY vao .env.` hoặc `[OK] .env da co KEY.`, exit 0).

- [ ] **Step 1: Viết test (đều phải fail vì module chưa có)**

```python
def test_reports_missing_package(tmp_path):
    req = tmp_path / "r.txt"; req.write_text("jieba>=0.42.1\n")
    assert sc.find_requirement_problems([req], installed={}) == [f"{req.name}: thieu jieba>=0.42.1"]

def test_reports_wrong_version(tmp_path): # installed {"fastapi": "0.1"}, req "fastapi>=0.110" -> 1 problem containing "sai phien ban"
def test_ok_when_satisfied(tmp_path):     # installed {"jieba": "0.42.1"} -> []
def test_skips_options_comments_and_foreign_markers(tmp_path):
    # lines: "--extra-index-url https://x", "# c", "", 'uvloop; sys_platform != "win32"' on win32 -> []
    # mark with pytest.mark.skipif(sys.platform != "win32")
def test_onnxruntime_gpu_satisfies_onnxruntime(tmp_path):  # installed {"onnxruntime-gpu": "1.22.0"}, req "onnxruntime>=1.20" -> []
def test_name_normalization(tmp_path):    # req "Rapidocr_Onnxruntime>=1.4", installed {"rapidocr-onnxruntime": "1.4.4"} -> []

def test_env_line_appended_when_missing(tmp_path):
    env = tmp_path / ".env"; env.write_bytes(b"A=1\r\n# AUDIO_SEP3_API_URL=old\r\n")
    assert sc.ensure_env_line(env, "AUDIO_SEP3_API_URL", "http://127.0.0.1:8882") is True
    assert env.read_bytes().endswith(b"\r\nAUDIO_SEP3_API_URL=http://127.0.0.1:8882\r\n")

def test_env_line_newline_added_when_file_lacks_trailing_newline(tmp_path):
    # b"A=1" -> b"A=1\nAUDIO_SEP3_API_URL=...\n"  (uses \n when the file has no \r\n)
def test_env_line_kept_when_present_with_other_value(tmp_path):
    # b"\xef\xbb\xbf  AUDIO_SEP3_API_URL=http://10.0.0.5:8882\n" -> returns False, bytes unchanged
def test_cli_requirements_exit_codes(tmp_path, capsys):  # main(["requirements", str(req)]) with a missing pkg -> 1
```

Dùng `from scripts import setup_checks as sc` như `test_fetch_models.py`.

- [ ] **Step 2: Chạy test, xác nhận fail**

Run: `.venv/Scripts/python -m pytest backend/tests/scripts/test_setup_checks.py -q`
Expected: lỗi `ImportError` / `ModuleNotFoundError` cho `setup_checks`.

- [ ] **Step 3: Viết `scripts/setup_checks.py`**

Chỉ dùng thư viện chuẩn và `packaging`. Đọc requirements: bỏ dòng trống, dòng `#`, dòng bắt đầu bằng `-`, cắt comment cuối dòng. Marker không áp dụng thì bỏ qua. So phiên bản bằng `specifier.contains(v, prereleases=True)`. `onnxruntime` thỏa nếu `onnxruntime` hoặc `onnxruntime-gpu` khớp. `ensure_env_line`: đọc bytes, bỏ BOM khi so sánh, so từng dòng `line.strip().startswith(key + "=")`; xuống dòng dùng `\r\n` nếu file đã có `\r\n`, ngược lại `\n`; thêm xuống dòng trước nếu file không rỗng và không kết thúc bằng xuống dòng; ghi bằng chế độ nối (`ab`). Tạo file nếu chưa có không thuộc phạm vi (install.ps1 chỉ gọi khi `.env` tồn tại).

- [ ] **Step 4: Chạy test, xác nhận pass**

Run: `.venv/Scripts/python -m pytest backend/tests/scripts/test_setup_checks.py -q`
Expected: tất cả pass.

- [ ] **Step 5: Thử thật trên máy này**

Run: `.venv/Scripts/python scripts/setup_checks.py requirements backend/requirements.txt requirements-ocr.txt backend/requirements-omnivoice.txt requirements-onnx-gpu.txt`
Expected: `[OK] Thu vien day du.` (jieba đã cài, onnxruntime-gpu không bị báo).
Run: `.venv-gpu-audio/Scripts/python scripts/setup_checks.py requirements requirements-sep3.txt`
Expected: `[OK] Thu vien day du.`

- [ ] **Step 6: Commit**

```bash
git add scripts/setup_checks.py backend/tests/scripts/test_setup_checks.py
git commit -m "feat(setup): requirement check and .env line helper"
```

### Task 2: Tải sẵn Whisper trong `scripts/fetch_models.py`

**Files:**
- Modify: `scripts/fetch_models.py`
- Test: `backend/tests/scripts/test_fetch_models.py`

**Interfaces:**
- Produces:
  - `whisper_target() -> tuple[str, str | None]`: `(model, download_root)` đọc từ `backend.app.core.config.settings` (`FASTER_WHISPER_MODEL`, `FASTER_WHISPER_DOWNLOAD_ROOT`; root trống thành `None`). Thêm `ROOT_DIR` vào `sys.path` trước khi import, import bên trong hàm.
  - `fetch_whisper(model: str, download_root: str | None, *, download: Callable[..., str] = <faster_whisper.utils.download_model>) -> str`: gọi `download(model, cache_dir=download_root, local_files_only=True)` trước; lỗi thì tạo thư mục `download_root` (nếu có) rồi gọi `download(model, cache_dir=download_root)`. Trả đường dẫn model.
  - CLI: `python scripts/fetch_models.py whisper` (tên mới trong `choices`, không có trong `MODELS`). In `[OK] Model Whisper <model> da san sang: <path>` hoặc `[LOI] Khong tai duoc model Whisper <model>: ...` và exit 1. `--check` với `whisper`: chỉ thử `local_files_only=True`.

- [ ] **Step 1: Viết test**

```python
def test_whisper_uses_local_copy_without_network():
    calls = []
    def fake(model, cache_dir=None, local_files_only=False):
        calls.append(local_files_only); return "/cache/m"
    assert fm.fetch_whisper("large-v3-turbo", None, download=fake) == "/cache/m"
    assert calls == [True]

def test_whisper_downloads_when_missing_and_creates_root(tmp_path):
    root = tmp_path / "models" / "faster-whisper"
    # fake raises on local_files_only=True, returns path otherwise
    # assert calls == [True, False] and root.is_dir()

def test_whisper_empty_root_means_default_cache():
    # fetch_whisper("m", None, download=fake) -> fake received cache_dir=None both times; no "" directory created

def test_cli_whisper_reports_failure(monkeypatch, capsys):
    # monkeypatch fm.whisper_target -> ("m", None); fm.fetch_whisper raises OSError("net")
    # fm.main(["whisper"]) == 1 and "[LOI]" in output
```

- [ ] **Step 2: Chạy test, xác nhận fail**

Run: `.venv/Scripts/python -m pytest backend/tests/scripts/test_fetch_models.py -q`
Expected: 4 test mới fail (`AttributeError: fetch_whisper`), test cũ vẫn pass.

- [ ] **Step 3: Viết code** theo Interfaces. Giữ nguyên hành vi `omnivoice`. Cập nhật docstring đầu file (thêm dòng usage `whisper`).

- [ ] **Step 4: Chạy test, xác nhận pass**

Run: `.venv/Scripts/python -m pytest backend/tests/scripts -q`
Expected: tất cả pass.

- [ ] **Step 5: Thử thật** (model đã có trên máy này nên không tải):
Run: `.venv/Scripts/python scripts/fetch_models.py whisper --check`
Expected: `[OK] Model Whisper large-v3-turbo ...` (hoặc tên model đặt trong `.env`).

- [ ] **Step 6: Commit**

```bash
git add scripts/fetch_models.py backend/tests/scripts/test_fetch_models.py
git commit -m "feat(setup): prefetch the Faster-Whisper model"
```

### Task 3: Lệnh tải sẵn model tách 3 lớp

**Files:**
- Modify: `scripts/audio_sep3_server.py`
- Test: `backend/tests/modules/render/test_sep3_sidecar.py`

**Interfaces:**
- Produces:
  - `prefetch_models(*, remover_factory: Callable[[Path, str, Path], object] = RoformerRemover, panns: Callable[[], Path | None] = ensure_panns_files, has_panns: Callable[[], bool] = _has_panns) -> list[str]`: tạo `RoformerRemover(Path(MODEL_DIR).resolve(), ROFORMER_MODEL, <thư mục tạm>)` để tải và nạp model (đúng cách sidecar làm, `RoformerRemover` đã `mkdir` thư mục model). Nếu `has_panns()` thì gọi `panns()`; trả `None` là lỗi. Trả danh sách lỗi (rỗng là xong). Thư mục tạm xóa sau khi xong.
  - `if __name__ == "__main__":` nhận `--prefetch`: gọi `prefetch_models()`, in `[OK] Model tach 3 lop da san sang: <MODEL_DIR>` và exit 0, hoặc in từng `[LOI] ...` và exit 1. Không có `--prefetch` thì in hướng dẫn chạy bằng uvicorn và exit 2.

Ghi chú: sidecar không tự đọc `.env`, nên `MODEL_DIR` và `ROFORMER_MODEL` ở đây giống hệt khi `launch.ps1` chạy sidecar. Không thêm `load_dotenv`.

- [ ] **Step 1: Viết test**

```python
def test_prefetch_loads_roformer_and_panns(tmp_path):
    seen = []
    errors = srv.prefetch_models(
        remover_factory=lambda d, name, out: seen.append((name, out.is_dir())),
        panns=lambda: tmp_path / "ckpt", has_panns=lambda: True)
    assert errors == [] and seen == [(srv.ROFORMER_MODEL, True)]

def test_prefetch_reports_panns_failure():   # panns=lambda: None -> one error mentioning "PANNs"
def test_prefetch_skips_panns_when_not_installed():  # has_panns False -> panns never called, []
def test_prefetch_reports_roformer_failure():  # factory raises RuntimeError("x") -> one error mentioning "RoFormer"
```

- [ ] **Step 2: Chạy test, xác nhận fail**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_sep3_sidecar.py -q`
Expected: 4 test mới fail (`AttributeError: prefetch_models`).

- [ ] **Step 3: Viết code** theo Interfaces.

- [ ] **Step 4: Chạy test, xác nhận pass**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/render/test_sep3_sidecar.py -q`
Expected: tất cả pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/audio_sep3_server.py backend/tests/modules/render/test_sep3_sidecar.py
git commit -m "feat(sep3): prefetch command for the RoFormer and PANNs models"
```

### Task 4: Nối vào `setup/install.ps1`

**Files:**
- Modify: `setup/install.ps1`

**Interfaces:**
- Consumes: CLI của Task 1, 2, 3.

- [ ] **Step 1: Kiểm tra thư viện trong phần kiểm tra trước khi cài** (sau khi tính `$needPython`, trước khi tính dung lượng và mạng):
  - Nếu `.venv` có và `$needPython` là false: chạy `setup_checks.py requirements` với `backend\requirements.txt`, `requirements-ocr.txt`, và khi `$hasNvidia` thêm `backend\requirements-omnivoice.txt`, `requirements-onnx-gpu.txt`. Exit khác 0 thì `Write-Warn2 "Thu vien Python thieu hoac sai phien ban, se cai bo sung."` và đặt `$needPython = $true`.
  - Nếu `.venv-gpu-audio` có và `$needSep3` là false: chạy bằng `$Sep3Python` với `requirements-sep3.txt`. Lỗi mà `$wantSep3` thì đặt `$needSep3 = $true`. Lỗi mà không có `-Sep3` thì chỉ cảnh báo `"Tach am 3 lop thieu thu vien. Chay lai setup voi -Sep3 de cai bo sung."`.
  - Bước 2 và 2c hiện dùng lại điều kiện stamp trực tiếp: đổi để dùng `$needPython` / `$needSep3` (đã tính sẵn), để kết quả kiểm tra có hiệu lực.

- [ ] **Step 2: Bước 6 sau khi xác nhận có `.env`** (thay `Write-Ok "Da co file .env. Cai dat hoan tat."; exit 0` bằng):
  - `Push-Location $RepoRoot`, chạy `$VenvPython scripts\fetch_models.py whisper` qua `Invoke-Native` với mô tả `"Tai model Whisper"`, rồi `Pop-Location` (đường dẫn tương đối trong `.env` tính từ thư mục gốc, như khi app chạy).
  - Nếu `$wantSep3` và `.venv-gpu-audio` có: `Push-Location $RepoRoot`, `Invoke-Native $Sep3Python @("-m", "scripts.audio_sep3_server", "--prefetch") "Tai model tach 3 lop"`, `Pop-Location`. Sau đó `Invoke-Native $VenvPython @("scripts\setup_checks.py", "env-line", (Join-Path $RepoRoot ".env"), "AUDIO_SEP3_API_URL", "http://127.0.0.1:8882") "Bat tach 3 lop trong .env"`.
  - Cuối cùng `Write-Ok "Cai dat hoan tat."; exit 0`.
  - Bỏ câu nhắc thêm dòng `AUDIO_SEP3_API_URL` ở cuối bước 2c (giờ setup tự thêm), sửa docstring `.DESCRIPTION` (bước 5 và 6, câu "Enable it afterwards with AUDIO_SEP3_API_URL in .env").
  - Thêm `https://huggingface.co/` vào danh sách kiểm tra mạng khi `.venv` chưa có (máy mới chắc chắn cần tải Whisper). Không ước lượng thêm dung lượng: ngưỡng 20 GB / 10 GB cho máy mới đã đủ chỗ.

- [ ] **Step 3: Kiểm tra cú pháp bằng PowerShell 5.1**

Run: `powershell -NoProfile -Command "$null = [System.Management.Automation.Language.Parser]::ParseFile('setup\install.ps1', [ref]$null, [ref]$e); $e.Count"`
Expected: `0`

- [ ] **Step 4: Chạy thật trên máy này, chỉ khi người dùng đồng ý** (nối dòng vào `.env`, tải khoảng 1 GB model tách 3 lớp):

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File setup\install.ps1 -Sep3`
Expected: lần 1 có `[OK] Thu vien day du.` hai lần, bước 2 và 2c "bo qua", Whisper `[OK]` không tải, model tách 3 lớp tải xong, `[OK] Da them AUDIO_SEP3_API_URL vao .env.`, exit 0. Lần 2: `[OK] .env da co AUDIO_SEP3_API_URL.`, không tải gì.

- [ ] **Step 5: Commit**

```bash
git add setup/install.ps1
git commit -m "feat(setup): verify packages every run and prefetch models after .env"
```

### Task 5: Tài liệu

**Files:**
- Modify: `CHANGELOG.md` (mục nhánh `feat/setup-self-check`: đã xong, còn lại, kiểm tra), `docs/STATUS.md` (sửa dòng "Setup chỉ tải sẵn model OmniVoice..." thành: setup tải sẵn OmniVoice, Whisper, và model tách 3 lớp khi `-Sep3`; phân biệt người nói, nhận giới tính, tách 2 lớp vẫn tải khi dùng lần đầu. Ghi thêm: setup kiểm tra thư viện mỗi lần chạy và tự thêm `AUDIO_SEP3_API_URL` khi `-Sep3`).

- [ ] **Step 1: Sửa hai file.** Không chạy test (chỉ tài liệu).
- [ ] **Step 2: Commit**

```bash
git add CHANGELOG.md docs/STATUS.md docs/superpowers/plans/2026-12-23-setup-self-check.md
git commit -m "docs: setup self-check changelog and status"
```

## Kiểm tra cuối

- `.venv/Scripts/python -m pytest backend/tests/scripts backend/tests/modules/render/test_sep3_sidecar.py -q`: pass.
- `.venv/Scripts/lint-imports`: OK (script ngoài `backend/` nhưng chạy cho chắc).
- `GN detect-changes --scope all` khớp danh sách file ở trên.
