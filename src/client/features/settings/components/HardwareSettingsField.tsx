import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { requestAuthorizedJson } from "../../../services/httpClient.ts";

export type HardwareMode = "max" | "balanced" | "light";
type ProcessPriority = "normal" | "below_normal" | "idle";

export interface HardwareEffectiveLimits {
  maxConcurrentMediaJobs: number;
  ffmpegThreads: number;
  whisperCpuThreads: number;
  asrChunkConcurrency: number;
  diarizationThreads: number;
  processPriority: ProcessPriority;
  gpuRestPercent: number;
  omnivoiceBatchSize: number;
  gpuBatchesInFlight: number;
}

export interface HardwareSettingsData {
  mode: HardwareMode;
  cpuCores: number;
  ramGiB: number;
  effectiveLimits: HardwareEffectiveLimits;
}

const HARDWARE_PATH = "/api/v1/auth/me/hardware";

export const HARDWARE_MODE_META: Record<
  HardwareMode,
  {
    label: string;
    shortDescription: string;
    badgeClass: string;
  }
> = {
  max: {
    label: "Tối đa",
    shortDescription:
      "Dùng toàn bộ CPU và card đồ họa để xử lý nhanh nhất khi không ngồi máy.",
    badgeClass: "bg-amber-50 text-amber-800 border-amber-200",
  },
  balanced: {
    label: "Cân bằng",
    shortDescription:
      "Dùng khoảng một nửa CPU và cho card đồ họa nghỉ xen kẽ để vừa xử lý vừa dùng máy.",
    badgeClass: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  light: {
    label: "Nhẹ",
    shortDescription:
      "Chạy từng việc, ít luồng, card đồ họa nghỉ một nửa thời gian. Máy nhẹ nhưng xử lý chậm hơn.",
    badgeClass: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
};

const MODE_ORDER: HardwareMode[] = ["max", "balanced", "light"];

function getPriorityLabel(priority: ProcessPriority): string {
  if (priority === "normal") return "Bình thường";
  if (priority === "below_normal") return "Dưới bình thường";
  return "Nền (ưu tiên thấp nhất)";
}

export function HardwareSettingsField({
  onModeLoaded,
}: {
  onModeLoaded?: (mode: HardwareMode) => void;
}) {
  const { getAccessToken, showToast } = useAuth();
  const [data, setData] = React.useState<HardwareSettingsData | null>(null);
  const [savingMode, setSavingMode] = React.useState<HardwareMode | null>(null);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoadFailed(false);
      try {
        const token = await getAccessToken();
        if (!token) throw new Error();
        const result = await requestAuthorizedJson<HardwareSettingsData>(
          HARDWARE_PATH,
          token,
          { signal: controller.signal }
        );
        if (!controller.signal.aborted) {
          setData(result);
          onModeLoaded?.(result.mode);
        }
      } catch {
        if (!controller.signal.aborted) setLoadFailed(true);
      }
    }
    void load();
    return () => controller.abort();
  }, [getAccessToken, attempt, onModeLoaded]);

  async function selectMode(nextMode: HardwareMode) {
    if (savingMode || data?.mode === nextMode) return;
    setSavingMode(nextMode);
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      const updated = await requestAuthorizedJson<HardwareSettingsData>(
        HARDWARE_PATH,
        token,
        {
          method: "PUT",
          body: JSON.stringify({ mode: nextMode }),
        }
      );
      setData(updated);
      onModeLoaded?.(updated.mode);
      showToast(
        `Đã chuyển giới hạn phần cứng sang chế độ ${HARDWARE_MODE_META[updated.mode].label}.`,
        "success"
      );
    } catch {
      showToast(
        "Không thể cập nhật chế độ giới hạn phần cứng. Vui lòng thử lại.",
        "error"
      );
    } finally {
      setSavingMode(null);
    }
  }

  return (
    <section className="bg-surface border border-subtle rounded-2xl p-5 sm:p-6 shadow-card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-bold text-primary">
            Chế độ sử dụng phần cứng
          </h4>
          <p className="text-xs text-secondary">Chỉ áp dụng cho máy này.</p>
        </div>
        {data && (
          <span className="text-[11px] font-mono text-secondary bg-canvas border border-subtle rounded-lg px-2.5 py-1">
            {data.cpuCores} luồng CPU
            {data.ramGiB > 0 ? ` · ${data.ramGiB} GB RAM` : ""}
          </span>
        )}
      </div>

      {loadFailed ? (
        <div className="flex items-center justify-between gap-3 p-3 rounded-xl bg-canvas border border-subtle text-xs">
          <span className="text-secondary">
            Chưa tải được cấu hình giới hạn phần cứng.
          </span>
          <button
            type="button"
            onClick={() => setAttempt((prev) => prev + 1)}
            className="font-semibold text-accent hover:underline"
          >
            Thử tải lại
          </button>
        </div>
      ) : (
        <>
          <div
            role="radiogroup"
            aria-label="Chế độ giới hạn phần cứng"
            className="grid grid-cols-1 sm:grid-cols-3 gap-3"
          >
            {MODE_ORDER.map((mode) => {
              const meta = HARDWARE_MODE_META[mode];
              const isSelected = data?.mode === mode;
              const isBusy = savingMode === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  disabled={!data || Boolean(savingMode)}
                  onClick={() => void selectMode(mode)}
                  className={`text-left p-3.5 rounded-xl border transition-all space-y-1.5 disabled:opacity-60 ${
                    isSelected
                      ? "border-accent bg-accent/5 ring-1 ring-accent"
                      : "border-subtle bg-canvas hover:border-primary/30"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-bold text-primary">
                      {meta.label}
                    </span>
                    <span
                      className={`w-4 h-4 rounded-full border flex items-center justify-center shrink-0 ${
                        isSelected
                          ? "border-accent bg-accent"
                          : "border-subtle bg-surface"
                      }`}
                    >
                      {isSelected && (
                        <span className="w-1.5 h-1.5 rounded-full bg-white" />
                      )}
                    </span>
                  </div>
                  <p className="text-xs text-secondary leading-relaxed">
                    {isBusy ? "Đang áp dụng..." : meta.shortDescription}
                  </p>
                </button>
              );
            })}
          </div>

          {data && (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 pt-1 text-xs">
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Tác vụ đồng thời
                </span>
                <span className="font-mono font-bold text-primary">
                  {data.effectiveLimits.maxConcurrentMediaJobs} tác vụ
                </span>
              </div>
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Luồng xử lý âm thanh
                </span>
                <span className="font-mono font-bold text-primary">
                  {data.effectiveLimits.ffmpegThreads === 0
                    ? "Tất cả luồng"
                    : `${data.effectiveLimits.ffmpegThreads} luồng`}
                </span>
              </div>
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Luồng nhận dạng lời
                </span>
                <span className="font-mono font-bold text-primary">
                  {data.effectiveLimits.whisperCpuThreads} luồng
                </span>
              </div>
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Mức ưu tiên tiến trình
                </span>
                <span className="font-semibold text-primary">
                  {getPriorityLabel(data.effectiveLimits.processPriority)}
                </span>
              </div>
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Card đồ họa nghỉ
                </span>
                <span className="font-mono font-bold text-primary">
                  {data.effectiveLimits.gpuRestPercent === 0
                    ? "Không nghỉ"
                    : `${data.effectiveLimits.gpuRestPercent}% thời gian`}
                </span>
              </div>
              <div className="p-2.5 rounded-xl bg-canvas border border-subtle">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted block">
                  Cỡ lô tạo giọng
                </span>
                <span className="font-mono font-bold text-primary">
                  {data.effectiveLimits.omnivoiceBatchSize} câu
                </span>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
