import type { DubBatch, DubTask } from "../types/transvoice.ts";
import { TransVoiceHttpError } from "../services/transVoiceApi.ts";
import { deriveBatchStatus } from "./transvoiceLabels.ts";

let localStagedCounter = 0;

export function generateLocalStagedKey(
  file: Pick<File, "name" | "size">
): string {
  const randomUuid =
    typeof globalThis !== "undefined" &&
    typeof globalThis.crypto?.randomUUID === "function"
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${++localStagedCounter}`;
  return `upload-${file.name}-${file.size}-${randomUuid}`;
}

export function formatTusUploadError(err: unknown): string {
  if (err && typeof err === "object") {
    const maybeResp = (err as {
      originalResponse?: { getBody?: () => string; getStatus?: () => number };
    }).originalResponse;
    const status =
      typeof maybeResp?.getStatus === "function" ? maybeResp.getStatus() : undefined;
    const bodyText =
      typeof maybeResp?.getBody === "function" ? maybeResp.getBody() : "";
    if (bodyText) {
      try {
        const parsed = JSON.parse(bodyText) as { detail?: unknown };
        if (typeof parsed.detail === "string" && parsed.detail.trim()) {
          return parsed.detail.trim();
        }
      } catch {
        // Ignore non-JSON error payloads
      }
    }
    if (status === 413) {
      return "Dung lượng file vượt quá giới hạn cho phép.";
    }
    if (status === 507) {
      return "Máy chủ hiện không đủ dung lượng đĩa dự phòng để nhận file tải lên. Vui lòng thử lại sau.";
    }
    if (status === 401 || status === 403) {
      return "Phiên làm việc đã hết hạn hoặc bạn không có quyền tải file lên.";
    }
  }
  return "Quá trình tải file lên bị gián đoạn. Vui lòng kiểm tra kết nối mạng và thử lại.";
}

export function mapDriveCallbackError(code: string): string {
  switch (code) {
    case "access_denied":
      return "Bạn đã hủy cấp quyền kết nối Google Drive.";
    case "missing_refresh_token":
      return "Google chưa cấp lại mã kết nối dài hạn. Vui lòng thử kết nối lại Google Drive.";
    case "exchange_failed":
      return "Không thể hoàn tất xác thực với Google Drive. Vui lòng thử lại.";
    default:
      return "Kết nối Google Drive không thành công. Vui lòng thử lại.";
  }
}

export function isDriveRevokedConflict(err: TransVoiceHttpError): boolean {
  if (err.status !== 409) {
    return false;
  }
  const detail = err.detail || "";
  return (
    /google drive/i.test(detail) &&
    /(thu hồi|hết hạn|kết nối lại)/i.test(detail)
  );
}

export function patchBatchTask(
  batches: DubBatch[],
  batchId: string,
  taskUpdater: (task: DubTask) => DubTask
): DubBatch[] {
  return batches.map((batch) => {
    if (batch.id !== batchId) {
      return batch;
    }
    const nextTasks = batch.tasks.map(taskUpdater);
    return {
      ...batch,
      status: deriveBatchStatus(nextTasks.map((t) => t.status)),
      tasks: nextTasks,
    };
  });
}
