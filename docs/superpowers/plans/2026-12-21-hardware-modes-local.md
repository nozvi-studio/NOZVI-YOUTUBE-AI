# Chế độ phần cứng giới hạn cả card đồ họa, lưu trên từng máy: kế hoạch

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ba chế độ phần cứng giới hạn cả card đồ họa (nghỉ sau mỗi lượt, cỡ lô và số lô chờ khi tạo giọng), và chế độ được lưu trong một file trên từng máy thay vì trên cloud.

**Architecture:** `HardwareLimits` thêm 3 trường GPU. Làn `gpu_compute` của `resource_lanes` giữ chỗ thêm một khoảng nghỉ sau mỗi lượt. Một module nhỏ đọc và ghi `MEDIA_DATA_DIR/.nozvi_machine.json`; API và worker dùng nó thay cho `profiles.hardware_mode`.

**Tech Stack:** Python 3.12, FastAPI, pytest-asyncio; React 19 + TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-21-hardware-modes-local-design.md`

## Phạm vi (GitNexus và Grep)

- **Số file:** 1 module mới, 6 file sửa, test, snapshot API, tài liệu.
  - Mới: `backend/app/shared/machine_settings.py`
  - Sửa: `backend/app/shared/hardware_policy.py`, `backend/app/shared/resource_lanes.py`, `backend/app/worker/runner.py`, `backend/app/modules/auth/router.py`, `backend/app/modules/narration/narration_render.py`, `src/client/features/settings/components/HardwareSettingsField.tsx`
  - Test: `backend/tests/shared/test_hardware_policy.py`, `backend/tests/shared/test_resource_lanes.py`, mới `backend/tests/shared/test_machine_settings.py`, thêm vào `backend/tests/modules/narration/test_narration_grouping.py`; snapshot `backend/tests/contracts/snapshots/openapi.json`
  - Tài liệu: `CHANGELOG.md`, `docs/STATUS.md`, `docs/decisions.md`, `docs/architecture.md`, `docs/nozvi-pipeline.md`
- **Phần bị ảnh hưởng:** mọi việc dùng card đồ họa (OCR, Whisper, tạo giọng, tách âm) qua làn GPU; worker đọc chế độ; API cài đặt phần cứng; trang Cài đặt. Không đổi DB.
- **Rủi ro:** vừa. Làn GPU dùng chung cho nhiều bước; nghỉ sai có thể làm chậm hoặc treo. Có test nghỉ, hủy trong lúc nghỉ, và chế độ Tối đa không nghỉ.
- **Test sẽ chạy:** `backend/tests/shared`, `backend/tests/modules/narration`, `backend/tests/modules/tts`, `backend/tests/modules/ocr`, `backend/tests/modules/render`, `backend/tests/worker`, `backend/tests/contracts`, `lint-imports`, `npm run build`, `uiCopyGuardrail.test.js`.

## Global Constraints

- Nghỉ: `gpu_rest_ratio` 0 / 0,25 / 1,0; `GPU_REST_MAX_SEC = 30`.
- Cỡ lô: Tối đa và Cân bằng `settings.OMNIVOICE_BATCH_SIZE`; Nhẹ `min(settings.OMNIVOICE_BATCH_SIZE, 6)`.
- Lô chờ sẵn: 3 / 1 / 1.
- File máy: `Path(settings.MEDIA_DATA_DIR) / ".nozvi_machine.json"`, khóa `hardwareMode`, mặc định `balanced`.
- Không ghi `profiles.hardware_mode`, không migration.
- Import theo tầng: `machine_settings` ở `shared`, chỉ dùng `core.config`.

## Review Focus

- Việc bị hủy khi làn GPU đang nghỉ phải thoát ngay, không chờ hết khoảng nghỉ.
- OCR nhường lượt giữa chừng (`yield_to_others`) cũng nghỉ, nhưng không nhường cho chính nó.
- File máy bị hỏng hoặc thiếu không làm worker hay API lỗi.
- Đổi chế độ khi app đang chạy: worker nhận trong 5 giây; tạo giọng đang chạy giữ cỡ lô cũ tới hết video.
- Máy chỉ có worker gọi OmniVoice từ xa: không áp số lô chờ sẵn (giữ như hiện nay).

---

### Task 1: Giới hạn card đồ họa trong `HardwareLimits`

**Files:** `hardware_policy.py`, `test_hardware_policy.py`

**Interfaces:**
- Produces: `HardwareLimits.gpu_rest_ratio: float`, `HardwareLimits.omnivoice_batch_size: int`, `HardwareLimits.gpu_batches_in_flight: int`; `LIGHT_OMNIVOICE_BATCH_SIZE = 6`.

- [ ] **Step 1: Test hỏng**

```python
@pytest.mark.parametrize(("mode", "rest", "batch", "in_flight"), [
    ("max", 0.0, 32, 3), ("balanced", 0.25, 32, 1), ("light", 1.0, 6, 1)])
