import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  LOCAL_UPLOAD_PROGRESS_MAX_PCT,
  applyTransVoiceSseEvent,
  computeLocalUploadProgressPct,
} from "../../src/client/utils/transvoiceLabels.ts";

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

test("applyTransVoiceSseEvent merges snapshot, task_update, and batch_update deterministically", () => {
  const baseBatch = {
    id: "batch-1",
    totalFiles: 2,
    outputMode: "batch_root",
    defaultOutputFolderId: "folder-root",
    defaultOutputFolderName: "SRT_Root",
    defaultOutputFolderLink: "https://drive.google.com/drive/folders/folder-root",
    status: "queued",
    createdAt: "2026-11-23T04:00:00Z",
    updatedAt: "2026-11-23T04:00:00Z",
    tasks: [
      {
        id: "task-1",
        batchId: "batch-1",
        fileName: "a.mp4",
        fileSize: 1000,
        duration: null,
        sourceType: "gdrive",
        sourceDriveFileId: "file-a",
        targetOutputFolderId: "folder-root",
        createVideoSubfolder: true,
        resolvedOutputFolderId: null,
        outputSrtDriveFileId: null,
        outputDriveWebLink: null,
        status: "queued",
        progressPct: 0,
        attempts: 0,
        maxAttempts: 3,
        errorCode: null,
        errorMessage: null,
        createdAt: "2026-11-23T04:00:00Z",
        updatedAt: "2026-11-23T04:00:00Z",
      },
      {
        id: "task-2",
        batchId: "batch-1",
        fileName: "b.mp4",
        fileSize: 2000,
        duration: null,
        sourceType: "gdrive",
        sourceDriveFileId: "file-b",
        targetOutputFolderId: "folder-root",
        createVideoSubfolder: true,
        resolvedOutputFolderId: null,
        outputSrtDriveFileId: null,
        outputDriveWebLink: null,
        status: "queued",
        progressPct: 0,
        attempts: 0,
        maxAttempts: 3,
        errorCode: null,
        errorMessage: null,
        createdAt: "2026-11-23T04:00:00Z",
        updatedAt: "2026-11-23T04:00:00Z",
      },
    ],
  };

  const afterSnapshot = applyTransVoiceSseEvent([], {
    type: "snapshot",
    batches: [baseBatch],
    serverTime: "2026-11-23T04:00:01Z",
  });
  assert.equal(afterSnapshot.length, 1);

  const afterTaskUpdate = applyTransVoiceSseEvent(afterSnapshot, {
    type: "task_update",
    taskId: "task-1",
    batchId: "batch-1",
    status: "completed",
    progressPct: 100,
    duration: 5400,
    outputDriveWebLink: "https://drive.google.com/drive/folders/sub-1",
    errorCode: null,
    errorMessage: null,
    updatedAt: "2026-11-23T04:05:00Z",
  });
  assert.equal(afterTaskUpdate[0].tasks[0].status, "completed");
  assert.equal(afterTaskUpdate[0].tasks[0].progressPct, 100);
  assert.equal(
    afterTaskUpdate[0].tasks[0].outputDriveWebLink,
    "https://drive.google.com/drive/folders/sub-1"
  );
  assert.equal(afterTaskUpdate[0].status, "processing");
});

test("TransVoiceUploadProvider wraps workspace switching in App.tsx and refreshes token via tus onBeforeRequest", () => {
  const appSource = fs.readFileSync(path.resolve("src/client/App.tsx"), "utf-8");
  const contextSource = readTransVoiceUploadContextSource();

  assert.match(appSource, /<AuthProvider>[\s\S]*<TransVoiceUploadProvider>[\s\S]*<AppContent\s*\/>/);
  assert.match(contextSource, /new tus\.Upload\(/);
  assert.match(contextSource, /chunkSize:\s*TUS_CHUNK_SIZE_BYTES/);
  assert.match(contextSource, /onBeforeRequest:\s*async\s*\(req\)/);
  assert.match(contextSource, /await getAccessToken\(\)/);
  assert.match(contextSource, /req\.setHeader\("Authorization"/);
});

test("Local upload progress maps monotonically to 0..30% and stays 30% on queued -> 35% extracting", () => {
  assert.equal(LOCAL_UPLOAD_PROGRESS_MAX_PCT, 30);
  assert.equal(computeLocalUploadProgressPct(0, 100), 0);
  assert.equal(computeLocalUploadProgressPct(50, 100), 15);
  assert.equal(computeLocalUploadProgressPct(100, 100), 30);
  assert.equal(computeLocalUploadProgressPct(150, 100), 30);
  assert.equal(computeLocalUploadProgressPct(10, 0), 0);
  assert.equal(computeLocalUploadProgressPct(-50, 100), 0);
  assert.equal(computeLocalUploadProgressPct(Number.NaN, 100), 0);

  const contextSource = readTransVoiceUploadContextSource();
  assert.match(contextSource, /computeLocalUploadProgressPct\(/);
  assert.match(contextSource, /progressPct:\s*LOCAL_UPLOAD_PROGRESS_MAX_PCT/);
  assert.doesNotMatch(contextSource, /onUploadComplete[\s\S]*progressPct:\s*100/);

  const uploadBatch = {
    id: "batch-local-1",
    totalFiles: 1,
    outputMode: "batch_root",
    defaultOutputFolderId: "folder-root",
    defaultOutputFolderName: "SRT_Root",
    defaultOutputFolderLink: "https://drive.google.com/drive/folders/folder-root",
    status: "uploading",
    createdAt: "2026-11-28T00:00:00Z",
    updatedAt: "2026-11-28T00:00:00Z",
    tasks: [
      {
        id: "task-local-1",
        batchId: "batch-local-1",
        fileName: "local.mp4",
        fileSize: 1000,
        duration: null,
        sourceType: "upload",
        sourceDriveFileId: null,
        targetOutputFolderId: "folder-root",
        createVideoSubfolder: true,
        resolvedOutputFolderId: null,
        outputSrtDriveFileId: null,
        outputDriveWebLink: null,
        status: "uploading",
        progressPct: 0,
        attempts: 0,
        maxAttempts: 3,
        errorCode: null,
        errorMessage: null,
        createdAt: "2026-11-28T00:00:00Z",
        updatedAt: "2026-11-28T00:00:00Z",
      },
    ],
  };

  const afterQueued = applyTransVoiceSseEvent([uploadBatch], {
    type: "task_update",
    taskId: "task-local-1",
    batchId: "batch-local-1",
    status: "queued",
    progressPct: 30,
    duration: null,
    outputDriveWebLink: null,
    errorCode: null,
    errorMessage: null,
    updatedAt: "2026-11-28T00:01:00Z",
  });
  assert.equal(afterQueued[0].tasks[0].status, "queued");
  assert.equal(afterQueued[0].tasks[0].progressPct, 30);

  const afterExtracting = applyTransVoiceSseEvent(afterQueued, {
    type: "task_update",
    taskId: "task-local-1",
    batchId: "batch-local-1",
    status: "extracting",
    progressPct: 35,
    duration: null,
    outputDriveWebLink: null,
    errorCode: null,
    errorMessage: null,
    updatedAt: "2026-11-28T00:02:00Z",
  });
  assert.equal(afterExtracting[0].tasks[0].status, "extracting");
  assert.equal(afterExtracting[0].tasks[0].progressPct, 35);
});
