import type {
  BatchOcrConfigResponse,
  CreateDriveBatchRequest,
  DeleteTaskResponse,
  DriveConnectionStatus,
  DriveOAuthStartResponse,
  DrivePickerTokenResponse,
  DriveScanLinkResponse,
  DubBatch,
  DubTask,
  ITransVoiceApi,
  InitUploadBatchRequest,
  InitUploadBatchResponse,
  JobRunListResponse,
  JobRunStatus,
  OcrConfig,
  OcrPreviewResponse,
  RetryFailedBatchResponse,
  SpeakerReanalyzeResponse,
  SrtJobStatus,
  TaskFrameSnapshot,
  TaskOcrConfigResponse,
  TaskSpeakersResponse,
  TaskSrtScoreResponse,
  TransVoiceSseEvent,
  TransvoiceLogLevel,
  TransvoiceLogListResponse,
  TransvoiceMonitoringResponse,
  UpdateTaskPayload,
} from "../types/transvoice.ts";
import {
  ApiHttpError,
  parseErrorDetail,
  requestAuthorizedJson,
} from "./httpClient.ts";

export interface VideoFile {
  name: string;
  kind:
    | "source"
    | "srt"
    | "translation"
    | "narration"
    | "render"
    | "stem"
    | "other";
  marketCode: string | null;
  sizeBytes: number;
}

export interface VideoFilesResponse {
  files: VideoFile[];
  totalBytes: number;
}

export interface DeleteVideoFilesResponse {
  deleted: string[];
  failed: string[];
  freedBytes: number;
  task: DubTask;
}

export class TransVoiceHttpError extends ApiHttpError {
  constructor(status: number, detail: string) {
    super(status, detail, "TransVoiceHttpError");
  }
}

