import {
  ApiHttpError,
  buildAuthorizedHeaders,
  parseErrorDetail,
  requestAuthorizedJson,
} from "../../../services/httpClient.ts";
import type { TaskSrtCompareResponse } from "../../../types/transvoice.ts";
import type { RejectedSrtFile, SrtJob } from "../srtJobs.ts";

const BASE = "/api/v1/srt-jobs";

async function send(
  path: string,
  token: string,
  init: RequestInit,
  fallbackError: string
): Promise<Response> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: buildAuthorizedHeaders(token),
  });
  if (!response.ok) {
    throw new ApiHttpError(response.status, await parseErrorDetail(response, fallbackError));
  }
  return response;
}

export function listSrtJobs(token: string): Promise<SrtJob[]> {
  return requestAuthorizedJson(BASE, token, {}, "Không thể tải danh sách file SRT.");
}

export async function createSrtJobs(
  token: string,
  files: File[]
): Promise<{ jobs: SrtJob[]; rejected: RejectedSrtFile[] }> {
  // The browser sets the multipart header itself, so this cannot go through the JSON helper.
  const body = new FormData();
  files.forEach((file) => body.append("files", file));
  const response = await send("", token, { method: "POST", body }, "Không thể gửi file SRT.");
  return response.json();
}

export function translateSrtJob(token: string, jobId: string, marketIds: string[]): Promise<SrtJob> {
  return requestAuthorizedJson(
    `${BASE}/${jobId}/translate`,
    token,
    { method: "POST", body: JSON.stringify({ marketIds }) },
    "Không thể dịch lại file SRT."
  );
}

export function cancelSrtJob(token: string, jobId: string): Promise<SrtJob> {
  return requestAuthorizedJson(
    `${BASE}/${jobId}/cancel`,
    token,
    { method: "POST" },
    "Không thể dừng việc dịch."
  );
}

export async function deleteSrtJob(token: string, jobId: string): Promise<void> {
  await send(`/${jobId}`, token, { method: "DELETE" }, "Không thể xóa file SRT.");
}

export function fetchSrtJobCompare(
  token: string,
  jobId: string,
  marketCode: string | null,
  allMarkets: boolean
): Promise<TaskSrtCompareResponse> {
  const params = new URLSearchParams({ allMarkets: String(allMarkets) });
  if (marketCode) params.set("marketCode", marketCode);
  return requestAuthorizedJson(
    `${BASE}/${jobId}/compare?${params}`,
    token,
    {},
    "Không thể tải chi tiết phụ đề."
  );
}

/** Download one translated file, or the original when `marketCode` is null. */
export async function downloadSrtJob(
  token: string,
  job: Pick<SrtJob, "id" | "fileName">,
  marketCode: string | null
): Promise<void> {
  const query = marketCode ? `?marketCode=${encodeURIComponent(marketCode)}` : "";
  const response = await send(`/${job.id}/download${query}`, token, {}, "Không thể tải file SRT.");
  const url = URL.createObjectURL(await response.blob());
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = marketCode
      ? `${job.fileName.replace(/\.srt$/i, "")}.${marketCode}.srt`
      : job.fileName;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}
