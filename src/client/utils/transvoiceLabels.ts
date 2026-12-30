import type {
  DubBatch,
  DubBatchStatus,
  DubTask,
  DubTaskStatus,
  TransVoiceSseEvent,
  VideoSourceType,
} from "../types/transvoice.ts";

export const MAX_VIDEO_FILE_SIZE_BYTES = 15 * 1024 * 1024 * 1024;
export const TUS_CHUNK_SIZE_BYTES = 32 * 1024 * 1024;
export const LOCAL_UPLOAD_PROGRESS_MAX_PCT = 30;

export function computeLocalUploadProgressPct(
  bytesUploaded: number,
  bytesTotal: number
): number {
  if (
    !Number.isFinite(bytesUploaded) ||
    !Number.isFinite(bytesTotal) ||
    bytesTotal <= 0
  ) {
    return 0;
  }
  const clampedUploaded = Math.max(0, bytesUploaded);
  return Math.min(
    LOCAL_UPLOAD_PROGRESS_MAX_PCT,
    Math.round((clampedUploaded / bytesTotal) * LOCAL_UPLOAD_PROGRESS_MAX_PCT)
  );
}

export function buildTusUploadFingerprint(
  taskId: string,
  file: { name: string; size: number; lastModified?: number },
  endpoint = ""
): string {
  return [
    "nozvi-tus-v1",
    taskId,
    file.name,
    file.size,
    file.lastModified ?? 0,
    endpoint,
  ].join("::");
}

export const TASK_STATUS_LABELS: Record<DubTaskStatus, string> = {
  uploading: "Đang tải lên",
  queued: "Đang chờ xử lý",
  downloading: "Đang tải từ Drive",
  extracting: "Đang tách âm thanh",
  transcribing: "Đang nhận diện giọng nói",
  uploading_output: "Đang lưu phụ đề SRT",
  completed: "Hoàn thành",
  failed: "Lỗi",
  cancelled: "Đã hủy",
};

export const BATCH_STATUS_LABELS: Record<DubBatchStatus, string> = {
  uploading: "Đang tải lên",
  queued: "Đang chờ xử lý",
  processing: "Đang xử lý",
  completed: "Hoàn thành",
  partial_failed: "Hoàn thành một phần",
  failed: "Lỗi",
  cancelled: "Đã hủy",
};

export const SOURCE_TYPE_LABELS: Record<VideoSourceType, string> = {
  gdrive: "Google Drive",
  upload: "Tải từ máy",
};

export function getTaskStatusLabel(
  status: DubTaskStatus,
  engine?: string | null
): string {
  if (status === "transcribing") {
    if (engine === "hardsub_ocr") {
      return "Đang đọc chữ trên hình";
    }
    if (engine === "hybrid_ocr") {
      return "Đang đọc chữ & giọng nói";
    }
  }
  return TASK_STATUS_LABELS[status];
}

export function getBatchStatusLabel(status: DubBatchStatus): string {
  return BATCH_STATUS_LABELS[status];
}

export function getSourceTypeLabel(source: VideoSourceType): string {
  return SOURCE_TYPE_LABELS[source];
}

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "Chưa rõ dung lượng";
  }
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) {
    return `${gb.toFixed(1)} GB`;
  }
  const mb = bytes / (1024 * 1024);
  if (mb >= 1) {
    return `${mb.toFixed(1)} MB`;
  }
  const kb = bytes / 1024;
  return `${Math.max(1, Math.round(kb))} KB`;
}

export function isFileSizeWithinLimit(bytes: number): boolean {
  return Number.isFinite(bytes) && bytes > 0 && bytes <= MAX_VIDEO_FILE_SIZE_BYTES;
}

export function isDriveFileSizeWithinLimit(bytes: number): boolean {
  return Number.isFinite(bytes) && bytes >= 0 && bytes <= MAX_VIDEO_FILE_SIZE_BYTES;
}

export function isTaskCancellable(status: DubTaskStatus): boolean {
  return (
    status === "uploading" ||
    status === "queued" ||
    status === "downloading" ||
    status === "extracting" ||
    status === "transcribing" ||
    status === "uploading_output"
  );
}

export function isTaskRetryable(status: DubTaskStatus): boolean {
  return status === "failed" || status === "cancelled";
}