function parseSseChunk(rawEvent: string): TransVoiceSseEvent | null {
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of rawEvent.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  try {
    const payload = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    if (eventName === "snapshot") {
      return {
        type: "snapshot",
        batches: (payload.batches as DubBatch[]) || [],
        serverTime: String(payload.serverTime || new Date().toISOString()),
      };
    }
    if (eventName === "task_update") {
      return {
        type: "task_update",
        taskId: String(payload.taskId),
        batchId: String(payload.batchId),
        status: payload.status as DubTask["status"],
        progressPct: Number(payload.progressPct ?? 0),
        duration: payload.duration == null ? null : Number(payload.duration),
        outputDriveWebLink:
          typeof payload.outputDriveWebLink === "string"
            ? payload.outputDriveWebLink
            : null,
        targetMarketId:
          typeof payload.targetMarketId === "string"
            ? payload.targetMarketId
            : payload.targetMarketId === null
            ? null
            : undefined,
        targetMarketIds: Array.isArray(payload.targetMarketIds)
          ? payload.targetMarketIds.map((v) => String(v))
          : undefined,
        filmId:
          typeof payload.filmId === "string"
            ? payload.filmId
            : payload.filmId === null
            ? null
            : undefined,
        marketTranslations:
          payload.marketTranslations &&
          typeof payload.marketTranslations === "object"
            ? (payload.marketTranslations as Record<
                string,
                import("../types/transvoice.ts").MarketTranslationState
              >)
            : undefined,
        translateStatus:
          typeof payload.translateStatus === "string"
            ? (payload.translateStatus as DubTask["translateStatus"])
            : undefined,
        translateProgressPct:
          payload.translateProgressPct !== undefined
            ? Number(payload.translateProgressPct)
            : undefined,
        translatedSrtPath:
          typeof payload.translatedSrtPath === "string"
            ? payload.translatedSrtPath
            : payload.translatedSrtPath === null
            ? null
            : undefined,
        translateErrorMessage:
          typeof payload.translateErrorMessage === "string"
            ? payload.translateErrorMessage
            : payload.translateErrorMessage === null
            ? null
            : undefined,
        errorCode:
          typeof payload.errorCode === "string" ? payload.errorCode : null,
        errorMessage:
          typeof payload.errorMessage === "string" ? payload.errorMessage : null,
        updatedAt: String(payload.updatedAt || new Date().toISOString()),
      };
    }
    if (eventName === "batch_update") {
      return {
        type: "batch_update",
        batchId: String(payload.batchId),
        status: payload.status as DubBatch["status"],
        updatedAt: String(payload.updatedAt || new Date().toISOString()),
      };
    }
    if (eventName === "narration_update") {
      const rawProgress = payload.progress as Record<string, unknown> | undefined;
      return {
        type: "narration_update",
        taskId: String(payload.taskId),
        marketId: String(payload.marketId),
        state: String(payload.state || "new") as
          | "new"
          | "preparing"
          | "review"
          | "queued"
          | "running"
          | "ready"
          | "failed",
        version: Number(payload.version ?? 0),
        message: typeof payload.message === "string" ? payload.message : null,
        provider:
          typeof payload.provider === "string" && payload.provider.trim()
            ? payload.provider.trim()
            : undefined,
        progress:
          rawProgress && typeof rawProgress === "object"
            ? {
                completed: Number(rawProgress.completed ?? 0),
                total: Number(rawProgress.total ?? 0),
                percent: Number(rawProgress.percent ?? 0),
                stage: String(rawProgress.stage || ""),
              }
            : undefined,
        updatedAt: String(payload.updatedAt || new Date().toISOString()),
      };
    }
    if (eventName === "render_update") {
      return {
        type: "render_update",
        taskId: String(payload.taskId),
        marketId: String(payload.marketId),
        state: String(payload.state || "queued") as
          | "queued"
          | "separating"
          | "mixing"
          | "ready"
          | "failed"
          | "deleted",
        progressPct: Number(payload.progressPct ?? 0),
        stage: typeof payload.stage === "string" ? payload.stage : undefined,
        outputPath:
          typeof payload.outputPath === "string" ? payload.outputPath : null,
        fileSize:
          payload.fileSize !== undefined && payload.fileSize !== null
            ? Number(payload.fileSize)
            : null,
        message: typeof payload.message === "string" ? payload.message : null,
        updatedAt: String(payload.updatedAt || new Date().toISOString()),
      };
    }
    if (eventName === "srt_job_update") {
      return {
        type: "srt_job_update",
        jobId: String(payload.jobId),
        marketId: String(payload.marketId),
        marketCode: String(payload.marketCode || ""),
        status: String(payload.status || "queued") as SrtJobStatus,
        progressPct: Number(payload.progressPct ?? 0),
        errorMessage: typeof payload.errorMessage === "string" ? payload.errorMessage : null,
        hasOutput: Boolean(payload.hasOutput),
        costUsd: Number(payload.costUsd ?? 0),
      };
    }
    if (eventName === "log_update") {
      return {
        type: "log_update",
        logId: String(payload.logId || ""),
        level: String(payload.level || "info"),
        eventType: String(payload.eventType || ""),
        updatedAt: String(payload.updatedAt || new Date().toISOString()),
      };
    }
    if (eventName === "resync_required") {
      return {
        type: "resync_required",
        reason: String(payload.reason || "stream_overflow"),
      };
    }
  } catch {
    return null;
  }
  return null;
}

export class HttpTransVoiceApi implements ITransVoiceApi {
  private readonly baseUrl: string;

  constructor(baseUrl = "") {
    this.baseUrl = baseUrl.replace(/\/$/, "");
  }

  private async requestJson<T>(
    path: string,
    accessToken: string,
    init: RequestInit = {},
    fallbackError = "Không thể kết nối tới máy chủ xử lý. Vui lòng thử lại."
  ): Promise<T> {
    try {
      return await requestAuthorizedJson<T>(
        `${this.baseUrl}${path}`,
        accessToken,
        {
          credentials: "include",
          ...init,
        },
        fallbackError
      );
    } catch (err) {
      if (err instanceof ApiHttpError) {
        throw new TransVoiceHttpError(err.status, err.detail);
      }
      throw err;
    }
  }

