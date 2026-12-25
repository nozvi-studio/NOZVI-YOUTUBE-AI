import assert from "node:assert/strict";
import test from "node:test";
import {
  describeDeleteAction,
  fileKindLabel,
  formatFileSize,
} from "../../src/client/features/transvoice/deleteVideoFiles.ts";

const MB = 1024 * 1024;
const files = [
  { name: "a.mp4", kind: "source", marketCode: null, sizeBytes: 100 * MB },
  { name: "a.KR.mp3", kind: "narration", marketCode: "KR", sizeBytes: 8 * MB },
  { name: "a.KR.mp4", kind: "render", marketCode: "KR", sizeBytes: 200 * MB },
];

test("nothing ticked deletes the whole video, as the button says", () => {
  assert.deepEqual(describeDeleteAction(files, new Set()), {
    mode: "all",
    label: "Xóa toàn bộ video (308 MB)",
  });
});

test("everything ticked is the same as deleting the whole video", () => {
  const all = new Set(files.map((f) => f.name));
  assert.equal(describeDeleteAction(files, all).mode, "all");
});

test("some files ticked deletes only those", () => {
  assert.deepEqual(describeDeleteAction(files, new Set(["a.KR.mp3", "a.KR.mp4"])), {
    mode: "some",
    label: "Xóa 2 file đã chọn (208 MB)",
  });
});

test("a ticked file that is gone from the list is not counted", () => {
  assert.equal(
    describeDeleteAction(files, new Set(["a.KR.mp3", "gone.srt"])).label,
    "Xóa 1 file đã chọn (8,0 MB)"
  );
});

test("a video without files can still be removed from the list", () => {
  assert.deepEqual(describeDeleteAction([], new Set()), {
    mode: "all",
    label: "Xóa video",
  });
});

test("after a failed attempt the button never turns into deleting the whole video", () => {
  const only = { onlySelected: true };
  assert.deepEqual(describeDeleteAction(files, new Set(), only), {
    mode: "none",
    label: "Chọn file cần xóa",
  });
  const lastFile = [files[2]];
  assert.equal(describeDeleteAction(lastFile, new Set(["a.KR.mp4"]), only).mode, "some");
});

test("file labels name the step and the market", () => {
  assert.equal(fileKindLabel(files[0]), "Video gốc");
  assert.equal(fileKindLabel(files[1]), "Giọng đọc KR");
  assert.equal(fileKindLabel({ kind: "stem", marketCode: null }), "Nhạc đã tách");
});

test("sizes read the Vietnamese way", () => {
  assert.equal(formatFileSize(512), "512 B");
  assert.equal(formatFileSize(8.1 * 1024 * MB), "8,1 GB");
});
