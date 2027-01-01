import React from "react";
import { useAuth, type ToastState } from "../../../contexts/AuthContext.tsx";
import { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import type {
  JobRunItem,
  JobRunStatus,
  TransvoiceEventLog,
  TransvoiceLogLevel,
} from "../../../types/transvoice.ts";
import { fetchJobRuns, fetchTransvoiceLogs } from "../../../services/transVoiceApi.ts";
import { ToastFeedback } from "../../../components/common/ToastFeedback.tsx";
import {
  BADGE_BASE,
  BTN_SECONDARY,
  FILTER_PILL_ACTIVE,
  FILTER_PILL_INACTIVE,
  TOOLBAR_CONTROL,
} from "../../../components/ui/uiTokens.ts";

type LogStepFilter = "all" | "srt" | "translate" | "tts" | "render" | "srt_file" | "market" | "auth";
type LogsViewTab = "jobs" | "events";

const JOB_STATUS_TABS: Array<{ id: "all" | JobRunStatus; label: string }> = [
  { id: "all", label: "Tất cả" },
  { id: "running", label: "Đang xử lý" },
  { id: "completed", label: "Hoàn thành" },
  { id: "failed", label: "Lỗi" },
  { id: "cancelled", label: "Đã hủy" },
];

const JOB_STATUS_BADGE: Record<JobRunStatus, { label: string; cls: string }> = {
  running: {
    label: "Đang xử lý",
    cls: "bg-selected text-accent border-indigo-200",
  },
  completed: {
    label: "Hoàn thành",
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  failed: {
    label: "Lỗi",
    cls: "bg-rose-50 text-rose-700 border-rose-200",
  },
  cancelled: {
    label: "Đã hủy",
    cls: "bg-canvas text-secondary border-subtle",
  },
};

const STAGE_LABELS: Record<string, string> = {
  queued: "Chờ xử lý",
  uploading: "Đang tải lên",
  srt: "Tách phụ đề SRT",
  translate: "Dịch phụ đề",
  tts: "Tạo giọng đọc",
  render: "Xuất video",
  completed: "Hoàn tất",
};

function formatStageLabel(stage: string): string {
  return STAGE_LABELS[stage] || stage || "—";
}

function formatDurationSec(sec: number | null): string {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return "—";
  const rounded = Math.max(0, Math.round(sec));
  const hrs = Math.floor(rounded / 3600);
  const mins = Math.floor((rounded % 3600) / 60);
  const secs = rounded % 60;
  if (hrs > 0) return `${hrs}g ${mins}p ${secs}s`;
  if (mins > 0) return `${mins}p ${secs}s`;
  return `${secs}s`;
}

function formatUsdCost(cost: number): string {
  if (!cost || cost <= 0) return "—";
  return `$${cost.toFixed(4)}`;
}

const STEP_FILTER_OPTIONS: Array<{ id: LogStepFilter; label: string }> = [
  { id: "all", label: "Tất cả bước" },
  { id: "srt", label: "Bước 1: SRT" },
  { id: "translate", label: "Bước 2: Dịch thuật" },
  { id: "tts", label: "Bước 3: Giọng đọc TTS" },
  { id: "render", label: "Bước 4: Render Video" },
  { id: "srt_file", label: "Dịch file SRT" },
  { id: "market", label: "Thị trường" },
  { id: "auth", label: "Đăng nhập" },
];

const EVENT_TYPE_LABELS: Record<string, string> = {
  drive_batch_queued: "Nạp video từ Google Drive",
  upload_batch_init: "Khởi tạo tải video từ máy",
  task_cancelled: "Hủy xử lý video",
  task_reextract: "Tách lại phụ đề SRT",
  task_retried: "Thử lại tác vụ",
  task_renamed: "Đổi tên video",
  task_deleted: "Xóa video",
  task_files_deleted: "Xóa file của video",
  task_completed: "Hoàn tất tách phụ đề SRT",
  task_requeued: "Đưa lại vào hàng đợi",
  task_failed: "Lỗi tách phụ đề SRT",
  task_translate_started: "Bắt đầu dịch phụ đề",
  task_translate_completed: "Hoàn tất dịch phụ đề",
  task_translate_failed: "Lỗi dịch phụ đề",
  tts_started: "Bắt đầu tạo giọng đọc TTS",
  tts_completed: "Hoàn tất giọng đọc TTS",
  tts_failed: "Lỗi tạo giọng đọc TTS",
  render_started: "Bắt đầu render video",
  render_completed: "Hoàn tất render video",
  render_failed: "Lỗi render video",
  srt_job_added: "Thêm file SRT",
  srt_job_translate_started: "Bắt đầu dịch file SRT",
  srt_job_translate_completed: "Hoàn tất dịch file SRT",
  srt_job_translate_failed: "Lỗi dịch file SRT",
  srt_job_stopped: "Dừng dịch file SRT",
  srt_job_deleted: "Xóa file SRT",
  srt_job_characters_skipped: "Không đọc được nhân vật",
  task_characters_skipped: "Không đọc được nhân vật",
  market_created: "Thêm thị trường",
  market_updated: "Sửa thị trường",
  market_enabled: "Kích hoạt thị trường",
  market_disabled: "Tạm tắt thị trường",
  market_deleted: "Xóa thị trường",
  auth_login: "Đăng nhập",
  auth_logout: "Đăng xuất",
};

function getEventTypeLabel(eventType: string): string {
  return EVENT_TYPE_LABELS[eventType] || eventType;
}

const LEVEL_TABS: Array<{ id: "all" | TransvoiceLogLevel; label: string }> = [
  { id: "all", label: "Tất cả" },
  { id: "info", label: "Thông tin" },
  { id: "success", label: "Thành công" },
  { id: "warning", label: "Cảnh báo" },
  { id: "error", label: "Lỗi" },
];

const LEVEL_BADGE: Record<TransvoiceLogLevel, { label: string; cls: string }> = {
  info: {
    label: "Thông tin",
    cls: "bg-elevated text-secondary border-subtle",
  },
  success: {
    label: "Thành công",
    cls: "bg-emerald-50 text-emerald-800 border-emerald-200",
  },
  warning: {
    label: "Cảnh báo",
    cls: "bg-amber-50 text-amber-900 border-amber-200",
  },
  error: {
    label: "Lỗi",
    cls: "bg-red-50 text-red-800 border-red-200",
  },
};

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour12: false,
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

function formatFullTime(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour12: false,
      year: "numeric",
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

function getActorDisplay(entry: TransvoiceEventLog): string {
  const name = entry.actorName?.trim();
  const email = entry.actorEmail?.trim();
  if (name) return name;
  if (email) return email;
  return "Hệ thống";
}

function getActorFullDisplay(entry: TransvoiceEventLog): string {
  const name = entry.actorName?.trim();
  const email = entry.actorEmail?.trim();
  if (name && email) return `${name} (${email})`;
  if (name) return name;
  if (email) return email;
  return "Hệ thống";
}

export function SystemLogsWorkspace() {
  const { session } = useAuth();
  const { subscribeLogUpdates } = useTransVoiceActions();
  const accessToken = session?.accessToken || null;

  const [activeTab, setActiveTab] = React.useState<LogsViewTab>("jobs");

  const [logs, setLogs] = React.useState<TransvoiceEventLog[]>([]);
  const [total, setTotal] = React.useState(0);
  const [page, setPage] = React.useState(1);
  const [pageSize] = React.useState(20);
  const [levelFilter, setLevelFilter] = React.useState<"all" | TransvoiceLogLevel>("all");
  const [stepFilter, setStepFilter] = React.useState<LogStepFilter>("all");
  const [isLiveSync, setIsLiveSync] = React.useState(true);
  const [searchInput, setSearchInput] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [isLoading, setIsLoading] = React.useState(false);
  const [expandedId, setExpandedId] = React.useState<string | null>(null);
  const [toast, setToast] = React.useState<ToastState | null>(null);

  const [jobRuns, setJobRuns] = React.useState<JobRunItem[]>([]);
  const [jobsTotal, setJobsTotal] = React.useState(0);
  const [jobsPage, setJobsPage] = React.useState(1);
  const [jobStatusFilter, setJobStatusFilter] = React.useState<"all" | JobRunStatus>("all");
  const [jobsSearchInput, setJobsSearchInput] = React.useState("");
  const [debouncedJobsSearch, setDebouncedJobsSearch] = React.useState("");
  const [isJobsLoading, setIsJobsLoading] = React.useState(false);
  const [expandedJobId, setExpandedJobId] = React.useState<string | null>(null);

  React.useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedJobsSearch(jobsSearchInput.trim());
      setJobsPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [jobsSearchInput]);

  const loadJobRuns = React.useCallback(
    async (silent = false) => {
      if (!accessToken) return;
      if (silent && typeof document !== "undefined" && document.hidden) return;
      if (!silent) setIsJobsLoading(true);
      try {
        const res = await fetchJobRuns(
          {
            page: jobsPage,
            pageSize,
            status: jobStatusFilter,
            search: debouncedJobsSearch,
          },
          accessToken
        );
        setJobRuns(res.items);
        setJobsTotal(res.total);
      } catch (err) {
        if (!silent) {
          setToast({
            id: String(Date.now()),
            type: "error",
            message:
              err instanceof Error
                ? err.message
                : "Không thể tải danh sách theo dõi công việc.",
          });
        }
      } finally {
        if (!silent) setIsJobsLoading(false);
      }
    },
    [accessToken, jobsPage, pageSize, jobStatusFilter, debouncedJobsSearch]
  );

  React.useEffect(() => {
    if (activeTab === "jobs") {
      void loadJobRuns(false);
    }
  }, [activeTab, loadJobRuns]);

  React.useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadLogs = React.useCallback(
    async (silent = false) => {
      if (!accessToken) return;
      if (silent && typeof document !== "undefined" && document.hidden) return;
      if (!silent) setIsLoading(true);
      try {
        const res = await fetchTransvoiceLogs(
          {
            page,
            pageSize,
            level: levelFilter,
            step: stepFilter,
            search: debouncedSearch,
          },
          accessToken
        );
        setLogs(res.items);
        setTotal(res.total);
      } catch (err) {
        if (!silent) {
          setToast({
            id: String(Date.now()),
            type: "error",
            message: err instanceof Error ? err.message : "Không thể tải nhật ký hoạt động.",
          });
        }
      } finally {
        if (!silent) setIsLoading(false);
      }
    },
    [accessToken, page, pageSize, levelFilter, stepFilter, debouncedSearch]
  );

  React.useEffect(() => {
    if (activeTab === "events") {
      void loadLogs(false);
    }
  }, [activeTab, loadLogs]);

  // Realtime SSE sync when new logs are written by any user
  React.useEffect(() => {
    if (!accessToken || !isLiveSync) return;
    let debounceTimer: number | null = null;
    const unsubscribe = subscribeLogUpdates(() => {
      if (debounceTimer !== null) return;
      debounceTimer = window.setTimeout(() => {
        debounceTimer = null;
        if (activeTab === "events" && page === 1) {
          void loadLogs(true);
        } else if (activeTab === "jobs" && jobsPage === 1) {
          void loadJobRuns(true);
        }
      }, 400);
    });
    return () => {
      unsubscribe();
      if (debounceTimer !== null) {
        window.clearTimeout(debounceTimer);
      }
    };
  }, [accessToken, isLiveSync, activeTab, page, jobsPage, loadLogs, loadJobRuns, subscribeLogUpdates]);

  // Lightweight fallback poll (paused on hidden tabs or when paused by user)
  React.useEffect(() => {
    if (!accessToken || !isLiveSync) return;
    const interval = window.setInterval(() => {
      if (activeTab === "events" && page === 1) {
        void loadLogs(true);
      } else if (activeTab === "jobs" && jobsPage === 1) {
        void loadJobRuns(true);
      }
    }, 15000);
    return () => window.clearInterval(interval);
  }, [accessToken, isLiveSync, activeTab, page, jobsPage, loadLogs, loadJobRuns]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const jobsTotalPages = Math.max(1, Math.ceil(jobsTotal / pageSize));

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary px-4 sm:px-5 py-4 space-y-4 w-full">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-lg sm:text-xl font-bold font-display text-primary tracking-tight">
            Nhật ký & Theo dõi công việc
          </h2>
          <div className="flex items-center gap-1 bg-surface border border-subtle rounded-xl p-1">
            <button
              type="button"
              onClick={() => setActiveTab("jobs")}
              className={
                activeTab === "jobs"
                  ? "px-3 py-1 rounded-lg text-xs font-semibold bg-accent text-white shadow-sm cursor-pointer"
                  : "px-3 py-1 rounded-lg text-xs font-medium text-secondary hover:text-primary cursor-pointer"
              }
            >
              Theo dõi công việc
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("events")}
              className={
                activeTab === "events"
                  ? "px-3 py-1 rounded-lg text-xs font-semibold bg-accent text-white shadow-sm cursor-pointer"
                  : "px-3 py-1 rounded-lg text-xs font-medium text-secondary hover:text-primary cursor-pointer"
              }
            >
              Nhật ký sự kiện
            </button>
          </div>
          <span
            className={`${BADGE_BASE} ${
              isLiveSync
                ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                : "bg-canvas text-secondary border-subtle"
            }`}
          >
            {isLiveSync ? "Trực tiếp" : "Đã tạm dừng"}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setIsLiveSync((prev) => !prev)}
            className={BTN_SECONDARY}
          >
            {isLiveSync ? "Tạm dừng cập nhật" : "Tiếp tục trực tiếp"}
          </button>
          <button
            type="button"
            onClick={() =>
              void (activeTab === "jobs" ? loadJobRuns(false) : loadLogs(false))
            }
            className={BTN_SECONDARY}
          >
            Làm mới
          </button>
        </div>
      </header>

      {activeTab === "jobs" ? (
        <section className="bg-surface border border-subtle rounded-2xl shadow-card overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-subtle flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              {JOB_STATUS_TABS.map((tab) => {
                const active = jobStatusFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => {
                      setJobStatusFilter(tab.id);
                      setJobsPage(1);
                    }}
                    className={active ? FILTER_PILL_ACTIVE : FILTER_PILL_INACTIVE}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
              <input
                type="search"
                aria-label="Tìm công việc"
                value={jobsSearchInput}
                onChange={(e) => setJobsSearchInput(e.target.value)}
                placeholder="Tìm theo tên video, email, tên máy..."
                className={`${TOOLBAR_CONTROL} flex-1 sm:w-72 placeholder:text-muted`}
              />
            </div>
          </div>

          <div className="w-full overflow-x-auto">
            <table className="w-full min-w-[960px] table-fixed border-collapse text-left text-xs">
              <colgroup>
                <col className="w-[140px]" />
                <col className="w-[220px]" />
                <col className="w-[170px]" />
                <col className="w-[120px]" />
                <col className="w-[115px]" />
                <col className="w-[115px]" />
                <col className="w-[105px]" />
                <col className="w-[85px]" />
                <col className="w-[85px]" />
              </colgroup>
              <thead>
                <tr className="bg-canvas/70 border-b border-subtle text-muted font-semibold">
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Bắt đầu
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Video
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Người thực hiện
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Máy xử lý
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Thị trường
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Giai đoạn
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Trạng thái
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                    Thời lượng
                  </th>
                  <th scope="col" className="py-2.5 px-3 whitespace-nowrap text-right">
                    Chi phí
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-subtle">
                {isJobsLoading && jobRuns.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="py-8 text-center text-secondary">
                      Đang tải lịch sử công việc...
                    </td>
                  </tr>
                ) : jobRuns.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="py-8 text-center text-secondary">
                      Chưa ghi nhận công việc xử lý nào.
                    </td>
                  </tr>
                ) : (
                  jobRuns.map((job) => {
                    const badge =
                      JOB_STATUS_BADGE[job.status] || JOB_STATUS_BADGE.running;
                    const isExpanded = expandedJobId === job.id;
                    return (
                      <React.Fragment key={job.id}>
                        <tr
                          onClick={() =>
                            setExpandedJobId((prev) =>
                              prev === job.id ? null : job.id
                            )
                          }
                          className={`cursor-pointer transition-colors ${
                            isExpanded
                              ? "bg-accent/[0.05]"
                              : "hover:bg-canvas/50"
                          }`}
                        >
                          <td
                            className="py-2.5 px-3 whitespace-nowrap font-mono text-secondary truncate"
                            title={formatFullTime(job.startedAt)}
                          >
                            {formatTime(job.startedAt)}
                          </td>
                          <td
                            className="py-2.5 px-3 truncate text-primary font-medium"
                            title={job.videoName}
                          >
                            {job.videoName}
                          </td>
                          <td
                            className="py-2.5 px-3 truncate text-secondary"
                            title={job.actorEmail || undefined}
                          >
                            {job.actorEmail || "—"}
                          </td>
                          <td
                            className="py-2.5 px-3 truncate font-mono text-secondary"
                            title={job.machineName || undefined}
                          >
                            {job.machineName || "—"}
                          </td>
                          <td className="py-2.5 px-3 truncate text-primary">
                            {job.marketCodes.length > 0
                              ? job.marketCodes.join(", ")
                              : "—"}
                          </td>
                          <td className="py-2.5 px-3 truncate text-primary">
                            {formatStageLabel(job.currentStage)}
                            {job.status === "running"
                              ? ` (${job.progressPct}%)`
                              : ""}
                          </td>
                          <td className="py-2.5 px-3 whitespace-nowrap">
                            <span
                              className={`inline-flex px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badge.cls}`}
                            >
                              {badge.label}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 whitespace-nowrap font-mono text-secondary">
                            {formatDurationSec(job.elapsedSec)}
                          </td>
                          <td className="py-2.5 px-3 whitespace-nowrap font-mono text-right text-primary">
                            {formatUsdCost(job.costUsd)}
                          </td>
                        </tr>
                        {isExpanded && (
                          <tr className="bg-canvas/70">
                            <td colSpan={9} className="p-0">
                              <div className="px-5 py-4 border-t border-subtle space-y-3 text-xs">
                                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                                  <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                    <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                      Thư mục lưu trên máy
                                    </p>
                                    <p className="text-primary font-mono break-all">
                                      {job.folderName || "—"}
                                    </p>
                                  </div>
                                  <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                    <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                      Thời lượng video
                                    </p>
                                    <p className="text-primary font-mono">
                                      {formatDurationSec(job.durationSec)}
                                    </p>
                                  </div>
                                  <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                    <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                      Bắt đầu / Hoàn tất
                                    </p>
                                    <p className="text-primary font-mono">
                                      {formatFullTime(job.startedAt)} /{" "}
                                      {formatFullTime(job.finishedAt)}
                                    </p>
                                  </div>
                                  <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                    <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                      Các bước đã chọn
                                    </p>
                                    <p className="text-primary font-medium">
                                      {job.pipelineSteps.length > 0
                                        ? job.pipelineSteps
                                            .map((s) => formatStageLabel(s))
                                            .join(" -> ")
                                        : "—"}
                                    </p>
                                  </div>
                                </div>
                                {job.errorMessage && (
                                  <div className="space-y-1">
                                    <p className="text-[10px] font-bold uppercase tracking-wider text-red-700">
                                      Chi tiết lỗi
                                    </p>
                                    <p className="p-3 rounded-xl bg-red-50/70 border border-red-200 text-red-900 whitespace-pre-wrap break-words">
                                      {job.errorMessage}
                                    </p>
                                  </div>
                                )}
                              </div>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="px-4 py-2.5 border-t border-subtle bg-canvas/50 flex items-center justify-between text-xs text-secondary">
            <span>Tổng {jobsTotal} công việc</span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={jobsPage <= 1}
                onClick={() => setJobsPage(jobsPage - 1)}
                className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer"
              >
                Trước
              </button>
              <span className="px-2 font-mono text-primary">
                {jobsPage} / {jobsTotalPages}
              </span>
              <button
                type="button"
                disabled={jobsPage >= jobsTotalPages}
                onClick={() => setJobsPage(jobsPage + 1)}
                className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer"
              >
                Sau
              </button>
            </div>
          </div>
        </section>
      ) : (
      <section className="bg-surface border border-subtle rounded-2xl shadow-card overflow-hidden flex flex-col">
        <div className="px-4 py-3 border-b border-subtle flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {LEVEL_TABS.map((tab) => {
              const active = levelFilter === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    setLevelFilter(tab.id);
                    setPage(1);
                  }}
                  className={active ? FILTER_PILL_ACTIVE : FILTER_PILL_INACTIVE}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
            <select
              aria-label="Lọc theo bước xử lý"
              value={stepFilter}
              onChange={(e) => {
                setStepFilter(e.target.value as LogStepFilter);
                setPage(1);
              }}
              className={TOOLBAR_CONTROL}
            >
              {STEP_FILTER_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
            <input
              type="search"
              aria-label="Tìm trong nhật ký"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Tìm theo nội dung, người dùng, video..."
              className={`${TOOLBAR_CONTROL} flex-1 sm:w-64 placeholder:text-muted`}
            />
          </div>
        </div>

        <div className="w-full overflow-x-auto">
          <table className="w-full min-w-[920px] table-fixed border-collapse text-left text-xs">
            <colgroup>
              <col className="w-[40px]" />
              <col className="w-[150px]" />
              <col className="w-[180px]" />
              <col className="w-[105px]" />
              <col className="w-[200px]" />
              <col />
            </colgroup>
            <thead>
              <tr className="bg-canvas/70 border-b border-subtle text-muted font-semibold">
                <th scope="col" className="py-2.5 px-2 text-center">
                  <span className="sr-only">Chi tiết</span>
                </th>
                <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                  Thời gian
                </th>
                <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                  Người dùng
                </th>
                <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                  Mức độ
                </th>
                <th scope="col" className="py-2.5 px-3 whitespace-nowrap">
                  Video
                </th>
                <th scope="col" className="py-2.5 px-3">
                  Nội dung
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {isLoading && logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-secondary">
                    Đang tải nhật ký hoạt động...
                  </td>
                </tr>
              ) : logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-secondary">
                    Chưa ghi nhận hoạt động xử lý nào.
                  </td>
                </tr>
              ) : (
                logs.map((entry) => {
                  const badge = LEVEL_BADGE[entry.level] || LEVEL_BADGE.info;
                  const isExpanded = expandedId === entry.id;
                  const detailId = `log-detail-${entry.id}`;
                  const actorShort = getActorDisplay(entry);
                  const actorFull = getActorFullDisplay(entry);
                  const hasMetadata =
                    entry.metadata !== null &&
                    entry.metadata !== undefined &&
                    Object.keys(entry.metadata).length > 0;

                  return (
                    <React.Fragment key={entry.id}>
                      <tr
                        onClick={() => toggleExpand(entry.id)}
                        className={`cursor-pointer transition-colors ${
                          isExpanded ? "bg-accent/[0.05]" : "hover:bg-canvas/50"
                        }`}
                      >
                        <td className="py-2 px-2 text-center">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            aria-controls={detailId}
                            aria-label={
                              isExpanded
                                ? "Thu gọn chi tiết nhật ký"
                                : "Mở rộng chi tiết nhật ký"
                            }
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleExpand(entry.id);
                            }}
                            className="inline-flex items-center justify-center w-6 h-6 rounded-md text-muted hover:text-primary hover:bg-canvas"
                          >
                            <svg
                              aria-hidden="true"
                              className={`w-3.5 h-3.5 transition-transform ${
                                isExpanded ? "rotate-90 text-accent" : ""
                              }`}
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            >
                              <polyline points="9 18 15 12 9 6" />
                            </svg>
                          </button>
                        </td>
                        <td
                          className="py-2 px-3 whitespace-nowrap font-mono text-secondary truncate"
                          title={formatFullTime(entry.createdAt)}
                        >
                          {formatTime(entry.createdAt)}
                        </td>
                        <td
                          className="py-2 px-3 truncate text-primary"
                          title={actorFull}
                        >
                          {actorShort}
                        </td>
                        <td className="py-2 px-3 whitespace-nowrap">
                          <span
                            className={`inline-flex px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badge.cls}`}
                          >
                            {badge.label}
                          </span>
                        </td>
                        <td
                          className="py-2 px-3 truncate text-primary font-medium"
                          title={entry.videoTitle || undefined}
                        >
                          {entry.videoTitle || "—"}
                        </td>
                        <td
                          className="py-2 px-3 truncate text-primary"
                          title={entry.message}
                        >
                          {entry.message}
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr className="bg-canvas/70">
                          <td colSpan={6} className="p-0">
                            <div
                              id={detailId}
                              className="px-5 py-4 border-t border-subtle space-y-3 text-xs"
                            >
                              <div className="space-y-1">
                                <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                  Nội dung đầy đủ
                                </p>
                                <p className="text-primary whitespace-pre-wrap break-words leading-relaxed bg-surface border border-subtle rounded-xl p-3">
                                  {entry.message}
                                </p>
                              </div>

                              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                                <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                    Người gửi yêu cầu
                                  </p>
                                  <p className="text-primary font-medium break-all">
                                    {actorFull}
                                  </p>
                                </div>
                                <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                    Thời gian chi tiết
                                  </p>
                                  <p className="text-primary font-mono">
                                    {formatFullTime(entry.createdAt)}
                                  </p>
                                </div>
                                <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                    Loại sự kiện
                                  </p>
                                  <p className="text-primary font-medium break-words">
                                    {getEventTypeLabel(entry.eventType)}
                                  </p>
                                </div>
                                <div className="p-2.5 rounded-xl bg-surface border border-subtle space-y-0.5">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                    Video liên quan
                                  </p>
                                  <p className="text-primary break-words">
                                    {entry.videoTitle || "—"}
                                  </p>
                                </div>
                              </div>

                              {hasMetadata && (
                                <div className="space-y-1">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                                    Dữ liệu bổ sung
                                  </p>
                                  <pre className="p-3 rounded-xl bg-surface border border-subtle font-mono text-[11px] text-secondary overflow-x-auto whitespace-pre-wrap break-all">
                                    {JSON.stringify(entry.metadata, null, 2)}
                                  </pre>
                                </div>
                              )}
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="px-4 py-2.5 border-t border-subtle bg-canvas/50 flex items-center justify-between text-xs text-secondary">
          <span>Tổng {total} sự kiện</span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
              className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer"
            >
              Trước
            </button>
            <span className="px-2 font-mono text-primary">
              {page} / {totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage(page + 1)}
              className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer"
            >
              Sau
            </button>
          </div>
        </div>
      </section>
      )}

      <ToastFeedback toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