  async getDriveStatus(accessToken: string): Promise<DriveConnectionStatus> {
    return this.requestJson<DriveConnectionStatus>(
      "/api/v1/drive/status",
      accessToken,
      { method: "GET" },
      "Không thể kiểm tra trạng thái kết nối Google Drive."
    );
  }

  async startDriveOAuth(accessToken: string): Promise<DriveOAuthStartResponse> {
    return this.requestJson<DriveOAuthStartResponse>(
      "/api/v1/drive/oauth/start",
      accessToken,
      { method: "POST" },
      "Không thể khởi tạo kết nối Google Drive."
    );
  }

  async getDrivePickerToken(
    accessToken: string
  ): Promise<DrivePickerTokenResponse> {
    return this.requestJson<DrivePickerTokenResponse>(
      "/api/v1/drive/picker-token",
      accessToken,
      { method: "POST" },
      "Không thể mở cửa sổ chọn file Google Drive."
    );
  }

  async scanDriveLink(
    accessToken: string,
    url: string
  ): Promise<DriveScanLinkResponse> {
    return this.requestJson<DriveScanLinkResponse>(
      "/api/v1/drive/scan-link",
      accessToken,
      {
        method: "POST",
        body: JSON.stringify({ url }),
      },
      "Không thể quét danh sách video từ đường dẫn Google Drive."
    );
  }

  async disconnectDrive(accessToken: string): Promise<void> {
    await this.requestJson<{ disconnected: boolean }>(
      "/api/v1/drive/connection",
      accessToken,
      { method: "DELETE" },
      "Không thể ngắt kết nối Google Drive."
    );
  }

  async createDriveBatch(
    accessToken: string,
    payload: CreateDriveBatchRequest
  ): Promise<DubBatch> {
    return this.requestJson<DubBatch>(
      "/api/v1/transvoice/batches/drive",
      accessToken,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      "Không thể gửi lô xử lý từ Google Drive."
    );
  }

  async initLocalUploadBatch(
    accessToken: string,
    payload: InitUploadBatchRequest
  ): Promise<InitUploadBatchResponse> {
    return this.requestJson<InitUploadBatchResponse>(
      "/api/v1/transvoice/batches/upload/init",
      accessToken,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      "Không thể khởi tạo phiên tải file lên từ máy tính."
    );
  }

  async listBatches(
    accessToken: string,
    limit = 20,
    offset = 0
  ): Promise<DubBatch[]> {
    const query = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    return this.requestJson<DubBatch[]>(
      `/api/v1/transvoice/batches?${query.toString()}`,
      accessToken,
      { method: "GET" },
      "Không thể tải danh sách hàng đợi xử lý."
    );
  }

  async getBatch(accessToken: string, batchId: string): Promise<DubBatch> {
    return this.requestJson<DubBatch>(
      `/api/v1/transvoice/batches/${encodeURIComponent(batchId)}`,
      accessToken,
      { method: "GET" },
      "Không thể tải chi tiết lô xử lý."
    );
  }