def test_gpu_limits_per_mode(monkeypatch, mode, rest, batch, in_flight):
    monkeypatch.setattr(hardware_policy.settings, "OMNIVOICE_BATCH_SIZE", 32)
    limits = hardware_policy.resolve_hardware_limits(mode, cpu_cores=16, ram_gib=32)
    assert (limits.gpu_rest_ratio, limits.omnivoice_batch_size, limits.gpu_batches_in_flight) == (rest, batch, in_flight)

def test_light_batch_never_exceeds_configured(monkeypatch):
    monkeypatch.setattr(hardware_policy.settings, "OMNIVOICE_BATCH_SIZE", 4)
    assert hardware_policy.resolve_hardware_limits("light", cpu_cores=16, ram_gib=32).omnivoice_batch_size == 4
```

- [ ] **Step 2:** Run `pytest backend/tests/shared/test_hardware_policy.py -q`. Expected: FAIL.
- [ ] **Step 3:** Thêm 3 trường và giá trị theo Global Constraints.
- [ ] **Step 4:** Run lại. Expected: PASS.

### Task 2: Làn GPU nghỉ sau mỗi lượt

**Files:** `resource_lanes.py`, `test_resource_lanes.py`

**Interfaces:**
- Produces: `PriorityLane.set_rest_ratio(ratio: float) -> None`; `GPU_REST_MAX_SEC = 30.0`; `ResourceLanes.configure_from_limits` gọi `gpu_compute.set_rest_ratio(limits.gpu_rest_ratio)`.

- [ ] **Step 1: Test hỏng** (thời gian nhỏ, dùng `time.monotonic`):
  - Tỷ lệ 1,0: việc A giữ 0,2 s; việc B xin lượt ngay sau khi A xong, chỉ vào được sau khoảng 0,2 s nữa (chấp nhận 0,15-0,5 s).
  - Tỷ lệ 0: B vào ngay (dưới 0,05 s).
  - Hủy trong lúc nghỉ: `cancel_event` của A được đặt khi đang nghỉ thì `hold` của A thoát trong 0,05 s và làn mở cho B.
  - `yield_to_others` khi có người chờ: người chờ vào sau khoảng nghỉ; khi không có ai chờ thì không nghỉ.
- [ ] **Step 2:** Run test. Expected: FAIL.
- [ ] **Step 3:** Ghi thời điểm lấy lượt trong `LaneSlot`. Khi đóng lượt (và khi nhường), nếu `rest_ratio > 0` thì giữ chỗ thêm `min(held * rest_ratio, GPU_REST_MAX_SEC)` giây trước khi trả, chờ bằng `asyncio.wait` cùng `cancel_event` để hủy là thoát.
- [ ] **Step 4:** Run `pytest backend/tests/shared -q`. Expected: PASS, kể cả `test_gpu_sharing.py`.

### Task 3: Lưu chế độ trên máy

**Files:** mới `machine_settings.py`, `test_machine_settings.py`, `runner.py`, `auth/router.py`

**Interfaces:**
- Produces: `machine_settings.load_hardware_mode(data_dir: Path | None = None) -> HardwareMode`, `machine_settings.save_hardware_mode(mode: str, data_dir: Path | None = None) -> HardwareMode`.

- [ ] **Step 1: Test hỏng:** thiếu file thì `balanced`; ghi `light` rồi đọc ra `light`; file hỏng (`{not json`) thì `balanced`; giá trị lạ thì `balanced`; ghi không để lại file tạm.
- [ ] **Step 2: Test hỏng cho API** (`TestClient` hoặc gọi hàm router với profile giả): `PUT /me/hardware {"mode": "light"}` ghi file máy, không đổi `profile.hardware_mode`; `GET` trả `mode` từ file máy và `effectiveLimits` có `gpuRestPercent` 50, `omnivoiceBatchSize`, `gpuBatchesInFlight` 1.
- [ ] **Step 3:** Run. Expected: FAIL.
- [ ] **Step 4:** Viết `machine_settings.py`. Router dùng nó và thêm 3 trường vào `HardwareEffectiveLimits` (`gpuRestPercent = round(100 * r / (1 + r))`). Worker `_sync_hardware_policy` thay truy vấn `Profile` bằng `load_hardware_mode()`.
- [ ] **Step 5:** `UPDATE_OPENAPI_SNAPSHOT=1` rồi chạy `test_openapi_snapshot.py`; chạy `backend/tests/contracts` và `backend/tests/worker`. Expected: PASS.

### Task 4: Tạo giọng theo giới hạn chế độ

**Files:** `narration_render.py`, `test_narration_grouping.py`

- [ ] **Step 1: Test hỏng:** đặt chế độ `light` (`hardware_policy.set_active_hardware_mode("light", apply_priority=False)`, trả lại `balanced` sau test), `OMNIVOICE_BATCH_SIZE` 32, 8 dòng khác nhân vật: các lô gửi đi có tối đa 6 câu.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** `batch_size = max(1, limits.omnivoice_batch_size)`; `max_in_flight = limits.gpu_batches_in_flight` khi làn là `gpu_compute`, giữ 1 khi gọi từ xa. Bỏ hằng `LOCAL_GPU_BATCHES_IN_FLIGHT` nếu không còn chỗ dùng.
- [ ] **Step 4:** Run `backend/tests/modules/narration backend/tests/modules/tts -q`. Expected: PASS.

### Task 5: Trang Cài đặt

**Files:** `HardwareSettingsField.tsx`

- [ ] **Step 1:** Thêm 3 trường vào kiểu `HardwareSettingsData.effectiveLimits`. Hiện thêm "Nghỉ card đồ họa: {gpuRestPercent}% thời gian" và "Cỡ lô tạo giọng: {omnivoiceBatchSize} câu". Thêm dòng "Chỉ áp dụng cho máy này." Cập nhật mô tả 3 chế độ theo spec.
- [ ] **Step 2:** `npm run build` và `node --test tests/client/uiCopyGuardrail.test.js`. Expected: PASS.

### Task 6: Tài liệu và kiểm tra thật

- [ ] **Step 1:** CHANGELOG, STATUS (chế độ lưu trên máy; bảng giới hạn), decisions (lưu trên máy, nghỉ GPU theo tỷ lệ), architecture (`machine_settings.py`), nozvi-pipeline (mục điều phối tài nguyên: làn GPU nghỉ theo chế độ).
- [ ] **Step 2:** Chạy thật trên máy này: bật máy chủ OmniVoice tạm, tạo giọng 40 câu ở chế độ Tối đa và Nhẹ, ghi thời gian và phần trăm card bận (`nvidia-smi` mỗi giây). Expected: Nhẹ bận khoảng 50%, chậm khoảng gấp đôi.
- [ ] **Step 3:** Chạy toàn bộ test ở Phạm vi, `GN detect-changes --scope all`, so với danh sách file. Không commit khi chưa được yêu cầu.
