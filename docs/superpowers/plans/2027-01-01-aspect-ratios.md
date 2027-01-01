# Thêm tỷ lệ khung hình khi xuất video: plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cho chọn 7 tỷ lệ khung hình khi xuất video (hiện có 2), và giữ phụ đề mới nằm đúng dải che khi cắt khung.

**Architecture:** Bước render đã đổi được khung theo bảng `ASPECT_PRESET_DIMENSIONS`, nên chỉ thêm dòng vào bảng này và cho mọi chỗ kiểm tra giá trị dùng chung nó. Frontend gom danh sách tỷ lệ về một file, thay cho 4 chỗ đang chép tay. Vị trí phụ đề được tính lại từ phần hình còn lại sau khi cắt.

**Tech Stack:** FastAPI, Pydantic, FFmpeg, React 19, TypeScript, `node --test`.

**Spec:** mục "Thiết kế" dưới đây.

## Thiết kế

| Giá trị | Nhãn trên giao diện | Kích thước xuất |
| --- | --- | --- |
| `original` | Giữ nguyên gốc | Như video gốc |
| `16:9` | 16:9 · ngang (YouTube) | 1920x1080 |
| `9:16` (đã có) | 9:16 · dọc (Shorts, TikTok, Reels) | 1080x1920 |
| `4:3` | 4:3 · ngang | 1440x1080 |
| `3:4` (đã có) | 3:4 · dọc | 1080x1440 |
| `1:1` | 1:1 · vuông | 1080x1080 |
| `4:5` | 4:5 · dọc (Facebook, Instagram) | 1080x1350 |
| `21:9` | 21:9 · màn ảnh rộng | 2520x1080 |

- Danh sách hiện ở hai nơi đã có ô chọn: Cài đặt (mặc định chung) và từng video ở bước 4.
- Cạnh ngắn luôn là 1080. Video gốc nhỏ hơn sẽ được phóng to. Chọn kích thước khác nằm ngoài plan này.
- Mặc định vẫn là `original`. Lựa chọn đã lưu trước đây giữ nguyên.
- Vị trí phụ đề: hiện được tính theo khung đã xuất, còn dải che nằm trên hình gốc. Ví dụ video 16:9 cắt thành 21:9 mất 12% ở đáy, dải che tụt xuống còn phụ đề ở lại nên chữ lệch lên trên dải mờ. Với kiểu "Cắt bớt", đặt phụ đề theo phần dải che còn thấy. Nếu dải che bị cắt mất, giữ vị trí cũ.
- "Thêm viền đen" và "Nền mờ" giữ vị trí phụ đề như hiện nay.

## Global Constraints

- Không đổi DB. Đổi API có chủ ý: cập nhật snapshot OpenAPI.
- Mọi kích thước xuất là số chẵn, cạnh ngắn 1080.
- Chữ trên giao diện là tiếng Việt, đúng nhãn trong bảng trên. Code và comment tiếng Anh. Không emoji.
- Không commit khi chưa được yêu cầu.

## Phạm vi ảnh hưởng

- **Số file: 11** (7 sửa, 2 tạo mới, 1 test sửa, 1 snapshot) cộng tài liệu:
  - Sửa `backend/app/schemas/render.py`, `backend/app/modules/render/render_config.py`, `backend/app/modules/render/render_subtitles.py`
  - Sửa `src/client/types/render.ts`, `src/client/utils/renderConfigStorage.ts`, `src/client/features/settings/components/RenderConfigPanel.tsx`, `src/client/features/transvoice/components/renderQueue/RenderQueueOverrideControls.tsx`
  - Tạo `src/client/utils/renderAspectOptions.ts`, `tests/client/renderAspectOptions.test.js`
  - Sửa `backend/tests/modules/render/test_render_quality.py`, `backend/tests/contracts/snapshots/openapi.json`
  - Tài liệu: `CHANGELOG.md`, `docs/STATUS.md`, `docs/nozvi-pipeline.md`, `docs/decisions.md`
- **Phần bị ảnh hưởng:** render đầy đủ, xem trước nhanh, Cài đặt > xuất video, hàng đợi bước 4. Không đụng SRT, dịch, giọng đọc, thị trường.
- **Rủi ro:** thấp ở Task 1 và 2. Trung bình ở Task 3: video dọc 9:16 đang xuất ra 3:4 kiểu "Cắt bớt" cũng đổi vị trí phụ đề (khớp dải che hơn).
- **Test sẽ chạy:** `backend/tests/modules/render`, `backend/tests/contracts`, `backend/tests/integration/test_translation_chain_glossary_and_disk_cleaner.py`; `node --test` cho `renderAspectOptions`, `renderMaskOptions`, `renderSeparationOptions`, `phase3SecurityAudit`, `uiCopyGuardrail`; `npm run build`.
- GitNexus không kết nối được, phạm vi trên tìm bằng Grep.

