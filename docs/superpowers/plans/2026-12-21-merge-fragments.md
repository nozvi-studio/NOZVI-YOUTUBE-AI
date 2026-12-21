# Gộp dòng phụ đề nói liền mạch khi tạo giọng: kế hoạch

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Với OmniVoice, các dòng liền nhau của cùng một giọng (cách nhau tối đa 0,6 giây, câu gộp tối đa 8 giây) được tạo giọng một lần như một câu.

**Architecture:** Một hàm thuần `group_cue_entries` trong module mới gộp danh sách `cue_entries` mà `narration_render.render` đã dựng. Phần batch, cache, ép khung giữ nguyên; chỉ đổi cách cộng tiến độ và ghi cảnh báo chất lượng theo từng dòng trong câu gộp.

**Tech Stack:** Python 3.12, pytest, pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-21-merge-fragments-design.md`

## Phạm vi (GitNexus và Grep)

- **Số file:** 1 file mới, 3 file sửa, 1 file test mới, 1 file test sửa, tài liệu.
  - Mới: `backend/app/modules/narration/narration_grouping.py`
  - Sửa: `backend/app/modules/narration/narration_render.py`
  - Hoàn tác: `backend/app/modules/translation/translation_engine.py`, `backend/app/modules/translation/srt_translator.py` (bỏ ngưỡng mới và `budget:v2`, giữ chặn bản rút gọn sai ngôn ngữ)
  - Test mới: `backend/tests/modules/narration/test_narration_grouping.py`
  - Test sửa: `backend/tests/modules/translation/test_srt_translation.py` (bỏ 2 test ngưỡng, giữ test sai ngôn ngữ)
  - Tài liệu: `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/architecture.md`, `docs/nozvi-pipeline.md`, ghi chú "đã thay" trong spec và plan `natural-pacing`
- **Phần bị ảnh hưởng:** bước tạo giọng OmniVoice (`narration_render.render`, gọi từ worker). Bước dịch quay về như `dev`, cộng phần chặn sai ngôn ngữ. Không đổi API, DB, giao diện, Gemini.
- **Rủi ro:** vừa. Tiến độ, cảnh báo chất lượng, cache và báo lỗi đều đi qua danh sách câu; mỗi chỗ có test.
- **Test sẽ chạy:** `backend/tests/modules/narration`, `backend/tests/modules/tts`, `backend/tests/modules/translation`, `backend/tests/worker`, `backend/tests/integration/test_qc_report_srt_engine_and_local_scan.py`, `backend/tests/integration/test_ocr_tuning_climax_and_speaker_knn.py`, `backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py`, `lint-imports`.

## Global Constraints

- `MERGE_MAX_GAP_MS = 600`, `MERGE_MAX_SPAN_MS = 8000`, `SLOT_MAX_SPILLOVER_MS = 1200` (đã có), khoảng cách an toàn 40 ms (đã có).
- Chỉ áp cho OmniVoice. Gemini không đổi.
- Comment tiếng Anh, tài liệu tiếng Việt, không emoji.
- Import theo tầng: `narration_grouping` chỉ import thư viện chuẩn.

## Review Focus

- Dòng cao trào giữa hai dòng thường cùng người: phải tách thành 3 câu (vai khác nhau).
- Câu gộp cuối video: khung thời gian dùng cuối câu + 1,2 giây.
- Tiến độ phải đạt đúng tổng số dòng có lời, kể cả khi trộn cache và tạo mới.
- Một câu gộp bị cảnh báo: mọi dòng trong câu đều hiện cảnh báo ở màn hình duyệt.
- Tiếng Nhật, Thái: nối không dấu cách; tiếng Hàn, Philippines, Việt: nối bằng dấu cách.

---

### Task 0: Hoàn tác siết ngưỡng dịch, giữ chặn sai ngôn ngữ

**Files:** `translation_engine.py`, `srt_translator.py`, `test_srt_translation.py`

- [ ] **Step 1:** Trong `translation_engine.py`, bỏ `OVER_BUDGET_*` và `exceeds_char_budget`, trả điều kiện lọc về `len(text) > max(round(max_chars * 1.35), max_chars + 8)`. Giữ điều kiện `not _wrong_language({idx: candidate})` trong vòng nhận bản rút gọn.
- [ ] **Step 2:** Trong `srt_translator.py`, bỏ `OVER_BUDGET_RULE_VERSION` khỏi import và khỏi `cache_hash`.
- [ ] **Step 3:** Trong test, bỏ `test_exceeds_char_budget`, `test_condense_pass_runs_for_short_cue_slightly_over_budget` và import `exceeds_char_budget`. Sửa `test_condensed_text_in_wrong_language_keeps_first_pass_text` để lượt rút gọn vẫn chạy với ngưỡng cũ: bản dịch lần đầu của dòng 1 dài hơn `max(round(6 * 1.35), 14)` = 14 ký tự (ví dụ 20 ký tự Hàn).
- [ ] **Step 4:** Run: `.venv/Scripts/python -m pytest backend/tests/modules/translation -q`. Expected: PASS. Rồi tạm bỏ điều kiện `_wrong_language` để thấy test sai ngôn ngữ đỏ, rồi trả lại.
- [ ] **Step 5:** `git diff dev -- backend/app/modules/translation` chỉ còn phần chặn sai ngôn ngữ.

### Task 1: Hàm gộp câu

**Files:**
- Create: `backend/app/modules/narration/narration_grouping.py`
- Test: `backend/tests/modules/narration/test_narration_grouping.py`

**Interfaces:**
- Produces:
  - `MERGE_MAX_GAP_MS: int = 600`, `MERGE_MAX_SPAN_MS: int = 8000`
  - `join_spoken_texts(parts: list[str]) -> str`
  - `group_cue_entries(entries: list[dict], *, spillover_ms: int, guard_ms: int = 40, max_gap_ms: int = MERGE_MAX_GAP_MS, max_span_ms: int = MERGE_MAX_SPAN_MS) -> list[dict]`
- Đầu vào: mỗi entry có `cue_index`, `line` (dict có `start`, `end`), `role`, `text`. Đầu ra: mỗi câu gộp có `cue_index` (của dòng đầu), `line` (bản sao dòng đầu, `end` = cuối dòng cuối), `lines` (các dòng gốc), `role`, `text` (nối), `max_duration_ms` (khung tính lại theo câu gộp kế tiếp). Một dòng đứng riêng cũng ra một câu gộp có `lines` một phần tử.

- [ ] **Step 1: Viết test hỏng**

```python
def _e(i, start, end, role="male", text="x"):
    return {"cue_index": i, "line": {"index": i, "group": i, "start": start, "end": end}, "role": role, "text": text}

