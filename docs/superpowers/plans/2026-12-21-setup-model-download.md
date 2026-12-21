# Setup tải sẵn model OmniVoice: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Máy mới cài bằng setup có sẵn đúng model OmniVoice. Thiếu model thì server báo rõ cách sửa, không đoán thành tên kho HuggingFace rồi dừng.

**Architecture:** Script Python `scripts/fetch_models.py` tải model theo phiên bản ghim và kiểm tra SHA-256. `install.ps1` gọi nó khi máy có card NVIDIA. Server OmniVoice tách hàm xác định đường dẫn model thành hàm thuần, báo `ModelNotFound` khi đường dẫn cục bộ được cấu hình mà không có.

**Tech Stack:** Python 3.12, huggingface_hub (đã có trong môi trường GPU qua `omnivoice`), PowerShell 5.1.

**Spec:** Không có file riêng. Hướng "làm chính quy" người dùng duyệt ngày 2026-12-21, ghi ở mục Bối cảnh.

## Bối cảnh

Máy mới cài bằng setup: `.env` có `OMNIVOICE_MODEL_ID=./models/omnivoice`, setup không tải model, `_resolve_model_id` trả nguyên chuỗi khi thư mục không có, `OmniVoice.from_pretrained` coi đó là tên kho và báo `HFValidationError`, server dừng ngay vì `--preload`.

## Global Constraints

- Nhánh `fix/setup-model-download` từ `dev`. Chỉ commit khi người dùng cho phép.
- Model ghim: kho `k2-fsa/OmniVoice`, phiên bản `3fc979d1cd72492cd679c5ac2611e0d7ac047ba1`, thư mục `models/omnivoice`. SHA-256 (khớp bản đang chạy tốt trên máy dev, kiểm 2026-12-21):
  - `model.safetensors` `730839316de585f4c8298ec0e1712efc10fb19c6fa4e36eb741cb8d51ebcf6aa`
  - `audio_tokenizer/model.safetensors` `fe7c5e8785e0a05833e1bfc3e002ec7f55af21e306b2e7154a448c1f54ccfb0d`
  - `tokenizer.json` `408f669b7e2b045fdf54201d815bd364e6667dbd845115da81239c40bc6dcfd1`
- Chữ trên console của setup và launcher: tiếng Việt không dấu như các dòng hiện có. Không emoji.
- Không xóa hay sửa `models/` trên máy dev. Test dùng thư mục tạm.
- Model tách 3 lớp (RoFormer, PANNs) để sau khi nhánh `fix/sep3-long-video` vào `dev`.

## Review Focus

1. Thư mục model có nhưng thiếu một file hoặc file tải dở: phải tải lại, không coi là xong. Test ở Task 1.
2. `OMNIVOICE_MODEL_ID` là tên kho thật (`k2-fsa/OmniVoice`) hoặc để trống mà chưa có thư mục: giữ cách cũ (tải từ HuggingFace), không báo lỗi. Test ở Task 2.
3. `OMNIVOICE_MODEL_ID` dạng `models/omnivoice` (không có `./`) mà thư mục không có: phải báo thiếu model, không coi là tên kho. Test ở Task 2.
4. Máy không mạng tới HuggingFace: setup dừng ở bước kiểm tra mạng trước khi tải gì. Kiểm bằng đọc code (Task 3).

---

### Task 1: Script tải và kiểm model

**Files:** Create `scripts/fetch_models.py`. Test `backend/tests/scripts/test_fetch_models.py`.

**Interfaces:**
- `MODELS: dict[str, ModelSpec]`, `ModelSpec(repo_id: str, revision: str, local_dir: str, sha256: dict[str, str])`, khóa `"omnivoice"`.
- `verify_model(spec: ModelSpec, repo_root: Path) -> list[str]`: tên các file thiếu hoặc sai mã băm (rỗng là đạt).
- `fetch_model(name: str, repo_root: Path, *, download=snapshot_download) -> None`: đạt thì bỏ qua; chưa đạt thì `download(repo_id=, revision=, local_dir=)` rồi kiểm lại, vẫn sai thì raise `ModelFetchError`.
- CLI: `python scripts/fetch_models.py omnivoice [--check]`, exit 0 đạt, 1 lỗi (in thông báo không dấu).

Test: thư mục đủ file đúng mã băm thì `verify_model` rỗng và `download` không được gọi; thiếu một file thì `download` được gọi đúng `repo_id`, `revision`; tải xong vẫn sai mã băm thì `ModelFetchError`. Dùng `ModelSpec` giả với file nhỏ.

### Task 2: Server báo rõ khi thiếu model

**Files:** Modify `scripts/omnivoice_server.py`. Test `backend/tests/scripts/test_omnivoice_model_path.py`.

**Interfaces:**
- `class ModelNotFound(RuntimeError)`, `resolve_model_id(raw: str, repo_root: Path) -> str`.
- Quy tắc: trống hoặc `k2-fsa/OmniVoice` thì dùng `models/omnivoice` nếu có `config.json`, không thì trả `k2-fsa/OmniVoice`. Dạng đường dẫn (tuyệt đối, bắt đầu bằng `.`, có `\`, hoặc bắt đầu bằng `models/`): có thư mục thì trả đường dẫn tuyệt đối, không có thì raise `ModelNotFound` với thông báo "Khong tim thay thu muc model OmniVoice: <path>. Chay setup-nozvi.bat de tai model, hoac xoa dong OMNIVOICE_MODEL_ID trong .env.". Còn lại coi là tên kho.
- Lúc import không raise: lỗi được giữ lại, `_load_model` raise nó, `main()` với `--preload` ghi đúng thông báo đó vào log rồi thoát mã 1 (không in traceback).

### Task 3: Setup gọi script tải model

**Files:** Modify `setup/install.ps1`, `SETUP.md`, `.env.example`, `docs/STATUS.md`, `docs/decisions.md`, `CHANGELOG.md`.

- Có card NVIDIA: sau bước cài OmniVoice, chạy `.venv\Scripts\python scripts\fetch_models.py omnivoice`. Bỏ qua khi `$state["models"]` bằng phiên bản ghim và có `models\omnivoice\config.json`. Lỗi thì `Stop-Setup`.
- Kiểm tra mạng thêm `https://huggingface.co/` khi cần tải. Kiểm tra ổ đĩa thêm 4 GB khi chưa có model.
- `.env.example`: ghi rõ để trống `OMNIVOICE_MODEL_ID` là dùng `models/omnivoice` do setup tải.
- Kiểm tra: parse `install.ps1` không lỗi. Chạy thật `fetch_models.py omnivoice --check` trên máy dev (phải đạt, không tải gì). Chạy thật tải vào một thư mục tạm bằng `--dest` để chứng minh đường tải hoạt động, rồi xóa thư mục tạm.
