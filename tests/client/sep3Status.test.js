import assert from "node:assert/strict";
import test from "node:test";
import { describeSep3Status } from "../../src/client/utils/sep3Status.ts";

test("not configured -> not_installed and not selectable", () => {
  const s = describeSep3Status({
    sep3Configured: false,
    sep3Available: false,
    sep3Cuda: false,
    sep3AiReady: false,
  });
  assert.equal(s.state, "not_installed");
  assert.equal(s.selectable, false);
  assert.equal(s.badgeLabel, "Chưa cài đặt");
});

test("configured but unreachable -> not_running", () => {
  const s = describeSep3Status({
    sep3Configured: true,
    sep3Available: false,
    sep3Cuda: false,
    sep3AiReady: false,
  });
  assert.equal(s.state, "not_running");
  assert.equal(s.selectable, true);
  assert.equal(s.badgeLabel, "Chưa chạy");
});

test("running without AI model -> no_ai", () => {
  const s = describeSep3Status({
    sep3Configured: true,
    sep3Available: true,
    sep3Cuda: true,
    sep3AiReady: false,
  });
  assert.equal(s.state, "no_ai");
  assert.equal(s.selectable, true);
  assert.equal(s.badgeLabel, "Thiếu AI");
  assert.equal(
    s.warning,
    "Bộ tách 3 lớp chưa có AI gỡ lời thoại. Video sẽ được xử lý bằng chế độ 2 lớp."
  );
});

test("old sidecar without sep3AiReady -> no_ai", () => {
  const s = describeSep3Status({
    sep3Configured: true,
    sep3Available: true,
    sep3Cuda: true,
  });
  assert.equal(s.state, "no_ai");
});

test("AI ready with CUDA -> ready_gpu", () => {
  const s = describeSep3Status({
    sep3Configured: true,
    sep3Available: true,
    sep3Cuda: true,
    sep3AiReady: true,
  });
  assert.equal(s.state, "ready_gpu");
  assert.equal(s.badgeLabel, "Sẵn sàng (GPU)");
  assert.equal(s.warning, "");
});

test("AI ready without CUDA -> ready_cpu", () => {
  const s = describeSep3Status({
    sep3Configured: true,
    sep3Available: true,
    sep3Cuda: false,
    sep3AiReady: true,
  });
  assert.equal(s.state, "ready_cpu");
  assert.equal(s.badgeLabel, "Sẵn sàng (CPU)");
  assert.equal(
    s.warning,
    "Bộ tách 3 lớp đang chạy bằng CPU nên sẽ chậm hơn đáng kể."
  );
});
