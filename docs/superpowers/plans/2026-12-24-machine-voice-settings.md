# Cài đặt đọc riêng từng máy: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Giọng, tốc độ đọc, số ký tự/giây và câu cao trào của mỗi thị trường là cài đặt riêng của từng máy.

**Architecture:** Lưu phần đã chỉnh trong `data/.nozvi_machine.json`, theo mã thị trường. Một hàm trong `shared` ghép thị trường trên cloud với phần của máy và trả về bản sao chỉ để đọc. Mọi nơi dùng các mục này đọc qua hàm đó; trang Thị trường ghi các mục này vào file thay vì cloud.

**Tech Stack:** FastAPI, SQLAlchemy async, pytest.

**Spec:** [2026-12-24-machine-voice-settings-design.md](../specs/2026-12-24-machine-voice-settings-design.md)

## Global Constraints

- Không migration, không ghi lên Supabase ngoài các luồng sẵn có của app. Không đổi API, không sửa giao diện.
- Giao diện không ghi mục nào chung, mục nào riêng.
- Không đọc `.env`. Test dùng `tmp_path`, không đụng `data/` thật.
- Các mục riêng máy: `chars_per_second`, `tts_speaking_rate`, `tts_voice_male`, `tts_voice_female`, `tts_ref_audio_male`, `tts_ref_text_male`, `tts_ref_audio_female`, `tts_ref_text_female`, `tts_climax_config`.
- Mục chưa chỉnh lấy giá trị trên cloud. Không gán giá trị của máy vào đối tượng ORM `Market`.
- Không emoji. Comment tiếng Anh. Không thêm ngoại lệ `.importlinter`.

## Review Focus

1. Xóa giọng đã chọn trên máy: chuỗi rỗng phải được lưu và thắng giá trị trên cloud (Task 2).
2. File cài đặt hỏng hoặc bị sửa tay sai kiểu (tốc độ là chữ, số âm): bỏ qua mục đó, dùng giá trị cloud, không sập (Task 1).
3. Đổi mã thị trường: cài đặt của máy đi theo mã mới (Task 2).
4. Đổi chế độ phần cứng và lưu giọng xen kẽ: không mất mục nào trong file (Task 1).
5. Bản trùng cùng mã: cả hai đều đọc cùng cài đặt của máy (Task 1).

## Phạm vi

**17 file:** 8 backend, 4 test, 5 tài liệu. **Ảnh hưởng:** trang Thị trường, dịch, đối chiếu phụ đề, tạo giọng. Render, quét dữ liệu và giao diện không đổi. **Rủi ro:** trung bình.

---

### Task 1: Lưu và ghép cài đặt của máy

**Files:**
- Modify: `backend/app/shared/machine_settings.py`
- Create: `backend/app/shared/market_machine_settings.py`
- Test: `backend/tests/shared/test_machine_settings.py`

**Interfaces:**
- Produces (`machine_settings`): `load_market_settings(code: str, data_dir: Path | None = None) -> dict[str, Any]`, `save_market_settings(code: str, changes: dict[str, Any], data_dir: Path | None = None) -> None`, `rename_market_settings(old: str, new: str, data_dir: Path | None = None) -> None`. Khóa JSON `"markets"`, mã viết hoa. Dùng chung phần ghi thay thế file với `save_hardware_mode`, có `threading.Lock` quanh đọc-sửa-ghi.
- Produces (`market_machine_settings`): `MACHINE_MARKET_FIELDS: tuple[str, ...]`, `with_machine_settings(market) -> SimpleNamespace` (đủ cột của `Market`), `save_machine_settings(market, **changes) -> None`.

- [ ] **Step 1: Viết test**
  - `test_market_settings_stay_on_their_machine`: lưu `KR` khác nhau ở `tmp_path/"a"` và `tmp_path/"b"`, mỗi nơi đọc đúng số của mình.
  - `test_market_settings_and_hardware_mode_share_the_file`: lưu mode `max`, lưu KR, lưu mode `light`; cả KR và mode còn đúng.
  - `test_unset_fields_use_the_shared_market`: chỉ lưu `tts_speaking_rate=1.2`; kết quả có rate 1.2, `chars_per_second` của `Market` gốc, và `Market` gốc vẫn giữ rate cũ.
  - `test_duplicate_markets_read_the_same_settings`: hai `Market` khác id, cùng mã `KR`/`kr`.
  - `test_invalid_values_are_ignored`: file có `chars_per_second: "abc"`, `tts_speaking_rate: -1`, trường lạ; kết quả dùng giá trị của `Market`.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/shared/test_machine_settings.py -q`. Expected: test mới FAIL.
- [ ] **Step 3: Viết code.** Hợp lệ: `chars_per_second` trong (0, 50], `tts_speaking_rate` trong khoảng schema `CreateMarketRequest` cho phép, `tts_climax_config` là dict, còn lại là chuỗi.
- [ ] **Step 4:** Chạy lại lệnh Step 2 và `lint-imports`. Expected: đạt.
- [ ] **Step 5: Commit** `feat(settings): keep reading settings per machine and market code`

### Task 2: Trang Thị trường đọc và ghi cài đặt của máy

**Files:**
- Modify: `backend/app/modules/markets/market_service.py`
- Test: `backend/tests/modules/markets/test_markets_api.py`

**Interfaces:**
- Consumes: `with_machine_settings`, `save_machine_settings`, `rename_market_settings`.
- Produces: `serialize_market(market)` luôn trả giá trị của máy. `create_market` ghi giá trị ban đầu lên cloud như cũ. `update_market`, tải lên, xóa giọng và chọn giọng thư viện ghi các mục riêng vào file, không đổi `Market` và `updated_at` nếu chỉ sửa mục riêng.

- [ ] **Step 1: Viết test.** Fixture `market_api` đặt `settings.MEDIA_DATA_DIR` vào `tmp_path`.
  - `test_reading_settings_do_not_change_the_shared_market`: PATCH `ttsSpeakingRate`, `charsPerSecond`, `ttsClimaxConfig`; response có số mới, `market_api.db.markets[0]` giữ số cũ và `updated_at` cũ. Đổi `MEDIA_DATA_DIR` sang thư mục khác thì GET trả số ban đầu.
  - `test_shared_fields_still_reach_every_machine`: PATCH `name`, `langNotes`; máy kia thấy.
  - `test_cleared_voice_stays_cleared`: chọn giọng thư viện rồi DELETE; GET trả giọng rỗng dù `Market` trên cloud có giọng.
  - `test_settings_follow_a_renamed_code`: PATCH `code` KR sang KO; tốc độ đã chỉnh còn nguyên.
  - Sửa `test_library_voice_is_stored_as_a_path_every_machine_has` cho đúng: đường dẫn nằm trong response, không nằm trên `Market`.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/modules/markets -q`. Expected: test mới FAIL.
