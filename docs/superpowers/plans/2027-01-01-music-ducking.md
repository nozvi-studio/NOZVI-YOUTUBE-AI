# Tự hạ nhạc nền khi nhân vật nói: plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Nhạc nền tự nhỏ lại khi có giọng lồng, rồi lên lại khi hết tiếng.

**Architecture:** FFmpeg `sidechaincompress` nén nhạc theo chính file giọng lồng. Ngưỡng thấp và tỷ lệ nén cao làm nhạc gần như tắt, tham số `mix` trộn lại nhạc gốc nên mức còn lại đúng theo phần trăm đã chọn, ít phụ thuộc giọng to hay nhỏ.

**Đã duyệt:** hướng 1 (hạ theo tiếng giọng), mặc định tắt. Hướng 2 (theo giờ phụ đề) không chọn vì nhạc vẫn nhỏ khi câu đọc xong sớm.

## Thiết kế

- Trường `musicDuckGain: number | null` trong cấu hình render. `null` là tắt (mặc định). Giá trị 0 đến 1 là mức nhạc khi có người nói, cùng thang với `musicGain`.
- Mức bằng hoặc cao hơn `musicGain`, hoặc `musicGain` bằng 0: không hạ gì.
- Tách 3 lớp: chỉ hạ nhạc, giữ tiếng động. Tách 2 lớp: hạ cả nền.
- Giọng dùng để dò được lấy trước thanh "Âm lượng giọng lồng", và được nối thêm khoảng lặng để nhạc không bị cắt khi file giọng ngắn hơn phim.
- Giao diện: Cài đặt > Âm thanh, ô bật tắt và thanh kéo "Nhạc nền lúc nhân vật nói". Bật lần đầu là 30%.

## Phạm vi ảnh hưởng

- **Số file: 11** cộng tài liệu: `render_config.py`, `render_filters.py`, `render_ffmpeg.py`, `render_preview.py`, `schemas/render.py`, `openapi.json`, `test_render_quality.py`, `types/render.ts`, `renderConfigStorage.ts`, `RenderConfigPanel.tsx`, `tests/client/renderMusicDuck.test.js` (mới).
- **Phần bị ảnh hưởng:** trộn âm khi render và xem trước, mục Âm thanh trong Cài đặt. Không có migration.
- **Rủi ro:** thấp. Khi tắt, lệnh FFmpeg giống hệt trước đây.
- **Test:** `backend/tests/modules/render`, `backend/tests/contracts`, test frontend liên quan, build, `lint-imports`.

## Review Focus

- File giọng ngắn hơn phim: nhạc cuối phim vẫn còn.
- Cấu hình cũ không có trường này: coi như tắt.
- Bật cùng "Âm gốc lúc nhân vật nói": phần thoại gốc không bị hạ theo và không lẫn nhạc trở lại.
- Kéo "Nhạc nền phim gốc" xuống dưới mức hạ: nhạc không to lên khi có người nói.
