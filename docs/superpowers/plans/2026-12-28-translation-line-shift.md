# Sửa lỗi bản dịch lệch dòng: kế hoạch thực hiện

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mỗi dòng dịch luôn nằm đúng dòng gốc của nó, kể cả khi model gộp hoặc tách câu.

**Architecture:** Module mới `translation_alignment.py` tạo khóa đầu câu và quyết định câu nào được nhận. `translation_engine.py` dùng nó cho lượt dịch chính, lượt dịch lại và lượt rút gọn. Ba nhà cung cấp dùng chung một khai báo kết quả.

**Tech Stack:** Python 3.12, httpx, pytest.

**Spec:** [2026-12-28-translation-line-shift-design.md](../specs/2026-12-28-translation-line-shift-design.md)

## Global Constraints

- `source` dài 6 ký tự, đứng trước `text` trong kết quả. Nhóm dịch lại tối đa 10 câu, ngữ cảnh 3 câu mỗi phía.
- Test dùng model giả, không gọi dịch vụ thật. Task 4 gọi thật và **chỉ chạy khi người dùng đồng ý**.
- Không đổi prompt chung, API, giao diện hay cơ sở dữ liệu.
- Không commit cho đến khi người dùng yêu cầu. Chỉ chạy test bị ảnh hưởng.

## Phạm vi

5 file code, nhiều hơn ước tính 3 lúc đưa hướng: thêm một module nhỏ cho phần so khớp, và `srt_translator.py` để bỏ phần dịch dở cũ.

- **Mới (1):** `modules/translation/translation_alignment.py`
- **Sửa (4):** `modules/translation/translation_engine.py`, `translation_providers.py`, `claude_client.py`, `srt_translator.py`
- **Test (2):** mới `modules/translation/test_translation_alignment.py`; sửa `test_srt_translation.py` (thêm test, không đổi test cũ)
- **Tài liệu (4):** `CHANGELOG.md`, `docs/STATUS.md`, `docs/nozvi-pipeline.md`, `docs/decisions.md`

**Phần bị ảnh hưởng:** bước dịch của pipeline, trang Dịch SRT, và `condense_single_cue_text` (bước giọng đọc gọi khi câu quá dài). **Rủi ro: cao**, vì mọi bản dịch đều đi qua `translate_srt_cues_with_claude`. Không ảnh hưởng đọc phụ đề, giọng đọc, render.

**Test sẽ chạy:** backend `modules/translation`, `modules/narration`, `modules/tts`, `modules/pipeline`, `integration`, `worker`, và `lint-imports`.

## Review Focus

1. Câu lặp lại sát nhau ("怀川", "妈"): không bị từ chối nhầm, và hai câu giống nhau không làm cả lượt bị dịch lại (task 1).
2. Câu chỉ có dấu câu hoặc emoji: khóa rỗng sau khi bỏ dấu, vẫn phải nhận được (task 1).
3. Model trả thêm câu lạ hoặc trả hai lần một số thứ tự: câu lạ bị bỏ, lần khớp đầu tiên được giữ (task 1).
4. Người dùng bấm dừng trong lúc dịch lại: dừng trước lần gọi kế tiếp (task 2).
5. Lượt dịch lại bị lỗi mạng: báo lỗi như lượt chính, không lặng lẽ giữ câu gốc tiếng Trung (task 2).

---

### Task 1: So khớp câu trả về với câu gốc

**Files:** Create `translation_alignment.py`. Test `test_translation_alignment.py`.

**Interfaces:** Produces:
- `SOURCE_KEY_CHARS = 6`
- `source_key(text: str) -> str`: 6 ký tự đầu sau khi bỏ khoảng trắng hai đầu.
- `accept_entries(items: list[dict], returned: list[dict]) -> dict[int, str]`: `items` có `index` và `source`; trả về các câu được nhận, không gồm câu trống.

- [ ] **Step 1: Viết test đỏ**

```python
def _items(*texts):
    return [{"index": i, "source": source_key(t), "text": t} for i, t in enumerate(texts, 1)]

def _reply(*rows):
    return [{"index": i, "source": s, "text": t} for i, s, t in rows]

def test_shifted_lines_are_refused_and_the_rest_kept():
    items = _items("给你安排的事情少了", "多了这么多", "回去工作吧")
    reply = _reply((1, "给你安排的事", "A+B"), (2, "回去工作吧", "C"))
    assert accept_entries(items, reply) == {1: "A+B"}

def test_punctuation_spacing_and_case_do_not_matter():
    assert accept_entries(_items("Hello, you", "？！"), _reply((1, "hello ,", "A"), (2, "", "B"))) == {1: "A", 2: "B"}

def test_repeated_lines_are_accepted_in_place():
    assert accept_entries(_items("妈", "妈"), _reply((1, "妈", "A"), (2, "妈", "B"))) == {1: "A", 2: "B"}

def test_unknown_numbers_repeats_and_blanks_are_ignored():
    reply = _reply((1, "妈", "A"), (1, "妈", "X"), (9, "妈", "Y"), (2, "爸", " "))
    assert accept_entries(_items("妈", "爸"), reply) == {1: "A"}

def test_reply_without_any_source_counts_only_when_complete():
    items = _items("一", "二")
    assert accept_entries(items, [{"index": 1, "text": "A"}, {"index": 2, "text": "B"}]) == {1: "A", 2: "B"}
    assert accept_entries(items, [{"index": 1, "text": "A"}]) == {}
```