  async cancelTask(accessToken: string, taskId: string): Promise<DubTask> {
    return this.requestJson<DubTask>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/cancel`,
      accessToken,
      { method: "POST" },
      "Không thể hủy tác vụ video."
    );
  }

  async retryTask(accessToken: string, taskId: string): Promise<DubTask> {
    return this.requestJson<DubTask>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/retry`,
      accessToken,
      { method: "POST" },
      "Không thể thử lại tác vụ video."
    );
  }

  async updateTask(
    accessToken: string,
    taskId: string,
    payload: string | UpdateTaskPayload
  ): Promise<DubTask> {
    const body = typeof payload === "string" ? { fileName: payload } : payload;
    return this.requestJson<DubTask>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}`,
      accessToken,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
      "Không thể cập nhật thông tin video."
    );
  }

  async deleteTask(
    accessToken: string,
    taskId: string
  ): Promise<DeleteTaskResponse> {
    return this.requestJson<DeleteTaskResponse>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}`,
      accessToken,
      { method: "DELETE" },
      "Không thể xóa video."
    );
  }

  async listTaskFiles(
    accessToken: string,
    taskId: string
  ): Promise<VideoFilesResponse> {
    return this.requestJson<VideoFilesResponse>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/files`,
      accessToken,
      { method: "GET" },
      "Không thể tải danh sách file của video."
    );
  }

  async deleteTaskFiles(
    accessToken: string,
    taskId: string,
    names: string[]
  ): Promise<DeleteVideoFilesResponse> {
    return this.requestJson<DeleteVideoFilesResponse>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/files/delete`,
      accessToken,
      { method: "POST", body: JSON.stringify({ names }) },
      "Không thể xóa file đã chọn."
    );
  }

  async retryFailedBatch(
    accessToken: string,
    batchId: string
  ): Promise<RetryFailedBatchResponse> {
    return this.requestJson<RetryFailedBatchResponse>(
      `/api/v1/transvoice/batches/${encodeURIComponent(batchId)}/retry-failed`,
      accessToken,
      { method: "POST" },
      "Không thể thử lại các video lỗi trong lô."
    );
  }

  async subscribeEvents(
    getAccessToken: () => Promise<string | null>,
    onEvent: (event: TransVoiceSseEvent) => void,
    onError: (error: Error) => void,
    signal: AbortSignal
  ): Promise<void> {
    let attempt = 0;
    let authRetryAttempted = false;

    while (!signal.aborted) {
      try {
        const token = await getAccessToken();
        if (!token) {
          throw new TransVoiceHttpError(
            401,
            "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."
          );
        }

        const response = await fetch(`${this.baseUrl}/api/v1/transvoice/events`, {
          method: "GET",
          headers: {
            Accept: "text/event-stream",
            Authorization: `Bearer ${token}`,
          },
          signal,
        });

        if (response.status === 401 && !authRetryAttempted) {
          authRetryAttempted = true;
          const refreshedToken = await getAccessToken();
          if (refreshedToken && refreshedToken !== token) {
            continue;
          }
        }

        if (!response.ok || !response.body) {
          const detail = await parseErrorDetail(
            response,
            "Không thể kết nối luồng cập nhật tiến độ thời gian thực."
          );
          throw new TransVoiceHttpError(response.status, detail);
        }

        attempt = 0;
        authRetryAttempted = false;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (!signal.aborted) {
          const { value, done } = await reader.read();
          if (done) {
            break;
          }
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() ?? "";
          for (const frame of frames) {
            const parsed = parseSseChunk(frame);
            if (parsed) {
              onEvent(parsed);
            }
          }
        }

        if (!signal.aborted) {
          await new Promise<void>((resolve) => {
            const timer = setTimeout(resolve, 600);
            signal.addEventListener(
              "abort",
              () => {
                clearTimeout(timer);
                resolve();
              },
              { once: true }
            );
          });
        }
      } catch (err) {
        if (signal.aborted) {
          return;
        }
        const error =
          err instanceof Error
            ? err
            : new Error("Mất kết nối luồng cập nhật tiến độ.");
        onError(error);
        if (
          error instanceof TransVoiceHttpError &&
          (error.status === 401 || error.status === 403 || error.status === 501)
        ) {
          return;
        }
        attempt += 1;
        const delayMs = Math.min(15000, 1000 * Math.pow(2, attempt));
        await new Promise((resolve) => setTimeout(resolve, delayMs));
      }
    }
  }
}

const httpTransVoiceApi = new HttpTransVoiceApi();
export const transVoiceApi: ITransVoiceApi = httpTransVoiceApi;
export const videoFilesApi: Pick<
  HttpTransVoiceApi,
  "listTaskFiles" | "deleteTaskFiles"
> = httpTransVoiceApi;

