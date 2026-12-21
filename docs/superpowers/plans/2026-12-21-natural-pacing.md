# Siết ngân sách độ dài khi dịch: kế hoạch

> Đã thay bằng `2026-12-21-merge-fragments` (gộp câu). Thử nghiệm siết ngưỡng không giảm dòng đọc dồn ở đoạn khó và làm bản dịch kém đi, nên bỏ.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Câu dịch dài hơn ngân sách ký tự 10% (ít nhất 1 ký tự) được gửi lại cho AI rút gọn, để giọng đọc không phải kéo nén 3-4 lần.

**Architecture:** Thay điều kiện chọn câu vào lượt rút gọn có sẵn trong `translate_srt_cues_with_claude` bằng một hàm thuần `exceeds_char_budget`, và thêm phiên bản ngưỡng vào khóa bộ nhớ đệm lô dịch.

**Tech Stack:** Python 3.12, pytest, httpx MockTransport.

**Spec:** `docs/superpowers/specs/2026-12-21-natural-pacing-design.md`

## Phạm vi (GitNexus và Grep)

- **Số file sửa: 2 code, 1 test, 3 tài liệu.**
  - `backend/app/modules/translation/translation_engine.py`
  - `backend/app/modules/translation/srt_translator.py`
  - `backend/tests/modules/translation/test_srt_translation.py` (thêm test)
  - `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`
- **Phần bị ảnh hưởng:** bước dịch (lượt rút gọn câu vượt ngân sách, bộ nhớ đệm lô dịch). Gọi từ worker dịch. Không đổi API, DB, giao diện.
- **Rủi ro:** thấp. Mỗi lô có thể tốn thêm một lượt gọi AI. Video đang dịch dở dịch lại từ đầu một lần.
- **Test sẽ chạy:** `backend/tests/modules/translation`, `backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py`, `lint-imports`.

## Global Constraints

- Ngưỡng: `len(text) > max(round(max_chars * 1.1), max_chars + 1)`.
- Không đổi cờ `over_budget` ở `srt_compare.py`.
- Không emoji. Comment tiếng Anh, tài liệu tiếng Việt.

## Review Focus

- `max_chars` nhỏ (1-3 ký tự): mức tối thiểu +1 phải còn hiệu lực, không bắt câu đúng bằng ngân sách.
- Bản dịch rỗng (khối bị bỏ sót) không được tính là vượt ngân sách.
- Dịch lại video đã có bộ nhớ đệm phải chạy lại với ngưỡng mới.

---

### Task 1: Ngưỡng mới cho lượt rút gọn

**Files:**
- Modify: `backend/app/modules/translation/translation_engine.py`
- Test: `backend/tests/modules/translation/test_srt_translation.py`

**Interfaces:**
- Produces: `exceeds_char_budget(text: str, max_chars: int) -> bool` và hằng số `OVER_BUDGET_RATIO = 1.1`, `OVER_BUDGET_MIN_EXTRA = 1`, `OVER_BUDGET_RULE_VERSION = "v2"` trong `translation_engine.py`.

- [ ] **Step 1: Viết test hỏng**

```python
@pytest.mark.parametrize(("text_len", "max_chars", "expected"), [
    (7, 6, False), (8, 6, True), (11, 6, True),      # 0.8 s Korean cue: 11 chars was never caught
    (22, 20, False), (23, 20, True),                  # 10% allowance on longer cues
    (2, 1, False), (3, 1, True), (0, 6, False),       # floor of +1 char on tiny budgets
])
def test_exceeds_char_budget(text_len, max_chars, expected):
    assert exceeds_char_budget("x" * text_len, max_chars) is expected


def test_condense_pass_runs_for_short_cue_slightly_over_budget(tmp_path):
    # 1 cue of 0.8 s at 8 chars/s -> max_chars 6; pass 1 returns 11 chars, condense returns 5.
    # Old rule (1.35x and +8) skipped the condense call.
    ...  # same MockTransport pattern as test_translation_completes_over_budget_condense_per_batch_without_5pct_convoy
    assert call_log == [("pass1", 1), ("condense", 1)]
    assert result.cues[0].text == "12345"
```

- [ ] **Step 2: Chạy, xác nhận hỏng**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/translation/test_srt_translation.py -q -k "char_budget or slightly_over"`
Expected: FAIL (`exceeds_char_budget` chưa có; lượt rút gọn không chạy).

- [ ] **Step 3: Thêm `exceeds_char_budget` và dùng nó trong lọc `over_budget_items`**

Thay điều kiện `len(...) > max(round(item["max_chars"] * 1.35), item["max_chars"] + 8)` bằng `exceeds_char_budget(text, item["max_chars"])`.

- [ ] **Step 4: Chạy lại test dịch**

Run: `.venv/Scripts/python -m pytest backend/tests/modules/translation -q`
Expected: PASS, kể cả test rút gọn cũ.

### Task 2: Khóa bộ nhớ đệm lô dịch theo phiên bản ngưỡng

**Files:**
- Modify: `backend/app/modules/translation/srt_translator.py`

**Interfaces:**
- Consumes: `OVER_BUDGET_RULE_VERSION` từ Task 1.

- [ ] **Step 1:** Thêm `\0budget:{OVER_BUDGET_RULE_VERSION}` vào chuỗi băm `cache_hash`.
- [ ] **Step 2:** Run: `.venv/Scripts/python -m pytest backend/tests/modules/translation backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py -q` và `.venv/Scripts/lint-imports`. Expected: PASS.

### Task 3: Tài liệu và kiểm tra thật

- [ ] **Step 1:** Cập nhật CHANGELOG (mục `feat/natural-pacing`), STATUS (giới hạn đã biết: video cũ phải dịch lại; tốc độ thị trường người dùng tự đặt), decisions (ngưỡng 10% và lý do).
- [ ] **Step 2:** Kiểm tra số liệu: áp ngưỡng mới lên 400 câu đã đo (`fit_survey.json`), ghi tỷ lệ câu được đưa vào lượt rút gọn và tỷ lệ bao phủ nhóm đọc vội. Expected: khoảng 28% và 78%.
- [ ] **Step 3:** `GN detect-changes --scope all`, so với danh sách file ở trên. Không commit khi chưa được yêu cầu.
