import type {
  SrtJobStatus,
  SrtJobUpdateEvent,
  TaskSrtCompareResponse,
} from "../../types/transvoice.ts";

export interface SrtJobMarket {
  marketId: string;
  marketCode: string;
  status: SrtJobStatus;
  progressPct: number;
  errorMessage: string | null;
  hasOutput: boolean;
  costUsd: number;
}

export interface SrtJob {
  id: string;
  fileName: string;
  cueCount: number;
  createdAt: string;
  markets: SrtJobMarket[];
}

export interface RejectedSrtFile {
  fileName: string;
  reason: string;
}

/** `new`: no market chosen yet. */
export type OverallStatus = "new" | "running" | "completed" | "failed" | "stopped";
export type SrtJobFilter = "all" | OverallStatus;

export const MAX_SRT_FILES = 20;
export const MAX_SRT_BYTES = 5 * 1024 * 1024;

const ACTIVE: ReadonlySet<SrtJobStatus> = new Set(["queued", "translating", "stopping"]);

/** Returns the same array when the event is for a job that is not in the list. */
export function applySrtJobEvent(jobs: SrtJob[], event: SrtJobUpdateEvent): SrtJob[] {
  if (!jobs.some((job) => job.id === event.jobId)) return jobs;
  const market: SrtJobMarket = {
    marketId: event.marketId,
    marketCode: event.marketCode,
    status: event.status,
    progressPct: event.progressPct,
    errorMessage: event.errorMessage,
    hasOutput: event.hasOutput,
    costUsd: event.costUsd,
  };
  return jobs.map((job) => {
    if (job.id !== event.jobId) return job;
    const others = job.markets.filter((item) => item.marketId !== event.marketId);
    const markets = [...others, market].sort((a, b) => a.marketCode.localeCompare(b.marketCode));
    return { ...job, markets };
  });
}

/** Keep the open detail window's status live; its lines are loaded again when a market ends. */
export function applySrtJobEventToCompare(
  compare: TaskSrtCompareResponse,
  event: SrtJobUpdateEvent
): TaskSrtCompareResponse {
  if (compare.taskId !== event.jobId) return compare;
  const live = {
    translateStatus: event.status === "stopping" ? ("translating" as const) : event.status,
    translateProgressPct: event.progressPct,
  };
  return {
    ...compare,
    ...(compare.marketId === event.marketId ? live : {}),
    availableTranslations: compare.availableTranslations?.map((item) =>
      item.marketId === event.marketId ? { ...item, ...live } : item
    ),
  };
}

export function deriveJobStatus(job: SrtJob): OverallStatus {
  const statuses = job.markets.map((market) => market.status);
  if (statuses.length === 0) return "new";
  if (statuses.some((status) => ACTIVE.has(status))) return "running";
  if (statuses.includes("failed")) return "failed";
  if (statuses.includes("idle")) return "stopped";
  return "completed";
}

/** Ticked markets still to do; when all of them are finished, the same markets once more. */
export function marketsToTranslate(job: SrtJob, selectedIds: string[]): string[] {
  const done = new Set(job.markets.filter((m) => m.status === "completed").map((m) => m.marketId));
  const left = selectedIds.filter((id) => !done.has(id));
  return left.length > 0 ? left : selectedIds;
}

export function filterJobs(jobs: SrtJob[], query: string, status: SrtJobFilter): SrtJob[] {
  const wanted = query.trim().toLowerCase();
  return jobs.filter(
    (job) =>
      job.fileName.toLowerCase().includes(wanted) &&
      (status === "all" || deriveJobStatus(job) === status)
  );
}

/** Split dropped files into the ones worth sending and the reasons for the rest. */
export function selectSrtFiles<T extends { name: string; size: number }>(
  files: T[]
): { accepted: T[]; rejected: RejectedSrtFile[] } {
  const accepted: T[] = [];
  const rejected: RejectedSrtFile[] = [];
  for (const file of files) {
    if (!file.name.toLowerCase().endsWith(".srt")) {
      rejected.push({ fileName: file.name, reason: "Chỉ nhận file .srt." });
    } else if (file.size > MAX_SRT_BYTES) {
      rejected.push({ fileName: file.name, reason: "File lớn hơn 5 MB." });
    } else if (accepted.length >= MAX_SRT_FILES) {
      rejected.push({ fileName: file.name, reason: `Mỗi lượt chỉ gửi được tối đa ${MAX_SRT_FILES} file.` });
    } else {
      accepted.push(file);
    }
  }
  return { accepted, rejected };
}