export async function fetchTransvoiceLogs(
  params: {
    page?: number;
    pageSize?: number;
    level?: "all" | TransvoiceLogLevel;
    step?: "all" | "srt" | "translate" | "tts" | "render" | "srt_file" | "auth";
    videoId?: string;
    search?: string;
  },
  accessToken: string
): Promise<TransvoiceLogListResponse> {
  const query = new URLSearchParams();
  if (params.page) query.set("page", String(params.page));
  if (params.pageSize) query.set("pageSize", String(params.pageSize));
  if (params.level && params.level !== "all") query.set("level", params.level);
  if (params.step && params.step !== "all") query.set("step", params.step);
  if (params.videoId) query.set("videoId", params.videoId);
  if (params.search) query.set("search", params.search);

  const qs = query.toString();
  try {
    return await requestAuthorizedJson<TransvoiceLogListResponse>(
      `/api/v1/transvoice/logs${qs ? `?${qs}` : ""}`,
      accessToken,
      { method: "GET", credentials: "include" },
      "Không thể tải nhật ký hoạt động."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function fetchTransvoiceMonitoring(
  accessToken: string
): Promise<TransvoiceMonitoringResponse> {
  try {
    return await requestAuthorizedJson<TransvoiceMonitoringResponse>(
      "/api/v1/transvoice/monitoring",
      accessToken,
      { method: "GET", credentials: "include" },
      "Không thể tải thông số giám sát hệ thống."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function downloadTaskSrt(
  accessToken: string,
  taskId: string,
  fallbackFileName: string,
  labeled = false
): Promise<void> {
  const response = await fetch(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/srt${labeled ? "?labeled=true" : ""}`,
    {
      method: "GET",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${accessToken}`,
      },
    }
  );
  if (!response.ok) {
    const detail = await parseErrorDetail(
      response,
      "Không thể tải file phụ đề SRT."
    );
    throw new TransVoiceHttpError(response.status, detail);
  }
  const blob = await response.blob();
  const baseName = fallbackFileName.replace(/\.[^/.]+$/, "") || "subtitle";
  const downloadName = labeled ? `${baseName}.speakers.srt` : `${baseName}.srt`;
  const url = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = downloadName;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function translateTaskSrt(
  accessToken: string,
  taskId: string,
  marketIdOrIds?: string | string[] | null
): Promise<DubTask> {
  const payload = Array.isArray(marketIdOrIds)
    ? marketIdOrIds.length > 0
      ? { marketIds: marketIdOrIds }
      : {}
    : marketIdOrIds
    ? { marketId: marketIdOrIds }
    : {};
  try {
    return await requestAuthorizedJson<DubTask>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/translate`,
      accessToken,
      {
        method: "POST",
        credentials: "include",
        body: JSON.stringify(payload),
      },
      "Không thể bắt đầu dịch phụ đề SRT."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function cancelTaskTranslation(
  accessToken: string,
  taskId: string,
  marketIdOrIds?: string | string[] | null
): Promise<DubTask> {
  const payload = Array.isArray(marketIdOrIds)
    ? marketIdOrIds.length > 0
      ? { marketIds: marketIdOrIds }
      : {}
    : marketIdOrIds
    ? { marketId: marketIdOrIds }
    : {};
  try {
    return await requestAuthorizedJson<DubTask>(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/translate/cancel`,
      accessToken,
      {
        method: "POST",
        credentials: "include",
        body: JSON.stringify(payload),
      },
      "Không thể hủy tiến trình dịch phụ đề."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function cancelTaskNarration(
  accessToken: string,
  taskId: string,
  marketId?: string | null
): Promise<{ cancelled: number; taskId: string }> {
  const qs = marketId ? `?market_id=${encodeURIComponent(marketId)}` : "";
  try {
    return await requestAuthorizedJson<{ cancelled: number; taskId: string }>(
      `/api/v1/tts/${encodeURIComponent(taskId)}/cancel${qs}`,
      accessToken,
      {
        method: "POST",
        credentials: "include",
      },
      "Không thể hủy tiến trình tạo giọng đọc."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function fetchJobRuns(
  params: {
    page?: number;
    pageSize?: number;
    status?: "all" | JobRunStatus;
    machineName?: string;
    search?: string;
  },
  accessToken: string
): Promise<JobRunListResponse> {
  const qs = new URLSearchParams();
  qs.set("page", String(params.page ?? 1));
  qs.set("pageSize", String(params.pageSize ?? 20));
  if (params.status && params.status !== "all") {
    qs.set("status", params.status);
  }
  if (params.machineName && params.machineName.trim()) {
    qs.set("machineName", params.machineName.trim());
  }
  if (params.search && params.search.trim()) {
    qs.set("search", params.search.trim());
  }
  try {
    return await requestAuthorizedJson<JobRunListResponse>(
      `/api/v1/transvoice/job-runs?${qs.toString()}`,
      accessToken,
      { method: "GET", credentials: "include" },
      "Không thể tải danh sách theo dõi công việc."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function fetchTaskSrtCompare(
  accessToken: string,
  taskId: string,
  marketCode?: string | null,
  options?: { allMarkets?: boolean }
): Promise<import("../types/transvoice.ts").TaskSrtCompareResponse> {
  const params = new URLSearchParams();
  if (marketCode) {
    params.set("marketCode", marketCode.trim().toUpperCase());
  }
  if (options?.allMarkets) {
    params.set("allMarkets", "true");
  }
  const qs = params.toString() ? `?${params.toString()}` : "";
  try {
    return await requestAuthorizedJson<
      import("../types/transvoice.ts").TaskSrtCompareResponse
    >(
      `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/srt-compare${qs}`,
      accessToken,
      { method: "GET", credentials: "include" },
      "Không thể tải bảng đối chiếu phụ đề SRT."
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new TransVoiceHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function downloadTaskTranslatedSrt(
  accessToken: string,
  taskId: string,
  fallbackFileName: string,
  marketCode?: string | null
): Promise<void> {
  const qs = marketCode
    ? `?marketCode=${encodeURIComponent(marketCode.trim().toUpperCase())}`
    : "";
  const response = await fetch(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/srt/translated${qs}`,
    {
      method: "GET",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${accessToken}`,
      },
    }
  );
  if (!response.ok) {
    const detail = await parseErrorDetail(
      response,
      "Không thể tải file phụ đề sau dịch."
    );
    throw new TransVoiceHttpError(response.status, detail);
  }
  const blob = await response.blob();
  const baseName = fallbackFileName.replace(/\.[^/.]+$/, "") || "subtitle";
  const suffix = marketCode ? `.${marketCode.toUpperCase()}` : ".translated";
  const downloadName = `${baseName}${suffix}.srt`;
  const url = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = downloadName;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function getTaskOcrConfig(
  accessToken: string,
  taskId: string
): Promise<TaskOcrConfigResponse> {
  return requestAuthorizedJson<TaskOcrConfigResponse>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/ocr-config`,
    accessToken,
    { method: "GET" },
    "Không thể tải cấu hình vùng OCR."
  );
}

export async function updateTaskOcrConfig(
  accessToken: string,
  taskId: string,
  config: Partial<OcrConfig>
): Promise<TaskOcrConfigResponse> {
  return requestAuthorizedJson<TaskOcrConfigResponse>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/ocr-config`,
    accessToken,
    { method: "PUT", body: JSON.stringify(config) },
    "Không thể lưu cấu hình vùng OCR."
  );
}

export async function resetTaskOcrConfig(
  accessToken: string,
  taskId: string
): Promise<TaskOcrConfigResponse> {
  return requestAuthorizedJson<TaskOcrConfigResponse>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/ocr-config`,
    accessToken,
    { method: "DELETE" },
    "Không thể đặt lại cấu hình vùng OCR mặc định."
  );
}

export async function updateBatchOcrConfig(
  accessToken: string,
  batchId: string,
  config: Partial<OcrConfig>
): Promise<BatchOcrConfigResponse> {
  return requestAuthorizedJson<BatchOcrConfigResponse>(
    `/api/v1/transvoice/batches/${encodeURIComponent(batchId)}/ocr-config`,
    accessToken,
    { method: "PUT", body: JSON.stringify(config) },
    "Không thể áp dụng vùng OCR cho cả lô."
  );
}

export async function fetchTaskFrame(
  accessToken: string,
  taskId: string,
  timeSec: number,
  maxWidth = 960,
  options?: { format?: "jpeg" | "png"; signal?: AbortSignal }
): Promise<TaskFrameSnapshot> {
  const qs = new URLSearchParams({
    t: String(Math.max(0, Number(timeSec) || 0)),
    maxWidth: String(Math.max(160, Math.min(3840, Math.round(maxWidth)))),
    format: options?.format ?? "jpeg",
  });
  const response = await fetch(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/frame?${qs.toString()}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Authorization: `Bearer ${accessToken}` },
      signal: options?.signal,
    }
  );
  if (!response.ok) {
    const detail = await parseErrorDetail(
      response,
      "Không thể trích khung hình từ video."
    );
    throw new TransVoiceHttpError(response.status, detail);
  }
  const blob = await response.blob();
  return {
    blobUrl: URL.createObjectURL(blob),
    width: Number(response.headers.get("X-Video-Width") || 0) || 1280,
    height: Number(response.headers.get("X-Video-Height") || 0) || 720,
    duration: Number(response.headers.get("X-Video-Duration") || 0) || 0,
    frameTime: Number(response.headers.get("X-Frame-Time") || timeSec) || 0,
  };
}

export async function previewTaskOcr(
  accessToken: string,
  taskId: string,
  timeSec: number,
  config?: Partial<OcrConfig>
): Promise<OcrPreviewResponse> {
  const payload: Record<string, unknown> = { timeSec };
  if (config) payload.config = config;
  return requestAuthorizedJson<OcrPreviewResponse>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/ocr/preview`,
    accessToken,
    { method: "POST", body: JSON.stringify(payload) },
    "Không thể đọc thử chữ trên khung hình."
  );
}

export async function rerunTaskOcr(
  accessToken: string,
  taskId: string,
  options: { config?: Partial<OcrConfig>; mode?: "hardsub_ocr" | "hybrid_ocr" } = {}
): Promise<DubTask> {
  return requestAuthorizedJson<DubTask>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/ocr/rerun`,
    accessToken,
    { method: "POST", body: JSON.stringify(options) },
    "Không thể đưa tác vụ vào hàng đợi đọc lại OCR."
  );
}

export async function fetchTaskSrtScore(
  accessToken: string,
  taskId: string,
  onlyLow = false
): Promise<TaskSrtScoreResponse> {
  const qs = onlyLow ? "?onlyLow=true" : "";
  return requestAuthorizedJson<TaskSrtScoreResponse>(
    `/api/v1/transvoice/tasks/${encodeURIComponent(taskId)}/srt-score${qs}`,
    accessToken,
    { method: "GET" },
    "Không thể tải điểm chất lượng phụ đề SRT."
  );
}

export async function fetchTaskSpeakers(
  accessToken: string,
  taskId: string
): Promise<TaskSpeakersResponse> {
  return requestAuthorizedJson<TaskSpeakersResponse>(
    `/api/v1/tts/speakers/${encodeURIComponent(taskId)}`,
    accessToken,
    { method: "GET" },
    "Không thể tải thông tin nhân vật và giới tính giọng nói."
  );
}

export async function reanalyzeTaskSpeakers(
  accessToken: string,
  taskId: string
): Promise<SpeakerReanalyzeResponse> {
  return requestAuthorizedJson<SpeakerReanalyzeResponse>(
    `/api/v1/tts/speakers/${encodeURIComponent(taskId)}/reanalyze`,
    accessToken,
    { method: "POST" },
    "Không thể chạy phân tích lại người nói cho toàn bộ video."
  );
}