export function sanitizeLocalFolderName(fileName: string): string {
  const leaf = (fileName || "").split(/[\\/]/).pop() || "";
  const stem = leaf.replace(/\.[^/.]+$/, "");
  const cleaned = stem
    .replace(/[\x00-\x1f<>:"/\\|?*]+/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^[ ._-]+|[ ._-]+$/g, "");
  return cleaned.slice(0, 120).replace(/[ ._-]+$/, "") || "video_output";
}

export function canRetryTask(
  task: Pick<DubTask, "sourceType" | "status">
): boolean {
  return isTaskRetryable(task.status);
}

export function deriveBatchStatus(statuses: DubTaskStatus[]): DubBatchStatus {
  if (statuses.length === 0) {
    return "queued";
  }
  if (statuses.every((s) => s === "completed")) {
    return "completed";
  }
  if (statuses.every((s) => s === "cancelled")) {
    return "cancelled";
  }
  if (statuses.every((s) => s === "failed")) {
    return "failed";
  }
  if (
    statuses.some(
      (s) =>
        s === "downloading" ||
        s === "extracting" ||
        s === "transcribing" ||
        s === "uploading_output"
    )
  ) {
    return "processing";
  }
  if (statuses.some((s) => s === "uploading")) {
    return "uploading";
  }
  if (statuses.some((s) => s === "queued")) {
    return statuses.some((s) => s === "completed" || s === "failed")
      ? "processing"
      : "queued";
  }
  if (statuses.some((s) => s === "failed") && statuses.some((s) => s === "completed")) {
    return "partial_failed";
  }
  if (statuses.some((s) => s === "failed")) {
    return "failed";
  }
  return "completed";
}

export function getTaskMarketIds(task: {
  targetMarketIds?: string[];
  targetMarketId?: string | null;
}): string[] {
  if (Array.isArray(task.targetMarketIds) && task.targetMarketIds.length > 0) {
    return task.targetMarketIds.filter(Boolean);
  }
  return task.targetMarketId ? [task.targetMarketId] : [];
}

export function applyTransVoiceSseEvent(
  prevBatches: DubBatch[],
  event: TransVoiceSseEvent
): DubBatch[] {
  if (event.type === "snapshot") {
    return event.batches;
  }
  if (event.type === "task_update") {
    return prevBatches.map((batch) => {
      if (batch.id !== event.batchId) {
        return batch;
      }
      const nextTasks = batch.tasks.map((task) =>
        task.id === event.taskId
          ? {
              ...task,
              status: event.status,
              progressPct: event.progressPct,
              duration: event.duration,
              outputDriveWebLink:
                event.outputDriveWebLink ?? task.outputDriveWebLink,
              targetMarketId:
                event.targetMarketId !== undefined
                  ? event.targetMarketId
                  : task.targetMarketId,
              targetMarketIds:
                event.targetMarketIds !== undefined
                  ? event.targetMarketIds
                  : task.targetMarketIds,
              filmId: event.filmId !== undefined ? event.filmId : task.filmId,
              marketTranslations:
                event.marketTranslations !== undefined
                  ? event.marketTranslations
                  : task.marketTranslations,
              translateStatus:
                event.translateStatus ?? task.translateStatus ?? "idle",
              translateProgressPct:
                event.translateProgressPct !== undefined
                  ? event.translateProgressPct
                  : (task.translateProgressPct ?? 0),
              translatedSrtPath:
                event.translatedSrtPath !== undefined
                  ? event.translatedSrtPath
                  : task.translatedSrtPath,
              translateErrorMessage:
                event.translateErrorMessage !== undefined
                  ? event.translateErrorMessage
                  : task.translateErrorMessage,
              srtSourceEngine:
                event.srtSourceEngine !== undefined
                  ? event.srtSourceEngine
                  : task.srtSourceEngine,
              errorCode: event.errorCode,
              errorMessage: event.errorMessage,
              updatedAt: event.updatedAt,
            }
          : task
      );
      return {
        ...batch,
        status: deriveBatchStatus(nextTasks.map((t) => t.status)),
        updatedAt: event.updatedAt,
        tasks: nextTasks,
      };
    });
  }
  if (event.type === "batch_update") {
    return prevBatches.map((batch) =>
      batch.id === event.batchId
        ? { ...batch, status: event.status, updatedAt: event.updatedAt }
        : batch
    );
  }
  return prevBatches;
}
