import assert from "node:assert/strict";
import test from "node:test";
import { mergeImported, mergeNewer, tableProblem } from "../../src/client/services/filmApi.ts";
import { applyTransVoiceSseEvent } from "../../src/client/utils/transvoiceLabels.ts";

const row = (source, target = source, more = {}) => ({
  source, target, gender: "unknown", address: "", isNew: false, ...more,
});

test("an imported file wins for the same name and removes nothing", () => {
  const merged = mergeImported(
    [row("林动", "cũ"), row("Li", "giữ")],
    [row("青竹", "Thanh Trúc"), row("林动", "mới", { gender: "male" })]
  );
  assert.deepEqual(merged, [row("林动", "mới", { gender: "male" }), row("Li", "giữ"), row("青竹", "Thanh Trúc")]);
  assert.deepEqual(mergeImported([row("Li", "cũ")], [row("LI", "mới")]).map((r) => r.target), ["mới"]);
});

test("after a conflict the edits stay and only new names of the server are added", () => {
  const loaded = [row("a"), row("b"), row("c")];
  const edited = [row("a", "sửa"), row("c"), row("d", "tự thêm")];
  const server = [row("a", "máy"), row("b"), row("c"), row("d", "máy"), row("e", "e", { isNew: true })];
  // "b" was taken out on this screen and must not come back.
  assert.deepEqual(mergeNewer(edited, loaded, server), [
    row("a", "sửa"), row("c"), row("d", "tự thêm"), row("e", "e", { isNew: true }),
  ]);
});

test("a table that the server would refuse is explained first", () => {
  assert.equal(tableProblem([row("a"), row("b")]), null);
  assert.equal(tableProblem([]), null);
  for (const [rows, word] of [
    [[row(" ", "x")], "tên gốc"],
    [[row("a", " ")], "tên dịch"],
    [[row("Li"), row("li ")], "hai dòng"],
    [[row("x".repeat(121))], "120"],
    [[row("a", "a", { address: "x".repeat(301) })], "300"],
    [Array.from({ length: 301 }, (_, i) => row(String(i))), "300 dòng"],
  ]) {
    assert.match(tableProblem(rows), new RegExp(word, "i"));
  }
});

test("a live update moves a video to its film and can take it out", () => {
  const batches = [{ id: "b", tasks: [{ id: "t", filmId: "old", status: "completed" }] }];
  const event = { type: "task_update", taskId: "t", batchId: "b", status: "completed", translateStatus: "waiting_names" };
  const film = (extra) => applyTransVoiceSseEvent(batches, { ...event, ...extra })[0].tasks[0];
  assert.equal(film({ filmId: "new" }).filmId, "new");
  assert.equal(film({ filmId: null }).filmId, null);
  assert.equal(film({}).filmId, "old");
  assert.equal(film({}).translateStatus, "waiting_names");
});
