import type {
  CreateDriveBatchRequest,
  DriveConnectionStatus,
  DriveOAuthStartResponse,
  DrivePickerTokenResponse,
  DriveSelectedFolder,
  DriveSelectedVideo,
  DubBatch,
  DubTask,
  IGooglePickerClient,
  ITransVoiceApi,
  InitUploadBatchRequest,
  InitUploadBatchResponse,
  RetryFailedBatchResponse,
  TransVoiceSseEvent,
} from "../../../src/client/types/transvoice.ts";
import { deriveBatchStatus } from "../../../src/client/utils/transvoiceLabels.ts";

const GB = 1024 * 1024 * 1024;

const SAMPLE_DRIVE_BATCH_1: DriveSelectedVideo[] = [
  {
    fileId: "1DriveVideoBatchOne001",
    fileName: "Tap_01_Phong_Van_Chuyen_Sau.mp4",
    fileSize: Math.round(13.4 * GB),
    mimeType: "video/mp4",
  },
  {
    fileId: "1DriveVideoBatchOne002",
    fileName: "Tap_02_Phan_Tich_Kenh.mp4",
    fileSize: Math.round(14.2 * GB),
    mimeType: "video/mp4",
  },
  {
    fileId: "1DriveVideoBatchOne003",
    fileName: "Tap_03_Toa_Dam_San_Xuat.mp4",
    fileSize: Math.round(12.8 * GB),
    mimeType: "video/mp4",
  },
  {
    fileId: "1DriveVideoBatchOne004",
    fileName: "Tap_04_Hau_Truong_Studio.mp4",
    fileSize: Math.round(14.6 * GB),
    mimeType: "video/mp4",
  },
  {
    fileId: "1DriveVideoBatchOne005",
    fileName: "Tap_05_Tong_Hop_Du_Lieu.mp4",
    fileSize: Math.round(13.1 * GB),
    mimeType: "video/mp4",
  },
];

const SAMPLE_DRIVE_BATCH_2: DriveSelectedVideo[] = [
  {
    fileId: "1DriveVideoBatchTwo001",
    fileName: "Tap_06_Ky_Nang_Bien_Tap.mp4",
    fileSize: Math.round(12.5 * GB),
    mimeType: "video/mp4",
  },
  {
    fileId: "1DriveVideoBatchTwo002",
    fileName: "Tap_07_Chien_Luoc_Noi_Dung.mp4",
    fileSize: Math.round(14.1 * GB),
    mimeType: "video/mp4",
  },
];

const SAMPLE_OUTPUT_FOLDERS: DriveSelectedFolder[] = [
  {
    folderId: "1RootOutputFolderThang11",
    folderName: "SRT_Output_Thang_11",
    folderLink: "https://drive.google.com/drive/folders/1RootOutputFolderThang11",
  },
  {
    folderId: "1PerVideoOutputFolder01",
    folderName: "SRT_Tap_Rieng_01",
    folderLink: "https://drive.google.com/drive/folders/1PerVideoOutputFolder01",
  },
];

function makeUuidLike(prefix: string, seq: number): string {
  const padded = String(seq).padStart(12, "0");
  return `${prefix}-4000-8000-0000-${padded}`;
}