def test_merges_same_role_with_short_gap():
    out = group_cue_entries([_e(0, 0, 800, text="우리 쪽"), _e(1, 900, 1700, text="밀수를")], spillover_ms=1200)
    assert len(out) == 1
    assert out[0]["text"] == "우리 쪽 밀수를"
    assert (out[0]["line"]["start"], out[0]["line"]["end"], out[0]["line"]["index"]) == (0, 1700, 0)
    assert [l["index"] for l in out[0]["lines"]] == [0, 1]
    assert out[0]["max_duration_ms"] == 1700 + 1200

def test_splits_on_role_change_gap_and_span():
    entries = [_e(0, 0, 800), _e(1, 900, 1700, role="female"), _e(2, 1800, 2400, role="female"),
               _e(3, 3100, 3500, role="female"),            # gap 700 > 600
               _e(4, 3600, 9000, role="female"), _e(5, 9100, 12000, role="female")]  # span > 8000
    assert [[l["index"] for l in g["lines"]] for g in group_cue_entries(entries, spillover_ms=1200)] == [[0], [1, 2], [3, 4], [5]]

def test_climax_line_between_normal_lines_is_its_own_group():
    entries = [_e(0, 0, 800), _e(1, 900, 1500, role="male_climax"), _e(2, 1600, 2200)]
    assert len(group_cue_entries(entries, spillover_ms=1200)) == 3

def test_window_stops_before_next_group():
    out = group_cue_entries([_e(0, 0, 800), _e(1, 1000, 1500, role="female")], spillover_ms=1200)
    assert out[0]["max_duration_ms"] == 1000 - 40       # next group starts at 1000
    assert out[1]["max_duration_ms"] == 500 + 1200       # last group: end + spillover

@pytest.mark.parametrize(("parts", "joined"), [
    (["우리 쪽", "밀수를"], "우리 쪽 밀수를"),
    (["今日は", "いい天気"], "今日はいい天気"),
    (["สวัสดี", "ครับ"], "สวัสดีครับ"),
    (["Hello", "there"], "Hello there"),
    (["Xin chào", "anh"], "Xin chào anh"),
])
def test_join_spoken_texts(parts, joined):
    assert join_spoken_texts(parts) == joined