## Review Focus

- Cấu hình cũ trong trình duyệt có giá trị lạ hoặc thiếu: về `original`, không làm trống ô chọn.
- Video gốc đã đúng tỷ lệ đích: hình không bị cắt, phụ đề không đổi chỗ.
- Dải che bị cắt mất hoàn toàn (9:16 cắt thành 16:9): phụ đề vẫn nằm trong khung.
- Đổi tỷ lệ riêng của một video không làm mất lựa chọn che chữ và tách âm của video đó.
- Khung 2520x1080 mã hóa được bằng card đồ họa: thử thật một lần trên máy có NVIDIA (test tự động chỉ dùng CPU).

---

### Task 1: Backend nhận 5 tỷ lệ mới

**Files:** `backend/app/schemas/render.py:10`, `backend/app/modules/render/render_config.py:34-50,99,152`, `backend/tests/modules/render/test_render_quality.py`, snapshot OpenAPI

**Interfaces:**
- Produces: `ASPECT_PRESET_DIMENSIONS: dict[str, tuple[int, int]]` (7 dòng), `ASPECT_PRESETS: tuple[str, ...] = ("original", *ASPECT_PRESET_DIMENSIONS)`

- [ ] **Step 1: Viết test thất bại**

```python
def test_aspect_presets_match_the_api_and_keep_a_1080_short_side():
    assert set(get_args(render_schemas.AspectPreset)) == set(render_config.ASPECT_PRESETS)
    assert render_config.ASPECT_PRESET_DIMENSIONS == {
        "16:9": (1920, 1080), "9:16": (1080, 1920), "4:3": (1440, 1080), "3:4": (1080, 1440),
        "1:1": (1080, 1080), "4:5": (1080, 1350), "21:9": (2520, 1080),
    }

@pytest.mark.parametrize("preset", ["16:9", "4:3", "1:1", "4:5", "21:9"])
def test_new_aspect_presets_survive_normalizing(preset):
    assert render_config.normalize_subtitle_config({"aspectPreset": preset})["aspectPreset"] == preset
    assert render_config.normalize_task_render_overrides({"aspectPreset": preset}) == {"aspectPreset": preset}
```

  Thêm `test_new_aspect_presets_render_in_ffmpeg`: tham số hóa 5 tỷ lệ mới x 3 kiểu lấp khung, nguồn `testsrc` 360x640 dài 0,3 giây, dựng như `test_video_filter_aspect_fit_and_mask_run_in_ffmpeg`, kiểm `_probe_size(out) == ASPECT_PRESET_DIMENSIONS[preset]`.
  Dòng 86 của file này đang dùng `"4:3"` làm giá trị sai: đổi thành `"2:1"`.

- [ ] **Step 2: Chạy** `pytest backend/tests/modules/render/test_render_quality.py -q`. Expected: FAIL vì thiếu `ASPECT_PRESETS`.
- [ ] **Step 3: Sửa code.** Thêm giá trị vào `Literal` `AspectPreset`, thêm 5 dòng vào bảng kích thước, thay hai chỗ so với `("original", "9:16", "3:4")` bằng `ASPECT_PRESETS`.
- [ ] **Step 4: Chạy lại lệnh ở Step 2.** Expected: PASS.
- [ ] **Step 5: Cập nhật snapshot** với `UPDATE_OPENAPI_SNAPSHOT=1`, rồi chạy `backend/tests/contracts`. Expected: PASS, `git diff` của snapshot chỉ thêm giá trị ở hai enum `aspectPreset`.

### Task 2: Giao diện dùng chung một danh sách tỷ lệ

**Files:** tạo `src/client/utils/renderAspectOptions.ts` và `tests/client/renderAspectOptions.test.js`; sửa `types/render.ts:10`, `renderConfigStorage.ts:76-81,144-149`, `RenderConfigPanel.tsx:38-42,353-355`, `RenderQueueOverrideControls.tsx:112-141`

**Interfaces:**
- Produces:
  - `ASPECT_OPTIONS: readonly { value: AspectPreset; label: string }[]` (8 dòng, đúng thứ tự và nhãn trong bảng Thiết kế)
  - `aspectFromValue(value: unknown): AspectPreset | null`
  - `formatAspectShort(preset: AspectPreset | null | undefined): string` (`"Gốc"` hoặc chính tỷ lệ, ví dụ `"16:9"`)

- [ ] **Step 1: Viết test thất bại**

