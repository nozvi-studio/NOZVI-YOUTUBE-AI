# Chế độ phần cứng: giới hạn cả card đồ họa, lưu trên từng máy

Ngày: 2026-12-21. Nhánh: `feat/hardware-modes-local`.

## Mục tiêu và lý do

Người dùng chạy app trên máy đang làm việc khác (trình duyệt, dựng phim, game). Ba chế độ phải có nghĩa:

- **Tối đa:** dùng hết CPU và card đồ họa.
- **Cân bằng:** chừa một phần CPU và card đồ họa cho việc khác.
- **Nhẹ:** dùng vừa đủ để chạy.

Hiện tại chỉ CPU được giới hạn theo chế độ. Card đồ họa chạy hết sức ở cả 3 chế độ. Chế độ lưu theo tài khoản trên cloud (`profiles.hardware_mode`), nên mọi máy chung tài khoản dùng một chế độ. Người dùng muốn lưu trên từng máy, không lưu trên cloud.

## Không làm

- Không đổi giới hạn CPU hiện có của từng chế độ.
- Không xóa cột `profiles.hardware_mode` và không chạy migration trên cơ sở dữ liệu dùng chung. Chỉ thôi đọc và ghi cột đó.
- Không giới hạn bộ nhớ card bằng cách khác ngoài cỡ lô tạo giọng.
- Không đổi máy chủ OmniVoice hay sidecar tách 3 lớp.

## Thiết kế

### Giới hạn theo chế độ

| | Tối đa | Cân bằng | Nhẹ |
| --- | --- | --- | --- |
| CPU | Như hiện nay | Như hiện nay | Như hiện nay |
| Nghỉ card đồ họa sau mỗi lượt (`gpu_rest_ratio`) | 0 | 0,25 (card làm tối đa khoảng 80%) | 1,0 (card làm tối đa khoảng 50%) |
| Cỡ lô tạo giọng (`omnivoice_batch_size`) | `OMNIVOICE_BATCH_SIZE` | `OMNIVOICE_BATCH_SIZE` | `min(OMNIVOICE_BATCH_SIZE, 6)` |
| Lô tạo giọng chờ sẵn trên card máy này (`gpu_batches_in_flight`) | 3 | 1 | 1 |

Cỡ lô do người dùng quyết định, kể cả giữ cỡ lô theo `.env` cho Cân bằng sau khi được báo: lô lớn làm mỗi lượt card chạy lâu, nên ứng dụng khác có thể thấy nhịp giật rồi mượt xen kẽ. Mức 6 cho chế độ Nhẹ, và việc lấy số nhỏ hơn khi `.env` đặt dưới 6, là lựa chọn của người làm.

### Nghỉ card đồ họa

Mọi việc dùng card (OCR, Whisper, tạo giọng, tách âm) đều xin lượt ở `resource_lanes.lanes.gpu_compute`. Khi một lượt kết thúc sau `t` giây, làn đó giữ chỗ thêm `t × gpu_rest_ratio` giây (tối đa `GPU_REST_MAX_SEC = 30`) rồi mới cho việc khác vào. Trong lúc nghỉ, card không nhận việc mới từ app. Áp dụng cả tại điểm dừng của lượt dài (`yield_to_others`, OCR và tách âm nền gọi mỗi 60 giây), kể cả khi không ai chờ (sửa sau review). Whisper, tách âm 3 lớp, xóa chữ trên hình không có điểm dừng nên chỉ nghỉ ở cuối. Việc bị hủy trong lúc nghỉ thì thoát ngay. `configure_from_limits` đặt `rest_ratio` cho làn GPU. Các làn khác không nghỉ.

### Lưu chế độ trên máy

File `MEDIA_DATA_DIR/.nozvi_machine.json`, nội dung `{"hardwareMode": "balanced"}`, ghi bằng file tạm rồi đổi tên. Thiếu file hoặc file hỏng thì dùng "Cân bằng". Cả tiến trình API và worker chạy trên cùng máy nên đọc chung một file.

- `GET /api/v1/auth/me/hardware`: đọc chế độ từ file máy.
- `PUT /api/v1/auth/me/hardware`: ghi file máy, không ghi `profiles`.
- Worker (`_sync_hardware_policy`, 5 giây một lần): đọc file máy thay vì truy vấn `profiles`.
- Phản hồi API thêm `gpuRestPercent` (phần trăm thời gian nghỉ trên tổng, 0 / 20 / 50), `omnivoiceBatchSize`, `gpuBatchesInFlight`.

### Tạo giọng

`narration_render` lấy cỡ lô từ `hardware_policy.get_active_hardware_limits().omnivoice_batch_size` và số lô chờ sẵn từ `gpu_batches_in_flight` (chỉ khi OmniVoice chạy trên card máy này, như hiện nay).

### Giao diện

Trang Cài đặt giữ 3 nút. Thêm một dòng "Chỉ áp dụng cho máy này". Phần giới hạn hiện thêm: thời gian nghỉ card đồ họa, cỡ lô tạo giọng.

## Ràng buộc

- Đổi API nên cập nhật snapshot OpenAPI và chạy `backend/tests/contracts`.
- Chữ trên giao diện tiếng Việt tự nhiên, không lộ `.env`, `OmniVoice` có thể hiện vì đã có trên giao diện.
- Tài liệu: CHANGELOG, STATUS, decisions, architecture, nozvi-pipeline (mục điều phối tài nguyên).