```

- [ ] **Step 2:** Run: `.venv/Scripts/python -m pytest backend/tests/modules/narration/test_narration_grouping.py -q`. Expected: FAIL (module chưa có).
- [ ] **Step 3:** Viết `narration_grouping.py`. Khung của mỗi câu gộp: `max(end - start, min(end + spillover_ms, max(end, next_start - guard_ms)) - start)`; câu cuối dùng `end + spillover_ms`. Không dấu cách khi ký tự cuối phần trước và ký tự đầu phần sau đều thuộc Hán (U+4E00-9FFF, U+3400-4DBF), kana (U+3040-30FF) hoặc Thái (U+0E00-0E7F).
- [ ] **Step 4:** Run lại. Expected: PASS.

### Task 2: Dùng câu gộp trong bước tạo giọng OmniVoice

**Files:**
- Modify: `backend/app/modules/narration/narration_render.py`
- Test: `backend/tests/modules/narration/test_narration_grouping.py` (thêm test render)

**Interfaces:**
- Consumes: `group_cue_entries` từ Task 1.

- [ ] **Step 1: Viết test render hỏng** (dùng mẫu `_setup` và fake batch như `test_narration_empty_audio.py`; draft OmniVoice không giọng mẫu, `OMNIVOICE_BATCH_SIZE` 4):

```python
# lines: speaker 1 at 0-800 "우리 쪽", speaker 1 at 900-1700 "밀수를", speaker 2 at 3000-3800 "네"
async def test_render_synthesizes_fragments_as_one_sentence(...):
    ...  # fake batch records item texts
    assert sorted(sent) == ["네", "우리 쪽 밀수를"]
    assert progress[-1] == (3, 3, "encoding") or the last "synthesizing" call reports 3 of 3

async def test_qc_flag_on_merged_sentence_marks_every_line(...):
    ...  # fake batch fills qc_sink for the merged entry's cue_index with a flagged record
    report = narration.load_qc_report(task, market)
    assert sorted(c["start"] for c in report["cues"]) == [0, 900]

async def test_single_cue_path_also_merges(...):   # OMNIVOICE_BATCH_SIZE 1
    ...  # fake synthesize_omnivoice_cue_pcm records text
    assert sorted(seen) == ["네", "우리 쪽 밀수를"]
```

- [ ] **Step 2:** Run test. Expected: FAIL (đang tạo 3 lần riêng).
- [ ] **Step 3:** Sửa `narration_render.py`:
  - Sau khi dựng `cue_entries` (OmniVoice), thay bằng `group_cue_entries(cue_entries, spillover_ms=SLOT_MAX_SPILLOVER_MS)`. Có thể bỏ phép tính khung cũ trong vòng dựng, vì hàm gộp tính lại.
  - Tiến độ: mọi chỗ `completed += 1` hoặc `completed += len(chunk)` của OmniVoice đổi thành cộng `len(entry["lines"])`.
  - `_collect_qc` và `_flag_no_audio`: ghi một bản ghi cho mỗi dòng trong `entry.get("lines") or [entry["line"]]`, dùng `start`/`end` của dòng đó.
  - Gemini không đổi.
- [ ] **Step 4:** Run: `.venv/Scripts/python -m pytest backend/tests/modules/narration backend/tests/modules/tts backend/tests/worker -q`. Expected: PASS (kể cả `test_narration_empty_audio.py`, `test_narration_voice_ready.py`, `test_narration_mp3_quality.py`).

### Task 3: Tài liệu, đo lại và nghe thử

- [ ] **Step 1:** CHANGELOG (mục `feat/natural-pacing` viết lại theo hướng gộp câu), STATUS, decisions (bỏ dòng ngưỡng 10%, thêm dòng gộp câu với số liệu), architecture (`narration_grouping.py`), nozvi-pipeline (bước tạo giọng OmniVoice gộp dòng). Ghi đầu spec và plan `natural-pacing`: "Đã thay bằng 2026-12-21-merge-fragments".
- [ ] **Step 2:** Đo bằng chính `group_cue_entries` trên draft `TT142422` (ước lượng 8,15 / 7,22 ký tự/giây). Expected: dòng cần nhanh hơn 1,5 lần khoảng 1%.
- [ ] **Step 3:** Tạo lại bộ nghe thử 3 đoạn (phút 24:37, 28:42, 84:16) với bản dịch hiện có, tốc độ 1.0, có gộp câu, cạnh bản hiện tại. Ghi số dòng bị tăng tốc trên 1,25 lần.
- [ ] **Step 4:** Chạy toàn bộ test liệt kê ở Phạm vi và `lint-imports`. `GN detect-changes --scope all`, so với danh sách file. Không commit khi chưa được yêu cầu.