- [ ] **Step 3: Viết code.** Phát lại giọng (`get_market_voice_sample_path`) và phần cao trào đọc qua `with_machine_settings`.
- [ ] **Step 4:** Chạy lại Step 2 và `backend/tests/contracts`. Expected: đạt, snapshot không đổi.
- [ ] **Step 5: Commit** `feat(markets): save reading settings on this machine`

### Task 3: Dịch và tạo giọng dùng cài đặt của máy

**Files:**
- Modify: `translation/srt_translator.py` (chỗ nạp `market`), `translation/srt_compare.py` (nạp `all_markets` và nhánh dự phòng), `narration/router.py` (`context`), `narration/narration.py` (nạp `market` khi nhận việc), `narration/narration_draft.py` (`attach_provider_config`), đều trong `backend/app/modules/`
- Test: `backend/tests/modules/narration/test_speaker_narration.py`, `backend/tests/modules/translation/test_srt_translation.py`

**Interfaces:**
- Consumes: `with_machine_settings`. Chọn bản chuẩn (`canonical_markets`) trước, ghép cài đặt sau.

- [ ] **Step 1: Viết test**
  - `test_translation_uses_this_machines_characters_per_second`: cloud 8, máy 12; `srt_translator` gọi engine với 12.
  - `test_srt_compare_uses_this_machines_characters_per_second`.
  - `test_narration_uses_this_machines_voice_and_rate`: qua `context` rồi `attach_provider_config`; draft có giọng và `rate` của máy.
  - `test_narration_worker_uses_this_machines_characters_per_second`: việc `preparing` chia câu theo số của máy.
  - `test_missing_chosen_voice_stops_with_a_clear_message`: `ReviewError` đúng câu `"Máy này thiếu file giọng nam của thị trường KR. Hãy chọn lại giọng trong mục Thị trường."` (nữ: "giọng nữ").
  - Giữ test có sẵn `test_attach_provider_config_omnivoice_auto_fallbacks_to_c...`: chưa chọn giọng thì dùng giọng khuyên dùng. Nếu test này dùng đường dẫn thiếu file, đổi sang chưa chọn và ghi rõ trong commit.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest backend/tests/modules/{narration,translation} -q`. Expected: test mới FAIL.
- [ ] **Step 3: Viết code.**
- [ ] **Step 4:** Chạy lại Step 2 và `backend/tests/modules/pipeline`. Kiểm tra không sót: `grep -rnE 'chars_per_second|tts_speaking_rate|tts_ref_|tts_voice_|tts_climax_config' backend/app/modules`, mỗi nơi đọc từ thị trường phải nhận bản đã ghép.
- [ ] **Step 5: Commit** `feat(narration): use this machine's reading settings`

### Task 4: Tài liệu và kiểm tra cuối

**Files:** `CHANGELOG.md`, `docs/PRD.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/architecture.md`

- [ ] **Step 1:** PRD: bảng nơi lưu, quy tắc ở mục 3 và US-34 (đổi máy vẫn thấy đủ thị trường, nhưng phải tự chỉnh giọng và tốc độ). STATUS: bỏ giới hạn "tự dùng giọng khuyên dùng mà không báo"; thêm "hai máy có thể ra bản dịch và giọng khác nhau". decisions: thay dòng giọng dùng chung. CHANGELOG: bổ sung vào mục `feat/shared-markets`.
- [ ] **Step 2:** Chạy song song `backend/tests/modules/{markets,narration,translation,pipeline,render}`, `backend/tests/shared`, `backend/tests/contracts`, `lint-imports`, build. So `GN detect-changes` với danh sách file.
- [ ] **Step 3:** Review độc lập (Opus) từ `a1b4a4e` tới HEAD, sửa lỗi quan trọng.
- [ ] **Step 4: Commit** `docs: record per-machine reading settings`
