import type {
  StorageCleanupRequest,
  StorageCleanupResult,
  StorageDiskPolicy,
  StorageReportResponse,
  StorageRuntimeStatusResponse,
  StorageTrashEntry,
  StorageTrashPurgeResult,
} from "../types.ts";
import { ApiHttpError, requestAuthorizedJson } from "../../../services/httpClient.ts";

export class StorageHttpError extends ApiHttpError {
  constructor(status: number, detail: string) {
    super(status, detail, "StorageHttpError");
  }
}

async function requestStorageJson<T>(
  path: string,
  accessToken: string,
  init: RequestInit,
  fallbackError: string
): Promise<T> {
  try {
    return await requestAuthorizedJson<T>(
      path,
      accessToken,
      { credentials: "include", ...init },
      fallbackError
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new StorageHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function fetchStorageReport(
  accessToken: string
): Promise<StorageReportResponse> {
  return requestStorageJson<StorageReportResponse>(
    "/api/v1/storage/report",
    accessToken,
    { method: "GET" },
    "Không thể tải báo cáo dung lượng lưu trữ."
  );
}

export async function fetchStorageRuntime(
  accessToken: string,
  refresh = false
): Promise<StorageRuntimeStatusResponse> {
  const qs = refresh ? "?refresh=true" : "";
  return requestStorageJson<StorageRuntimeStatusResponse>(
    `/api/v1/storage/runtime${qs}`,
    accessToken,
    { method: "GET" },
    "Không thể kiểm tra tình trạng môi trường chạy."
  );
}

export async function updateStoragePolicy(
  accessToken: string,
  patch: Partial<StorageDiskPolicy>
): Promise<StorageDiskPolicy> {
  return requestStorageJson<StorageDiskPolicy>(
    "/api/v1/storage/policy",
    accessToken,
    { method: "PUT", body: JSON.stringify(patch) },
    "Không thể cập nhật chính sách dọn dẹp tự động."
  );
}

export async function runStorageCleanup(
  accessToken: string,
  payload: StorageCleanupRequest
): Promise<StorageCleanupResult> {
  return requestStorageJson<StorageCleanupResult>(
    "/api/v1/storage/cleanup",
    accessToken,
    { method: "POST", body: JSON.stringify(payload) },
    "Không thể thực hiện dọn dẹp dữ liệu trung gian."
  );
}

export async function clearStorageCache(
  accessToken: string
): Promise<StorageCleanupResult> {
  return requestStorageJson<StorageCleanupResult>(
    "/api/v1/storage/cache/clear",
    accessToken,
    { method: "POST" },
    "Không thể dọn cache."
  );
}

export async function fetchStorageTrash(
  accessToken: string
): Promise<StorageTrashEntry[]> {
  return requestStorageJson<StorageTrashEntry[]>(
    "/api/v1/storage/trash",
    accessToken,
    { method: "GET" },
    "Không thể tải danh sách thùng rác."
  );
}

export async function restoreStorageTrashEntry(
  accessToken: string,
  entryId: string
): Promise<Record<string, unknown>> {
  return requestStorageJson<Record<string, unknown>>(
    `/api/v1/storage/trash/${encodeURIComponent(entryId)}/restore`,
    accessToken,
    { method: "POST" },
    "Không thể khôi phục mục từ thùng rác."
  );
}

export async function deleteStorageTrashEntry(
  accessToken: string,
  entryId: string
): Promise<Record<string, unknown>> {
  return requestStorageJson<Record<string, unknown>>(
    `/api/v1/storage/trash/${encodeURIComponent(entryId)}`,
    accessToken,
    { method: "DELETE" },
    "Không thể xóa vĩnh viễn mục trong thùng rác."
  );
}

export async function purgeStorageTrash(
  accessToken: string,
  olderThanHours?: number
): Promise<StorageTrashPurgeResult> {
  return requestStorageJson<StorageTrashPurgeResult>(
    "/api/v1/storage/trash/purge",
    accessToken,
    {
      method: "POST",
      body: JSON.stringify(
        olderThanHours !== undefined ? { olderThanHours } : {}
      ),
    },
    "Không thể dọn sạch thùng rác."
  );
}