export class FakeTransVoiceBoundary
  implements ITransVoiceApi, IGooglePickerClient
{
  private driveStatus: DriveConnectionStatus = {
    connected: false,
    googleEmail: null,
    status: null,
    connectedAt: null,
  };

  private batches: DubBatch[] = [];
  private seq = 1;
  private videoPickCount = 0;
  private folderPickCount = 0;

  private findTask(taskId: string): { batch: DubBatch; task: DubTask } | null {
    for (const batch of this.batches) {
      const task = batch.tasks.find((item) => item.id === taskId);
      if (task) {
        return { batch, task };
      }
    }
    return null;
  }

  async getDriveStatus(_accessToken: string): Promise<DriveConnectionStatus> {
    return { ...this.driveStatus };
  }

  async startDriveOAuth(_accessToken: string): Promise<DriveOAuthStartResponse> {
    this.driveStatus = {
      connected: true,
      googleEmail: "editor@nozvi.studio",
      status: "active",
      connectedAt: new Date().toISOString(),
    };
    return { authUrl: "" };
  }

  async getDrivePickerToken(
    _accessToken: string
  ): Promise<DrivePickerTokenResponse> {
    if (!this.driveStatus.connected || !this.driveStatus.googleEmail) {
      throw new Error(
        "Bạn cần kết nối Google Drive trước khi chọn file hoặc folder đích."
      );
    }
    return {
      accessToken: "fake-short-lived-picker-token",
      expiresIn: 3600,
      googleEmail: this.driveStatus.googleEmail,
    };
  }

  async disconnectDrive(_accessToken: string): Promise<void> {
    this.driveStatus = {
      connected: false,
      googleEmail: null,
      status: null,
      connectedAt: null,
    };
  }

  async pickVideos(_pickerToken: string): Promise<DriveSelectedVideo[]> {
    this.videoPickCount += 1;
    const source =
      this.videoPickCount % 2 === 1
        ? SAMPLE_DRIVE_BATCH_1
        : SAMPLE_DRIVE_BATCH_2;
    return source.map((item) => ({ ...item }));
  }

  async pickOutputFolder(
    _pickerToken: string
  ): Promise<DriveSelectedFolder | null> {
    const folder =
      SAMPLE_OUTPUT_FOLDERS[this.folderPickCount % SAMPLE_OUTPUT_FOLDERS.length];
    this.folderPickCount += 1;
    return { ...folder };
  }

  async createDriveBatch(
    _accessToken: string,
    payload: CreateDriveBatchRequest
  ): Promise<DubBatch> {
    if (!this.driveStatus.connected) {
      throw new Error("Bạn cần kết nối Google Drive trước khi gửi lô xử lý.");
    }
    const now = new Date().toISOString();
    const batchId = makeUuidLike("b3000000", this.seq++);
    const createSubfolder = payload.outputMode === "batch_root";

    const tasks: DubTask[] = payload.files.map((item) => ({
      id: makeUuidLike("t3000000", this.seq++),
      batchId,
      fileName: item.fileName,
      fileSize: item.fileSize,
      duration: null,
      sourceType: "gdrive",
      sourceDriveFileId: item.fileId,
      targetOutputFolderId:
        item.targetOutputFolderId || payload.defaultOutputFolderId || "",
      createVideoSubfolder: createSubfolder,
      resolvedOutputFolderId: null,
      outputSrtDriveFileId: null,
      outputDriveWebLink: null,
      status: "queued",
      progressPct: 0,
      attempts: 0,
      maxAttempts: 3,
      errorCode: null,
      errorMessage: null,
      createdAt: now,
      updatedAt: now,
    }));

    const batch: DubBatch = {
      id: batchId,
      totalFiles: tasks.length,
      outputMode: payload.outputMode,
      defaultOutputFolderId: payload.defaultOutputFolderId,
      defaultOutputFolderName: payload.defaultOutputFolderName,
      defaultOutputFolderLink: payload.defaultOutputFolderLink,
      status: "queued",
      createdAt: now,
      updatedAt: now,
      tasks,
    };

    this.batches = [batch, ...this.batches];
    return { ...batch, tasks: batch.tasks.map((t) => ({ ...t })) };
  }

  async initLocalUploadBatch(
    _accessToken: string,
    payload: InitUploadBatchRequest
  ): Promise<InitUploadBatchResponse> {
    const now = new Date().toISOString();
    const batchId = makeUuidLike("b4000000", this.seq++);
    const createSubfolder = payload.outputMode === "batch_root";

    const tasks: DubTask[] = payload.files.map((item) => ({
      id: makeUuidLike("t4000000", this.seq++),
      batchId,
      fileName: item.fileName,
      fileSize: item.fileSize,
      duration: null,
      sourceType: "upload",
      sourceDriveFileId: null,
      targetOutputFolderId:
        item.targetOutputFolderId || payload.defaultOutputFolderId || "",
      createVideoSubfolder: createSubfolder,
      resolvedOutputFolderId: null,
      outputSrtDriveFileId: null,
      outputDriveWebLink: null,
      status: "uploading",
      progressPct: 0,
      attempts: 0,
      maxAttempts: 3,
      errorCode: null,
      errorMessage: null,
      createdAt: now,
      updatedAt: now,
    }));

    const batch: DubBatch = {
      id: batchId,
      totalFiles: tasks.length,
      outputMode: payload.outputMode,
      defaultOutputFolderId: payload.defaultOutputFolderId,
      defaultOutputFolderName: payload.defaultOutputFolderName,
      defaultOutputFolderLink: payload.defaultOutputFolderLink,
      status: "uploading",
      createdAt: now,
      updatedAt: now,
      tasks,
    };

    this.batches = [batch, ...this.batches];
    return {
      batch: { ...batch, tasks: batch.tasks.map((t) => ({ ...t })) },
      tusEndpoint: "/api/v1/transvoice/uploads",
    };
  }

  async listBatches(_accessToken: string): Promise<DubBatch[]> {
    return this.batches.map((b) => ({
      ...b,
      tasks: b.tasks.map((t) => ({ ...t })),
    }));
  }

  async getBatch(_accessToken: string, batchId: string): Promise<DubBatch> {
    const found = this.batches.find((b) => b.id === batchId);
    if (!found) {
      throw new Error("Không tìm thấy lô xử lý được yêu cầu.");
    }
    return { ...found, tasks: found.tasks.map((t) => ({ ...t })) };
  }

  async cancelTask(_accessToken: string, taskId: string): Promise<DubTask> {
    const found = this.findTask(taskId);
    if (!found) {
      throw new Error("Không tìm thấy tác vụ video.");
    }
    if (found.task.status === "completed") {
      throw new Error("Không thể hủy video đã hoàn thành.");
    }
    found.task.status = "cancelled";
    found.batch.status = deriveBatchStatus(found.batch.tasks.map((t) => t.status));
    return { ...found.task };
  }

  async retryTask(_accessToken: string, taskId: string): Promise<DubTask> {
    const found = this.findTask(taskId);
    if (!found) {
      throw new Error("Không tìm thấy tác vụ video.");
    }
    found.task.status = "queued";
    found.task.progressPct = 0;
    found.task.attempts = 0;
    found.task.errorCode = null;
    found.task.errorMessage = null;
    found.batch.status = deriveBatchStatus(found.batch.tasks.map((t) => t.status));
    return { ...found.task };
  }

  async updateTask(
    _accessToken: string,
    taskId: string,
    fileName: string
  ): Promise<DubTask> {
    const found = this.findTask(taskId);
    if (!found) {
      throw new Error("Không tìm thấy tác vụ video.");
    }
    found.task.fileName = fileName;
    found.task.updatedAt = new Date().toISOString();
    return { ...found.task };
  }

  async deleteTask(
    _accessToken: string,
    taskId: string
  ): Promise<{ deleted: boolean; taskId: string; batchId: string; batchDeleted: boolean }> {
    for (let i = 0; i < this.batches.length; i += 1) {
      const batch = this.batches[i];
      const idx = batch.tasks.findIndex((t) => t.id === taskId);
      if (idx >= 0) {
        batch.tasks.splice(idx, 1);
        const batchDeleted = batch.tasks.length === 0;
        if (batchDeleted) {
          this.batches.splice(i, 1);
        } else {
          batch.totalFiles = batch.tasks.length;
        }
        return { deleted: true, taskId, batchId: batch.id, batchDeleted };
      }
    }
    throw new Error("Không tìm thấy tác vụ video.");
  }

  async retryFailedBatch(
    accessToken: string,
    batchId: string
  ): Promise<RetryFailedBatchResponse> {
    const found = this.batches.find((b) => b.id === batchId);
    if (!found) {
      throw new Error("Không tìm thấy lô xử lý.");
    }
    const retried: DubTask[] = [];
    for (const task of found.tasks.filter((t) => t.status === "failed")) {
      retried.push(await this.retryTask(accessToken, task.id));
    }
    return {
      batchId,
      retriedCount: retried.length,
      tasks: retried,
    };
  }

  async subscribeEvents(
    _getAccessToken: () => Promise<string | null>,
    onEvent: (event: TransVoiceSseEvent) => void,
    _onError: (error: Error) => void,
    signal: AbortSignal
  ): Promise<void> {
    onEvent({
      type: "snapshot",
      batches: await this.listBatches(""),
      serverTime: new Date().toISOString(),
    });
    if (signal.aborted) return;
    await new Promise<void>((resolve) => {
      signal.addEventListener("abort", () => resolve(), { once: true });
    });
  }
}

export function createFakeTransVoiceBoundary(): {
  api: ITransVoiceApi;
  picker: IGooglePickerClient;
} {
  const boundary = new FakeTransVoiceBoundary();
  return {
    api: boundary,
    picker: boundary,
  };
}
