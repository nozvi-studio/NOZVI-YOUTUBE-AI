import assert from "node:assert/strict";
import test from "node:test";
import {
  applySrtJobEvent,
  applySrtJobEventToCompare,
  deriveJobStatus,
  filterJobs,
  marketsToTranslate,
  selectSrtFiles,
} from "../../src/client/features/srtTranslate/srtJobs.ts";

const market = (marketId, status, progressPct = 0) => ({
  marketId,
  marketCode: marketId.toUpperCase(),
  status,
  progressPct,
  errorMessage: null,
});
const job = (id, fileName, ...markets) => ({ id, fileName, cueCount: 3, createdAt: "2026-12-28T00:00:00Z", markets });
const file = (name, size = 10) => ({ name, size });

test("a live update changes only the market of the job it names", () => {
  const jobs = [job("1", "a.srt", market("kr", "queued"), market("vn", "queued")), job("2", "b.srt", market("kr", "queued"))];
  const event = {
    type: "srt_job_update", jobId: "1", marketId: "vn", marketCode: "VN",
    status: "translating", progressPct: 40, errorMessage: null,
  };
  const next = applySrtJobEvent(jobs, event);
  assert.deepEqual(next[0].markets.map((m) => [m.status, m.progressPct]), [["queued", 0], ["translating", 40]]);
  assert.equal(next[1], jobs[1]);
  assert.equal(applySrtJobEvent(jobs, { ...event, jobId: "other" }), jobs);
  // A market added by "translate again" on another tab.
  const added = applySrtJobEvent(jobs, { ...event, marketId: "ph", marketCode: "PH" });
  assert.deepEqual(added[0].markets.map((m) => m.marketCode), ["KR", "PH", "VN"]);
});

test("the open detail window follows live status without reloading its lines", () => {
  const item = (marketId) => ({ marketId, marketCode: marketId.toUpperCase(), translateStatus: "queued", translateProgressPct: 0 });
  const cues = [{ index: 1 }];
  const compare = {
    taskId: "1", marketId: "kr", translateStatus: "queued", translateProgressPct: 0,
    availableTranslations: [item("kr"), item("vn")], cues,
  };
  const event = { type: "srt_job_update", jobId: "1", marketId: "kr", status: "stopping", progressPct: 40, errorMessage: null };
  const next = applySrtJobEventToCompare(compare, event);
  assert.deepEqual([next.translateStatus, next.translateProgressPct], ["translating", 40]);
  assert.deepEqual(next.availableTranslations.map((t) => t.translateProgressPct), [40, 0]);
  assert.equal(next.cues, cues);
  const other = applySrtJobEventToCompare(compare, { ...event, marketId: "vn" });
  assert.deepEqual([other.translateStatus, other.availableTranslations[1].translateProgressPct], ["queued", 40]);
  assert.equal(applySrtJobEventToCompare(compare, { ...event, jobId: "2" }), compare);
});

test("job status comes from all of its markets", () => {
  const status = (...states) => deriveJobStatus(job("1", "a.srt", ...states.map((s, i) => market(`m${i}`, s))));
  assert.equal(status(), "new");
  assert.equal(status("failed", "translating"), "running");
  assert.equal(status("completed", "stopping"), "running");
  assert.equal(status("completed", "failed", "idle"), "failed");
  assert.equal(status("completed", "idle"), "stopped");
  assert.equal(status("completed", "completed"), "completed");
});

test("the list filters by name and status", () => {
  const jobs = [job("1", "Phim A.srt", market("kr", "completed")), job("2", "phim b.srt", market("kr", "failed"))];
  assert.deepEqual(filterJobs(jobs, "PHIM", "all").map((j) => j.id), ["1", "2"]);
  assert.deepEqual(filterJobs(jobs, " b ", "all").map((j) => j.id), ["2"]);
  assert.deepEqual(filterJobs(jobs, "", "completed").map((j) => j.id), ["1"]);
});

test("a row translates what is left, or everything ticked again when nothing is", () => {
  const row = job("1", "a.srt", market("kr", "completed"), market("vn", "failed"), market("ph", "idle"));
  assert.deepEqual(marketsToTranslate(row, ["kr", "vn", "ph"]), ["vn", "ph"]);
  assert.deepEqual(marketsToTranslate(row, ["kr", "vn", "th"]), ["vn", "th"]);
  assert.deepEqual(marketsToTranslate(row, ["kr"]), ["kr"]);
  assert.deepEqual(marketsToTranslate(row, []), []);
});

test("choosing files keeps valid ones and explains the rest", () => {
  const { accepted, rejected } = selectSrtFiles([
    file("a.srt"),
    file("B.SRT"),
    file("c.txt"),
    file("big.srt", 6 * 1024 * 1024),
  ]);
  assert.deepEqual(accepted.map((f) => f.name), ["a.srt", "B.SRT"]);
  assert.deepEqual(rejected.map((r) => r.fileName), ["c.txt", "big.srt"]);

  const many = Array.from({ length: 21 }, (_, i) => file(`${i}.srt`));
  const full = selectSrtFiles(many);
  assert.equal(full.accepted.length, 20);
  assert.deepEqual(full.rejected.map((r) => r.fileName), ["20.srt"]);
});
