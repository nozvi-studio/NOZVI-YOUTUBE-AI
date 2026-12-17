import React from "react";
import { useAuth } from "../../contexts/AuthContext.tsx";
import { useTransVoiceActions } from "../../contexts/TransVoiceUploadContext.tsx";
import type {
  MonitoringActiveJob,
  TransvoiceMonitoringResponse,
} from "../../types/transvoice.ts";
import { fetchTransvoiceMonitoring } from "../../services/transVoiceApi.ts";
import {
  SETTINGS_CHANGED_EVENT,
  getMonitoringIntervalMs,
} from "../../utils/userSettings.ts";

function formatBytesCompact(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx >= 2 ? 1 : 0)} ${units[idx]}`;
}

function formatSpeed(bps: number): string {
  if (!bps || bps <= 0) return "0 MB/s";
  if (bps >= 1024 * 1024) {
    return `${(bps / (1024 * 1024)).toFixed(1)} MB/s`;
  }
  return `${Math.max(1, Math.round(bps / 1024))} KB/s`;
}

function formatEta(seconds: number | null): string {
  if (seconds === null || seconds <= 0) return "";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `còn ${h}g ${m}p`;
  if (m > 0) return `còn ${m}p ${s}s`;
  return `còn ${s}s`;
}

function getUsageBarColor(percent: number): string {
  if (percent >= 85) return "bg-red-500";
  if (percent >= 65) return "bg-amber-500";
  return "bg-accent";
}

function getStepBadge(step: MonitoringActiveJob["step"]): {
  label: string;
  cls: string;
} {
  switch (step) {
    case "translate":
      return {
        label: "Dịch",
        cls: "bg-sky-50 text-sky-700 border-sky-200",
      };
    case "tts":
      return {
        label: "TTS",
        cls: "bg-violet-50 text-violet-700 border-violet-200",
      };
    case "render":
      return {
        label: "Render",
        cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
      };
    default:
      return {
        label: "SRT",
        cls: "bg-selected text-accent border-indigo-200",
      };
  }
}

export function GlobalMonitoringBar() {
  const { session, isProfileVerified, activeWorkspace, setActiveWorkspace } =
    useAuth();
  const { subscribeMonitoringSignals } = useTransVoiceActions();
  // No protected request before the profile is verified.
  const accessToken = isProfileVerified ? session?.accessToken || null : null;

  const [isExpanded, setIsExpanded] = React.useState(false);
  const [data, setData] = React.useState<TransvoiceMonitoringResponse | null>(
    null
  );
  const [isOffline, setIsOffline] = React.useState(false);
  const [intervalMs, setIntervalMs] = React.useState<number>(
    getMonitoringIntervalMs
  );

  React.useEffect(() => {
    if (typeof window === "undefined") return;
    const handleSettingsChanged = () => {
      setIntervalMs(getMonitoringIntervalMs());
    };
    window.addEventListener(SETTINGS_CHANGED_EVENT, handleSettingsChanged);
    window.addEventListener("storage", handleSettingsChanged);
    return () => {
      window.removeEventListener(SETTINGS_CHANGED_EVENT, handleSettingsChanged);
      window.removeEventListener("storage", handleSettingsChanged);
    };
  }, []);

  const loadMonitoring = React.useCallback(async () => {
    if (!accessToken) return;
    if (typeof document !== "undefined" && document.hidden) return;
    try {
      const res = await fetchTransvoiceMonitoring(accessToken);
      setData(res);
      setIsOffline(false);
    } catch {
      setIsOffline(true);
    }
  }, [accessToken]);

  React.useEffect(() => {
    if (!accessToken) return;
    void loadMonitoring();
    const timer = window.setInterval(() => {
      void loadMonitoring();
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [accessToken, intervalMs, loadMonitoring]);

  // Realtime debounced refresh triggered by SSE task/narration/render events
  React.useEffect(() => {
    if (!accessToken) return;
    let debounceTimer: number | null = null;
    const unsubscribe = subscribeMonitoringSignals(() => {
      if (debounceTimer !== null) return;
      debounceTimer = window.setTimeout(() => {
        debounceTimer = null;
        void loadMonitoring();
      }, 700);
    });
    return () => {
      unsubscribe();
      if (debounceTimer !== null) {
        window.clearTimeout(debounceTimer);
      }
    };
  }, [accessToken, loadMonitoring, subscribeMonitoringSignals]);

  if (!accessToken) return null;

  const res = data?.resources;
  const summary = data?.summary;
  const activeJobs = data?.activeJobs || [];
  const totalNetSpeed =
    (summary?.totalDownloadSpeedBps || 0) + (summary?.totalUploadSpeedBps || 0);
  const visibleActiveCount = summary?.activeCount || 0;
  const systemActiveCount = summary?.systemActiveCount ?? visibleActiveCount;
  const otherUsersActiveCount = Math.max(
    0,
    systemActiveCount - visibleActiveCount
  );
  const hasActiveJobs = systemActiveCount > 0;
  const srtActiveCount =
    (summary?.downloadingCount || 0) +
    (summary?.uploadingCount || 0) +
    (summary?.extractingCount || 0) +
    (summary?.queuedCount || 0);
  const translateActiveCount = summary?.translatingCount || 0;
  const ttsActiveCount = summary?.ttsCount || 0;
  const renderActiveCount = summary?.renderingCount || 0;

  return (
    <div className="fixed bottom-4 right-4 z-40 flex flex-col items-end gap-2">
      {isExpanded && (
        <section
          aria-label="Bảng giám sát tài nguyên và tốc độ xử lý"
          className="w-[360px] sm:w-[400px] max-h-[75vh] overflow-y-auto bg-surface border border-subtle rounded-2xl shadow-card p-4 space-y-3.5 text-xs"
        >
          {/* Header */}
          <div className="flex items-center justify-between gap-2 border-b border-subtle pb-2.5">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  isOffline
                    ? "bg-rose-500"
                    : hasActiveJobs
                    ? "bg-accent animate-pulse"
                    : "bg-emerald-500"
                }`}
              />
              <h3 className="font-display font-bold text-sm text-primary truncate">
                Giám sát hệ thống
              </h3>
              {summary?.workerProcesses ? (
                <span className="px-1.5 py-0.5 rounded-md bg-canvas border border-subtle font-mono text-[10px] font-semibold text-secondary shrink-0">
                  {summary.workerProcesses} worker
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              {activeWorkspace !== "transvoice" && (
                <button
                  type="button"
                  onClick={() => setActiveWorkspace("transvoice")}
                  className="text-[11px] font-semibold text-accent hover:underline cursor-pointer"
                >
                  Mở TransVoice
                </button>
              )}
              <button
                type="button"
                aria-label="Thu gọn bảng giám sát"
                onClick={() => setIsExpanded(false)}
                className="p-1 rounded-md text-muted hover:text-primary hover:bg-canvas cursor-pointer"
              >
                <svg
                  className="w-4 h-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M19 9l-7 7-7-7"
                  />
                </svg>
              </button>
            </div>
          </div>

          {isOffline && (
            <div className="px-3 py-2 rounded-xl bg-rose-50 border border-rose-200 text-[11px] font-medium text-rose-700">
              Mất kết nối tới máy chủ giám sát. Đang tự động thử lại...
            </div>
          )}

          {/* Host Resources */}
          <div className="space-y-2">
            <div className="space-y-1">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-secondary">
                  CPU ({res?.cpuCores ?? "—"} luồng)
                </span>
                <span className="font-mono font-semibold text-primary tabular-nums">
                  {res ? `${res.cpuPercent.toFixed(1)}%` : "—"}
                </span>
              </div>
              <div className="h-1.5 w-full bg-canvas rounded-full overflow-hidden border border-subtle">
                <div
                  className={`h-full transition-all ${getUsageBarColor(
                    res?.cpuPercent || 0
                  )}`}
                  style={{
                    width: `${Math.min(100, Math.max(2, res?.cpuPercent || 0))}%`,
                  }}
                />
              </div>
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-secondary">RAM</span>
                <span className="font-mono font-semibold text-primary tabular-nums">
                  {res && res.ramTotalBytes > 0
                    ? `${formatBytesCompact(res.ramUsedBytes)} / ${formatBytesCompact(
                        res.ramTotalBytes
                      )} (${res.ramPercent.toFixed(0)}%)`
                    : "—"}
                </span>
              </div>
              <div className="h-1.5 w-full bg-canvas rounded-full overflow-hidden border border-subtle">
                <div
                  className={`h-full transition-all ${getUsageBarColor(
                    res?.ramPercent || 0
                  )}`}
                  style={{
                    width: `${Math.min(100, Math.max(2, res?.ramPercent || 0))}%`,
                  }}
                />
              </div>
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-secondary">
                  Ổ đĩa (Video: {formatBytesCompact(res?.workspaceBytes || 0)})
                </span>
                <span className="font-mono font-semibold text-primary tabular-nums">
                  {res && res.diskTotalBytes > 0
                    ? `Trống ${formatBytesCompact(
                        res.diskFreeBytes
                      )} (${res.diskPercent.toFixed(0)}%)`
                    : "—"}
                </span>
              </div>
              <div className="h-1.5 w-full bg-canvas rounded-full overflow-hidden border border-subtle">
                <div
                  className={`h-full transition-all ${getUsageBarColor(
                    res?.diskPercent || 0
                  )}`}
                  style={{
                    width: `${Math.min(100, Math.max(2, res?.diskPercent || 0))}%`,
                  }}
                />
              </div>
            </div>
          </div>

          {/* 4-Step Pipeline Active Summary */}
          <div className="grid grid-cols-4 gap-1.5 pt-1">
            {[
              { label: "SRT", count: srtActiveCount },
              { label: "Dịch", count: translateActiveCount },
              { label: "TTS", count: ttsActiveCount },
              { label: "Render", count: renderActiveCount },
            ].map((item) => (
              <div
                key={item.label}
                className="p-2 rounded-xl bg-canvas border border-subtle text-center"
              >
                <p className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                  {item.label}
                </p>
                <p
                  className={`font-mono text-sm font-bold tabular-nums ${
                    item.count > 0 ? "text-accent" : "text-primary"
                  }`}
                >
                  {item.count}
                </p>
              </div>
            ))}
          </div>

          {/* Active Jobs */}
          <div className="space-y-2 pt-1 border-t border-subtle">
            <div className="flex items-center justify-between">
              <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                Tiến trình đang chạy ({activeJobs.length})
              </p>
              <button
                type="button"
                onClick={() => void loadMonitoring()}
                className="text-[11px] font-medium text-secondary hover:text-primary cursor-pointer"
              >
                Làm mới
              </button>
            </div>

            {otherUsersActiveCount > 0 && (
              <div className="px-2.5 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-[11px] text-amber-900">
                Hệ thống đang xử lý thêm {otherUsersActiveCount} tiến trình của người dùng khác.
              </div>
            )}

            {activeJobs.length === 0 ? (
              <p className="text-[11px] text-secondary py-2 text-center bg-canvas rounded-xl border border-subtle">
                Không có tiến trình nào đang chạy.
              </p>
            ) : (
              <ul className="space-y-2 max-h-56 overflow-y-auto pr-0.5">
                {activeJobs.map((job) => {
                  const etaLabel = formatEta(job.etaSeconds);
                  const stageText = job.srtStageLabel || "Đang xử lý...";
                  const stepBadge = getStepBadge(job.step);
                  const actorLabel =
                    job.actorName?.trim() || job.actorEmail?.trim() || null;
                  const headerMetric =
                    job.phase === "downloading" || job.phase === "uploading"
                      ? formatSpeed(job.speedBps)
                      : job.phase === "extracting" && job.srtAvgSecPerChunk > 0
                      ? `${job.srtAvgSecPerChunk.toFixed(1)}s/đoạn`
                      : `${job.srtProgress}%`;

                  return (
                    <li
                      key={job.id}
                      className="p-2.5 rounded-xl bg-canvas border border-subtle space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span
                            className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold shrink-0 leading-none ${stepBadge.cls}`}
                          >
                            {stepBadge.label}
                          </span>
                          {job.marketCode && (
                            <span className="font-mono text-[10px] font-bold text-primary shrink-0">
                              {job.marketCode}
                            </span>
                          )}
                          <span
                            className="font-semibold text-primary truncate text-[11px]"
                            title={job.title}
                          >
                            {job.title}
                          </span>
                        </div>
                        {headerMetric && (
                          <span className="font-mono text-[11px] font-semibold text-accent shrink-0 tabular-nums">
                            {headerMetric}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center justify-between gap-2 text-[10px] text-secondary">
                        <span className="truncate">
                          {stageText}
                          {actorLabel ? ` · ${actorLabel}` : ""}
                          {(job.phase === "downloading" ||
                            job.phase === "uploading") &&
                          job.totalBytes > 0 &&
                          job.downloadedBytes > 0
                            ? ` · ${formatBytesCompact(
                                job.downloadedBytes
                              )} / ${formatBytesCompact(job.totalBytes)}`
                            : ""}
                        </span>
                        {etaLabel && (
                          <span className="font-mono shrink-0">{etaLabel}</span>
                        )}
                      </div>
                      <div className="h-1.5 w-full bg-surface rounded-full overflow-hidden border border-subtle">
                        <div
                          className="h-full bg-accent transition-all"
                          style={{
                            width: `${Math.min(
                              100,
                              Math.max(4, job.srtProgress)
                            )}%`,
                          }}
                        />
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>
      )}

      {/* Compact Floating Toggle Pill */}
      <button
        type="button"
        onClick={() => setIsExpanded((prev) => !prev)}
        aria-expanded={isExpanded}
        aria-label="Mở giám sát tài nguyên và tiến trình"
        className="flex items-center gap-2.5 px-3.5 py-2 rounded-full bg-surface border border-subtle shadow-card hover:border-accent text-xs font-medium text-primary transition-all cursor-pointer select-none"
      >
        <span
          className={`w-2 h-2 rounded-full shrink-0 ${
            isOffline
              ? "bg-rose-500"
              : hasActiveJobs
              ? "bg-accent animate-pulse"
              : "bg-emerald-500"
          }`}
        />
        <span className="font-mono text-[11px] text-secondary tabular-nums">
          CPU {res ? `${res.cpuPercent.toFixed(0)}%` : "—"}
        </span>
        <span className="text-subtle">|</span>
        <span className="font-mono text-[11px] text-secondary tabular-nums">
          RAM {res ? `${res.ramPercent.toFixed(0)}%` : "—"}
        </span>
        {totalNetSpeed > 0 && (
          <>
            <span className="text-subtle">|</span>
            <span className="font-mono text-[11px] font-semibold text-accent tabular-nums">
              {formatSpeed(totalNetSpeed)}
            </span>
          </>
        )}
        {hasActiveJobs && (
          <>
            <span className="text-subtle">|</span>
            <span className="text-[11px] font-semibold text-primary tabular-nums">
              {systemActiveCount} đang chạy
            </span>
          </>
        )}
        <svg
          className={`w-3.5 h-3.5 text-muted transition-transform ${
            isExpanded ? "rotate-180" : ""
          }`}
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M5 15l7-7 7 7"
          />
        </svg>
      </button>
    </div>
  );
}
