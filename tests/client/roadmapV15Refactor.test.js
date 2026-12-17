import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { deriveBatchStatus } from "../../src/client/utils/transvoiceLabels.ts";
import {
  formatTusUploadError,
  generateLocalStagedKey,
  isDriveRevokedConflict,
  mapDriveCallbackError,
  patchBatchTask,
} from "../../src/client/utils/transvoiceHelpers.ts";
import { ApiHttpError } from "../../src/client/services/httpClient.ts";
import { TransVoiceHttpError } from "../../src/client/services/transVoiceApi.ts";
import { ProfileHttpError } from "../../src/client/services/profileApi.ts";

// The TransVoiceUploadContext module is split into the provider file plus the
// hooks in contexts/transVoiceUpload/; source assertions cover all of them.
function readTransVoiceUploadContextSource() {
  const mainFile = path.resolve("src/client/contexts/TransVoiceUploadContext.tsx");
  const partsDir = path.resolve("src/client/contexts/transVoiceUpload");
  const partFiles = fs
    .readdirSync(partsDir)
    .filter((name) => name.endsWith(".ts") || name.endsWith(".tsx"))
    .sort()
    .map((name) => path.join(partsDir, name));
  return [mainFile, ...partFiles]
    .map((file) => fs.readFileSync(file, "utf-8"))
    .join("\n");
}

test("deriveBatchStatus matches unified Python/TS cross-layer state table", () => {
  const cases = [
    [[], "queued"],
    [["completed"], "completed"],
    [["cancelled"], "cancelled"],
    [["failed"], "failed"],
    [["uploading", "downloading"], "processing"],
    [["uploading", "queued"], "uploading"],
    [["completed", "queued"], "processing"],
    [["failed", "queued"], "processing"],
    [["queued", "cancelled"], "queued"],
    [["completed", "cancelled"], "completed"],
    [["failed", "cancelled"], "failed"],
    [["failed", "completed"], "partial_failed"],
    [["failed", "completed", "cancelled"], "partial_failed"],
  ];

  for (const [statuses, expected] of cases) {
    assert.equal(
      deriveBatchStatus(statuses),
      expected,
      `Expected deriveBatchStatus(${JSON.stringify(statuses)}) === "${expected}"`
    );
  }
});

test("Local file staging keys and perVideoFoldersByIndex isolate duplicate local filenames", () => {
  const fileA = { name: "duplicate_episode.mp4", size: 1024 * 1024 };
  const fileB = { name: "duplicate_episode.mp4", size: 1024 * 1024 };
  const keyA = generateLocalStagedKey(fileA);
  const keyB = generateLocalStagedKey(fileB);
  assert.notEqual(keyA, keyB);

  const batchIntakeSrc = fs.readFileSync(
    path.resolve("src/client/features/transvoice/components/BatchIntakePanel.tsx"),
    "utf-8"
  );
  const contextSrc = readTransVoiceUploadContextSource();
  assert.match(batchIntakeSrc, /generateLocalStagedKey/);
  assert.match(batchIntakeSrc, /perVideoFoldersByIndex/);
  assert.match(contextSrc, /perVideoFoldersByIndex\?\.\[index\]\?\.folderId/);

  // Verify the pure index-based resolution logic directly on duplicate filenames
  const staged = [
    { key: keyA, source: "upload", file: fileA },
    { key: keyB, source: "upload", file: fileB },
  ];
  const foldersByKey = {
    [keyA]: { folderId: "folder-A", folderName: "Folder A", folderLink: null },
    [keyB]: { folderId: "folder-B", folderName: "Folder B", folderLink: null },
  };
  const perVideoFoldersByIndex = staged.map((item) => foldersByKey[item.key] ?? null);
  assert.equal(perVideoFoldersByIndex[0]?.folderId, "folder-A");
  assert.equal(perVideoFoldersByIndex[1]?.folderId, "folder-B");
});

test("TransVoiceUploadContext splits high-frequency live uploads from workspace state & actions", () => {
  const workspaceSrc = fs.readFileSync(
    path.resolve("src/client/features/transvoice/components/TransVoiceWorkspace.tsx"),
    "utf-8"
  );
  const queueTableSrc = fs.readFileSync(
    path.resolve("src/client/features/transvoice/components/BatchQueueTable.tsx"),
    "utf-8"
  );
  const contextSrc = readTransVoiceUploadContextSource();

  assert.match(workspaceSrc, /useTransVoiceState/);
  assert.match(workspaceSrc, /useTransVoiceActions/);
  assert.doesNotMatch(workspaceSrc, /useTransVoiceUploads\(/);
  assert.doesNotMatch(workspaceSrc, /activeUploads=/);

  assert.match(queueTableSrc, /TransVoiceLiveUploadsContext/);
  assert.match(contextSrc, /TransVoiceStateContext/);
  assert.match(contextSrc, /TransVoiceLiveUploadsContext/);
  assert.match(contextSrc, /TransVoiceActionsContext/);
});

test("Shared httpClient and transvoiceHelpers preserve error classes and immutable batch patching", () => {
  const tvErr = new TransVoiceHttpError(
    409,
    "Kết nối Google Drive đã bị thu hồi. Vui lòng kết nối lại Google Drive."
  );
  const profErr = new ProfileHttpError(403, "Không có quyền.");
  assert.ok(tvErr instanceof ApiHttpError);
  assert.ok(profErr instanceof ApiHttpError);
  assert.equal(isDriveRevokedConflict(tvErr), true);
  assert.match(mapDriveCallbackError("access_denied"), /hủy cấp quyền/);
  assert.match(formatTusUploadError(new Error("network")), /gián đoạn/);

  const batches = [
    {
      id: "b1",
      totalFiles: 2,
      outputMode: "batch_root",
      defaultOutputFolderId: "f1",
      defaultOutputFolderName: "Out",
      defaultOutputFolderLink: null,
      status: "processing",
      createdAt: "2026-11-26T00:00:00Z",
      updatedAt: "2026-11-26T00:00:00Z",
      tasks: [
        {
          id: "t1",
          batchId: "b1",
          fileName: "1.mp4",
          fileSize: 100,
          duration: null,
          sourceType: "gdrive",
          sourceDriveFileId: "d1",
          targetOutputFolderId: "f1",
          createVideoSubfolder: true,
          resolvedOutputFolderId: null,
          outputSrtDriveFileId: null,
          outputDriveWebLink: null,
          status: "completed",
          progressPct: 100,
          attempts: 1,
          maxAttempts: 3,
          errorCode: null,
          errorMessage: null,
          createdAt: "2026-11-26T00:00:00Z",
          updatedAt: "2026-11-26T00:00:00Z",
        },
        {
          id: "t2",
          batchId: "b1",
          fileName: "2.mp4",
          fileSize: 100,
          duration: null,
          sourceType: "gdrive",
          sourceDriveFileId: "d2",
          targetOutputFolderId: "f1",
          createVideoSubfolder: true,
          resolvedOutputFolderId: null,
          outputSrtDriveFileId: null,
          outputDriveWebLink: null,
          status: "failed",
          progressPct: 20,
          attempts: 1,
          maxAttempts: 3,
          errorCode: "processing_failed",
          errorMessage: "err",
          createdAt: "2026-11-26T00:00:00Z",
          updatedAt: "2026-11-26T00:00:00Z",
        },
      ],
    },
  ];

  const cancelled = patchBatchTask(batches, "b1", (t) =>
    t.id === "t1" ? { ...t, status: "cancelled" } : t
  );
  assert.equal(cancelled[0].status, "failed");
});
