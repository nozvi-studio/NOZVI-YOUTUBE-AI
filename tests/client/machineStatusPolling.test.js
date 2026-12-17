import assert from "node:assert/strict";
import test from "node:test";
import { watchMachineStatus } from "../../src/client/features/settings/services/machineStatusPolling.ts";

for (const terminal of ["idle", "completed", "cancelled", "failed"]) {
  test(`stops polling when opening a machine with status ${terminal}`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const read = t.mock.fn(async () => terminal);
    const stop = watchMachineStatus(read);
    await Promise.resolve();
    t.mock.timers.tick(30_000);
    assert.equal(read.mock.callCount(), 1);
    stop();
  });
}

test("polls active jobs, recovers from a missed response and stops at completion", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const statuses = ["queued", undefined, "running", "cancelling", "completed"];
  const read = t.mock.fn(async () => statuses.shift());
  const stop = watchMachineStatus(read);
  for (let tick = 0; tick < 8; tick++) {
    await Promise.resolve();
    t.mock.timers.tick(3000);
  }
  assert.equal(read.mock.callCount(), 5);
  stop();
});