```js
test("the list offers the original frame and seven ratios", () => {
  assert.deepEqual(ASPECT_OPTIONS.map((o) => o.value),
    ["original", "16:9", "9:16", "4:3", "3:4", "1:1", "4:5", "21:9"]);
});
test("unknown values are not a ratio", () => {
  assert.equal(aspectFromValue("21:9"), "21:9");
  for (const bad of ["", "2:1", null, undefined, 9]) assert.equal(aspectFromValue(bad), null);
});
test("short names", () => {
  assert.equal(formatAspectShort("original"), "Gốc");
  assert.equal(formatAspectShort(undefined), "Gốc");
  assert.equal(formatAspectShort("4:5"), "4:5");
});
test("saved settings keep a new ratio and drop an unknown one", () => {
  // window.localStorage stub: {"aspectPreset":"1:1"} -> "1:1"; {"aspectPreset":"2:1"} -> "original"
});
```

- [ ] **Step 2: Chạy** `node --test tests/client/renderAspectOptions.test.js`. Expected: FAIL vì chưa có file.
- [ ] **Step 3: Viết file mới và thay các chỗ chép tay.** Cài đặt dùng nhãn đầy đủ. Hàng đợi bước 4 dùng tên ngắn (ô nhỏ) với dòng đầu `Theo chung (<tên ngắn>)`. Xóa `formatAspectShort` cũ trong `RenderConfigPanel.tsx`.
- [ ] **Step 4: Chạy** test ở Step 2 và 4 file test frontend còn lại trong phạm vi, rồi `npm run build`. Expected: PASS, build không lỗi kiểu.

### Task 3: Phụ đề nằm đúng dải che khi cắt khung

**Files:** `backend/app/modules/render/render_config.py`, `backend/app/modules/render/render_subtitles.py:128-136`, `backend/tests/modules/render/test_render_quality.py`

**Interfaces:**
- Produces: `subtitle_band_on_output(cfg: dict[str, object], source_width: int, source_height: int) -> tuple[float, float]`, trả `(marginBottomPct, maskHeightPct)` theo khung xuất, làm tròn 1 chữ số

Cách tính, chỉ khi `aspectFit == "crop"` và có tỷ lệ đích:

```
scale = max(out_w / src_w, out_h / src_h)
kept  = out_h / (src_h * scale)          # share of the source height still visible
cut   = (1 - kept) / 2 * 100             # percent lost at the bottom
bottom = max(0, (margin - cut) / kept)
top    = min(100, (margin + height - cut) / kept)
```

Nếu `top - bottom < MIN_MASK_HEIGHT_PCT` thì dải che coi như đã mất: trả `(margin, height)` ban đầu.

- [ ] **Step 1: Viết test thất bại** với dải mặc định (cách đáy 6, cao 14):

| Nguồn | Đích, kiểu | Kết quả |
| --- | --- | --- |
| 1920x1080 | `21:9`, crop | `(0.0, 10.6)` |
| 1080x1920 | `3:4`, crop | `(0.0, 10.0)` |
| 1080x1920 | `16:9`, crop (dải che mất) | `(6.0, 14.0)` |
| 1920x1080 | `9:16`, crop (không mất chiều cao) | `(6.0, 14.0)` |
| 1920x1080 | `16:9`, crop (đúng tỷ lệ) | `(6.0, 14.0)` |
| 1920x1080 | `1:1`, pad | `(6.0, 14.0)` |
| 1920x1080 | `original`, crop | `(6.0, 14.0)` |

  Thêm một test đọc `MarginV` trong file ASS: nguồn 1920x1080, `21:9`, crop cho `21` (hiện là `92`).

- [ ] **Step 2: Chạy** test. Expected: FAIL vì chưa có hàm.
- [ ] **Step 3: Viết hàm** và dùng nó trong `write_ass_subtitle_file` thay cho hai giá trị đọc thẳng từ `cfg`.
- [ ] **Step 4: Chạy** `backend/tests/modules/render` và file test integration trong phạm vi. Expected: PASS.
- [ ] **Step 5: Xem bằng mắt.** Dựng một khung hình 16:9 sang 21:9 kiểu cắt bằng FFmpeg với `testsrc` và phụ đề 2 dòng, xác nhận chữ nằm trong dải mờ.

### Task 4: Tài liệu

- [ ] `CHANGELOG.md`: mục `feat/aspect-ratios`. `docs/STATUS.md`: bước 4 có 7 tỷ lệ. `docs/nozvi-pipeline.md`: bảng kích thước và cách đặt phụ đề khi cắt khung. `docs/decisions.md`: vì sao phụ đề theo dải che khi cắt, nhưng giữ nguyên khi thêm viền.
