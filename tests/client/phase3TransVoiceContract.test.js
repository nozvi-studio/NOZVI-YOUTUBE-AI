import test from "node:test";
import assert from "node:assert/strict";
import {
  BATCH_STATUS_LABELS,
  MAX_VIDEO_FILE_SIZE_BYTES,
  TASK_STATUS_LABELS,
  canRetryTask,
  deriveBatchStatus,
  formatFileSize,
  getBatchStatusLabel,
  getSourceTypeLabel,
  getTaskStatusLabel,
  isDriveFileSizeWithinLimit,
  isFileSizeWithinLimit,
  isTaskCancellable,
  isTaskRetryable,
} from "../../src/client/utils/transvoiceLabels.ts";
import { createFakeTransVoiceBoundary } from "./fakes/fakeTransVoiceApi.ts";

test("Task and batch Vietnamese status labels cover every contract state", () => {
  const expectedTaskStatuses = [
    "uploading",
    "queued",
    "downloading",
    "extracting",
    "transcribing",
    "uploading_output",
    "completed",
    "failed",
    "cancelled",
  ];
  assert.deepEqual(Object.keys(TASK_STATUS_LABELS), expectedTaskStatuses);
  assert.equal(getTaskStatusLabel("uploading"), "Đang tải lên");
  assert.equal(getTaskStatusLabel("queued"), "Đang chờ xử lý");
  assert.equal(getTaskStatusLabel("downloading"), "Đang tải từ Drive");
  assert.equal(getTaskStatusLabel("extracting"), "Đang tách âm thanh");
  assert.equal(getTaskStatusLabel("transcribing"), "Đang nhận diện giọng nói");
  assert.equal(
    getTaskStatusLabel("transcribing", "hardsub_ocr"),
    "Đang đọc chữ trên hình"
  );
  assert.equal(
    getTaskStatusLabel("transcribing", "hybrid_ocr"),
    "Đang đọc chữ & giọng nói"
  );
  assert.equal(getTaskStatusLabel("uploading_output"), "Đang lưu phụ đề SRT");
  assert.equal(getTaskStatusLabel("completed"), "Hoàn thành");
  assert.equal(getTaskStatusLabel("failed"), "Lỗi");
  assert.equal(getTaskStatusLabel("cancelled"), "Đã hủy");

  assert.equal(Object.keys(BATCH_STATUS_LABELS).length, 7);
  assert.equal(getBatchStatusLabel("partial_failed"), "Hoàn thành một phần");
  assert.equal(getSourceTypeLabel("gdrive"), "Google Drive");
  assert.equal(getSourceTypeLabel("upload"), "Tải từ máy");
});

test("File size formatting and 15 GB limit validation match contract", () => {
  assert.equal(formatFileSize(13.5 * 1024 * 1024 * 1024), "13.5 GB");
  assert.equal(formatFileSize(512 * 1024 * 1024), "512.0 MB");
  assert.equal(formatFileSize(0), "Chưa rõ dung lượng");
  assert.equal(isFileSizeWithinLimit(MAX_VIDEO_FILE_SIZE_BYTES), true);
  assert.equal(isFileSizeWithinLimit(MAX_VIDEO_FILE_SIZE_BYTES + 1), false);
  assert.equal(isFileSizeWithinLimit(0), false);
  assert.equal(isDriveFileSizeWithinLimit(0), true);
  assert.equal(isDriveFileSizeWithinLimit(MAX_VIDEO_FILE_SIZE_BYTES), true);
  assert.equal(isDriveFileSizeWithinLimit(MAX_VIDEO_FILE_SIZE_BYTES + 1), false);
});

test("Task action guards and batch status derivation behave consistently", () => {
  assert.equal(isTaskCancellable("queued"), true);
  assert.equal(isTaskCancellable("transcribing"), true);
  assert.equal(isTaskCancellable("completed"), false);
  assert.equal(isTaskRetryable("failed"), true);
  assert.equal(isTaskRetryable("cancelled"), true);
  assert.equal(isTaskRetryable("completed"), false);

  assert.equal(canRetryTask({ sourceType: "gdrive", status: "failed" }), true);
  assert.equal(canRetryTask({ sourceType: "gdrive", status: "cancelled" }), true);
  assert.equal(canRetryTask({ sourceType: "gdrive", status: "completed" }), false);
  assert.equal(canRetryTask({ sourceType: "upload", status: "failed" }), true);
  assert.equal(canRetryTask({ sourceType: "upload", status: "cancelled" }), true);
  assert.equal(canRetryTask({ sourceType: "upload", status: "queued" }), false);

  assert.equal(deriveBatchStatus(["completed", "failed"]), "partial_failed");
  assert.equal(deriveBatchStatus(["completed", "completed"]), "completed");
  assert.equal(deriveBatchStatus(["uploading", "queued"]), "uploading");
});

test("Fake TransVoice boundary supports Drive OAuth, batch_root and per_video submission, stacking, cancel, and retry", async () => {
  const { api, picker } = createFakeTransVoiceBoundary();

  const initialStatus = await api.getDriveStatus("token");
  assert.equal(initialStatus.connected, false);

  await api.startDriveOAuth("token");
  const connectedStatus = await api.getDriveStatus("token");
  assert.equal(connectedStatus.connected, true);
  assert.equal(connectedStatus.googleEmail, "editor@nozvi.studio");

  const pickerToken = await api.getDrivePickerToken("token");
  assert.ok(pickerToken.accessToken);
  const pickedVideos = await picker.pickVideos(pickerToken.accessToken);
  assert.equal(pickedVideos.length, 5);
  const rootFolder = await picker.pickOutputFolder(pickerToken.accessToken);
  assert.ok(rootFolder?.folderId);

  const batch1 = await api.createDriveBatch("token", {
    outputMode: "batch_root",
    defaultOutputFolderId: rootFolder.folderId,
    defaultOutputFolderName: rootFolder.folderName,
    defaultOutputFolderLink: rootFolder.folderLink,
    files: pickedVideos.map((v) => ({
      fileId: v.fileId,
      fileName: v.fileName,
      fileSize: v.fileSize,
    })),
  });
  assert.equal(batch1.totalFiles, 5);
  assert.equal(batch1.tasks.every((t) => t.createVideoSubfolder), true);

  const pickedBatch2 = await picker.pickVideos(pickerToken.accessToken);
  const perVideoFolder = await picker.pickOutputFolder(pickerToken.accessToken);
  const batch2 = await api.createDriveBatch("token", {
    outputMode: "per_video",
    defaultOutputFolderId: rootFolder.folderId,
    defaultOutputFolderName: rootFolder.folderName,
    defaultOutputFolderLink: rootFolder.folderLink,
    files: pickedBatch2.map((v, idx) => ({
      fileId: v.fileId,
      fileName: v.fileName,
      fileSize: v.fileSize,
      targetOutputFolderId:
        idx === 0 ? perVideoFolder?.folderId : rootFolder.folderId,
    })),
  });
  assert.equal(batch2.outputMode, "per_video");
  assert.equal(batch2.tasks.every((t) => t.createVideoSubfolder === false), true);

  const cancelled = await api.cancelTask("token", batch1.tasks[4].id);
  assert.equal(cancelled.status, "cancelled");

  const retried = await api.retryTask("token", cancelled.id);
  assert.equal(retried.status, "queued");
});
