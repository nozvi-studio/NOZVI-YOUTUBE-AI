import type {
  QuickRenderPreviewResult,
  RenderCapabilitiesResponse,
  RenderJobSummary,
  RenderJobsMapResponse,
  RenderSubtitleConfig,
  TaskRenderOverrides,
  TaskRenderOverridesResponse,
} from "../types/render.ts";
import {
  ApiHttpError,
  buildAuthorizedHeaders,
  parseErrorDetail,
  requestAuthorizedJson,
} from "./httpClient.ts";

export async function listRenderJobs(
  accessToken: string
): Promise<RenderJobsMapResponse> {
  return requestAuthorizedJson<RenderJobsMapResponse>(
    "/api/v1/render/jobs",
    accessToken,
    { method: "GET" },
    "Không thể tải danh sách trạng thái render video."
  );
}

export async function startRenderJob(
  accessToken: string,
  taskId: string,
  marketId: string,
  subtitleConfig?: RenderSubtitleConfig,
  force?: boolean
): Promise<RenderJobSummary> {
  const query = force ? "?force=true" : "";
  return requestAuthorizedJson<RenderJobSummary>(
    `/api/v1/render/tasks/${taskId}/markets/${marketId}${query}`,
    accessToken,
    {
      method: "POST",
      headers: subtitleConfig ? { "Content-Type": "application/json" } : undefined,
      body: subtitleConfig ? JSON.stringify({ subtitleConfig }) : undefined,
    },
    "Không thể đưa video vào hàng đợi render."
  );
}

export async function startRenderBatchForTask(
  accessToken: string,
  taskId: string,
  subtitleConfig?: RenderSubtitleConfig
): Promise<RenderJobsMapResponse> {
  return requestAuthorizedJson<RenderJobsMapResponse>(
    `/api/v1/render/tasks/${taskId}/batch`,
    accessToken,
    {
      method: "POST",
      headers: subtitleConfig ? { "Content-Type": "application/json" } : undefined,
      body: subtitleConfig ? JSON.stringify({ subtitleConfig }) : undefined,
    },
    "Không thể bắt đầu render hàng loạt cho video này."
  );
}

export async function cancelRenderJobs(
  accessToken: string,
  taskId: string,
  marketId?: string | null
): Promise<{ cancelled: number; taskId: string }> {
  const qs = marketId ? `?market_id=${encodeURIComponent(marketId)}` : "";
  return requestAuthorizedJson<{ cancelled: number; taskId: string }>(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/cancel${qs}`,
    accessToken,
    { method: "POST" },
    "Không thể hủy tiến trình render video."
  );
}

export async function fetchRenderedVideoStreamUrl(
  accessToken: string,
  taskId: string,
  marketId: string,
  signal?: AbortSignal
): Promise<string> {
  const res = await requestAuthorizedJson<{
    streamToken: string;
    expiresInSeconds: number;
  }>(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/markets/${encodeURIComponent(marketId)}/stream-token`,
    accessToken,
    { method: "POST", signal },
    "Không thể khởi tạo luồng phát video thành phẩm."
  );
  const qs = new URLSearchParams({ token: res.streamToken });
  return `/api/v1/render/tasks/${encodeURIComponent(taskId)}/markets/${encodeURIComponent(marketId)}/stream?${qs.toString()}`;
}

export async function fetchRenderedVideoBlob(
  accessToken: string,
  taskId: string,
  marketId: string
): Promise<{ blob: Blob; fileName: string }> {
  const response = await fetch(
    `/api/v1/render/tasks/${taskId}/markets/${marketId}/download`,
    {
      method: "GET",
      headers: buildAuthorizedHeaders(accessToken, { Accept: "video/mp4" }),
    }
  );
  if (!response.ok) {
    const detail = await parseErrorDetail(
      response,
      "Không thể tải tệp video thành phẩm."
    );
    throw new ApiHttpError(response.status, detail);
  }
  const disp = response.headers.get("Content-Disposition") ?? "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const fileName = match?.[1] ?? "video-dubbed.mp4";
  const blob = await response.blob();
  return { blob, fileName };
}

export async function fetchRenderCapabilities(
  accessToken: string
): Promise<RenderCapabilitiesResponse> {
  return requestAuthorizedJson<RenderCapabilitiesResponse>(
    "/api/v1/render/capabilities",
    accessToken,
    { method: "GET" },
    "Không thể kiểm tra cấu hình xuất video."
  );
}

export async function fetchQuickRenderPreview(
  accessToken: string,
  taskId: string,
  marketId: string,
  options: {
    startSec?: number;
    durationSec?: number;
    format?: "mp4" | "png";
    subtitleConfig?: RenderSubtitleConfig;
    taskOverrides?: TaskRenderOverrides | null;
    signal?: AbortSignal;
  } = {}
): Promise<QuickRenderPreviewResult> {
  const payload: Record<string, unknown> = {
    startSec: options.startSec ?? 0,
    durationSec: options.durationSec ?? 10,
    format: options.format ?? "mp4",
    subtitleConfig: options.subtitleConfig,
  };
  if (options.taskOverrides !== undefined) {
    payload.taskOverrides = options.taskOverrides;
  }
  const response = await fetch(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/markets/${encodeURIComponent(marketId)}/preview`,
    {
      method: "POST",
      headers: buildAuthorizedHeaders(accessToken, {
        "Content-Type": "application/json",
      }),
      body: JSON.stringify(payload),
      signal: options.signal,
    }
  );
  if (!response.ok) {
    const detail = await parseErrorDetail(
      response,
      "Không thể tạo bản xem nhanh."
    );
    throw new ApiHttpError(response.status, detail);
  }
  const blob = await response.blob();
  return {
    blob,
    meta: {
      maskMode: response.headers.get("X-Render-Mask-Mode"),
      maskStatus: response.headers.get("X-Render-Mask-Status"),
      dialogueSource: response.headers.get("X-Render-Dialogue-Source"),
      aspect: response.headers.get("X-Render-Aspect"),
    },
  };
}

export async function getTaskRenderOverrides(
  accessToken: string,
  taskId: string
): Promise<TaskRenderOverridesResponse> {
  return requestAuthorizedJson<TaskRenderOverridesResponse>(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/overrides`,
    accessToken,
    { method: "GET" },
    "Không thể tải cấu hình riêng của video."
  );
}

export async function updateTaskRenderOverrides(
  accessToken: string,
  taskId: string,
  overrides: TaskRenderOverrides
): Promise<TaskRenderOverridesResponse> {
  return requestAuthorizedJson<TaskRenderOverridesResponse>(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/overrides`,
    accessToken,
    {
      method: "PUT",
      body: JSON.stringify(overrides),
    },
    "Không thể lưu cấu hình riêng cho video."
  );
}

export async function deleteTaskRenderOverrides(
  accessToken: string,
  taskId: string
): Promise<TaskRenderOverridesResponse> {
  return requestAuthorizedJson<TaskRenderOverridesResponse>(
    `/api/v1/render/tasks/${encodeURIComponent(taskId)}/overrides`,
    accessToken,
    { method: "DELETE" },
    "Không thể đặt lại cấu hình mặc định cho video."
  );
}

export async function downloadRenderedVideo(
  accessToken: string,
  taskId: string,
  marketId: string,
  fallbackFileName?: string
): Promise<void> {
  const { blob, fileName } = await fetchRenderedVideoBlob(
    accessToken,
    taskId,
    marketId
  );
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fallbackFileName || fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