- [ ] **Step 2:** Chạy `pytest backend/tests/modules/translation/test_translation_alignment.py -q`. Expected: lỗi import.
- [ ] **Step 3:** Viết module. So khóa bằng cách giữ lại ký tự `isalnum()` rồi `casefold()`. Bỏ qua phần tử không phải dict hoặc số thứ tự không đọc được. Nhận trường hợp không có `source` thì ghi cảnh báo.
- [ ] **Step 4:** Chạy lại. Expected: 5 passed.

### Task 2: Dùng trong lõi dịch

**Files:** Modify `translation_engine.py`, `translation_providers.py`, `claude_client.py`. Test `test_srt_translation.py`.

**Interfaces:** Consumes `source_key`, `accept_entries`. Chữ ký `translate_srt_cues_with_claude` và `condense_single_cue_text` giữ nguyên.

- [ ] **Step 1:** Chạy các bộ test ở mục "Test sẽ chạy", ghi số test đạt làm mốc.
- [ ] **Step 2: Viết test đỏ**, dùng chuỗi nhà cung cấp giả:
  - `test_merged_lines_do_not_shift_the_rest`: 10 câu, lượt đầu gộp câu 4 và 5 rồi đếm tiếp. Kết quả câu 6 đến 10 là bản dịch của chính nó.
  - `test_merge_and_split_with_a_full_count_is_caught`: gộp câu 2-3, tách câu 7 làm hai, đủ 10 câu. Mọi câu đúng chỗ.
  - `test_stubborn_model_falls_back_to_one_line_at_a_time`: nhóm nào cũng trả lệch. Mỗi câu cuối cùng được gửi riêng và đúng chỗ, tổng số lần gọi không quá 1 + 1 + 10 cho 10 câu.
  - `test_correct_reply_makes_one_call`: không tốn lần gọi thừa.
  - `test_shifted_condense_reply_keeps_the_first_pass`: lượt rút gọn trả lệch `source` thì giữ bản đầu.
  - `test_failed_retry_reports_an_error`: lần dịch lại lỗi mạng thì ném `SrtTranslationError`.
  - `test_pause_stops_before_the_retry`: dừng sau lượt đầu thì không gọi thêm, ném `TranslationPausedError`.
- [ ] **Step 3:** Chạy. Expected: các test lệch dòng đỏ, `test_correct_reply_makes_one_call` xanh.
- [ ] **Step 4:** Khai báo kết quả: thêm `source` (chuỗi, bắt buộc, đứng giữa `index` và `text`). `claude_client.SUBMIT_TRANSLATIONS_TOOL` dùng lại `TOOL_NAME`, `TOOL_DESCRIPTION`, `TOOL_PARAMETERS` của `translation_providers`, không giữ hai bản khai báo.
- [ ] **Step 5:** Lõi dịch: gửi `source` trong mỗi câu và dặn "chép nguyên `source` của khối trước khi viết `text`; không gộp, không tách khối". Thay lượt vá câu thiếu bằng `_repair(items, accepted)` theo hai bước trong thiết kế. Lượt rút gọn nhận kết quả qua `accept_entries`, giữ nguyên điều kiện ngắn hơn và đúng ngôn ngữ. `condense_single_cue_text` gửi kèm `source` của chính câu đó.
- [ ] **Step 6:** Ghi log `event=translation_realigned batch=%d lines=%d single=%d` khi có câu phải dịch lại.
- [ ] **Step 7:** Chạy lại các bộ test ở step 1. Expected: bằng mốc cộng 7 test mới, không sửa test cũ.

### Task 3: Bỏ phần dịch dở của bản cũ

**Files:** Modify `srt_translator.py` (`translate_text_for_market`). Test `test_srt_translation.py`.

- [ ] **Step 1: Viết test đỏ** `test_partial_work_from_the_old_format_is_not_reused`: đặt sẵn một thư mục cache theo công thức cũ, engine giả nhận `cache_dir` khác thư mục đó.
- [ ] **Step 2:** Thêm `align:1` vào chuỗi tính `cache_hash`.
- [ ] **Step 3:** Chạy lại. Expected: đạt.

### Task 4: Đo với dịch vụ thật (cần người dùng đồng ý)

Gửi 6 lượt 50 câu của TT012410 và TT142422, gồm các lượt đã biết bị lệch, sang tiếng Hàn và tiếng Việt bằng model đang dùng. Kết quả chỉ ghi vào thư mục tạm.

- [ ] **Step 1:** Chạy cùng các câu đó bằng lõi cũ và lõi mới, cùng prompt và cấu hình.
- [ ] **Step 2:** Ghi lại: số câu phải dịch lại, số token và chi phí mỗi bên, thời gian mỗi bên.
- [ ] **Step 3:** Đọc từng câu của các lượt từng bị lệch để chắc nghĩa đúng dòng, kể cả trường hợp `source` đúng mà nghĩa là của câu bên cạnh.
- [ ] **Step 4:** Báo số liệu cho người dùng. Vẫn còn lệch thì dừng và báo, không tự thêm cách khác.

### Task 5: Tài liệu và kiểm tra cuối

- [ ] **Step 1:** Cập nhật `CHANGELOG.md`, `STATUS.md`, `nozvi-pipeline.md` (bước dịch), `decisions.md` (vì sao chép lại đầu câu).
- [ ] **Step 2:** Chạy các bộ test ở mục "Test sẽ chạy" và `lint-imports`, song song.
- [ ] **Step 3:** `GN detect-changes --scope all`, so với danh sách file ở trên.
- [ ] **Step 4:** Một lượt review độc lập bằng Opus trên diff, sửa lỗi nghiêm trọng và quan trọng kèm test.
