import { formatCompactCount, formatUsd } from "./helpers.ts";
import { UsageDailyTables } from "./UsageDailyTables.tsx";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type UsageCostSectionProps = Pick<MarketsWorkspaceViewModel, "globalConfig" | "dailyUsage" | "usageDays" | "setUsageDays" | "isLoadingUsage" | "isUsageTableOpen" | "setIsUsageTableOpen" | "loadDailyUsage" | "activeModelName" | "sharedProviderLabel" | "isEffectiveTtsPaid" | "effectiveTtsModel" | "effectiveTtsInputCost" | "effectiveTtsOutputCost">;

export function UsageCostSection({
  globalConfig,
  dailyUsage,
  usageDays,
  setUsageDays,
  isLoadingUsage,
  isUsageTableOpen,
  setIsUsageTableOpen,
  loadDailyUsage,
  activeModelName,
  sharedProviderLabel,
  isEffectiveTtsPaid,
  effectiveTtsModel,
  effectiveTtsInputCost,
  effectiveTtsOutputCost,
}: UsageCostSectionProps) {
  return (
    <section className="bg-surface border border-subtle rounded-2xl p-4 sm:p-5 shadow-card space-y-4">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <h3 className="text-sm sm:text-base font-bold text-primary">
          Chi phí API theo ngày &amp; Model dịch thuật
        </h3>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Khoảng thời gian thống kê chi phí"
            value={usageDays}
            onChange={(e) => setUsageDays(Number(e.target.value))}
            className="px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-xs font-semibold text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          >
            <option value={7}>7 ngày gần nhất</option>
            <option value={14}>14 ngày gần nhất</option>
            <option value={30}>30 ngày gần nhất</option>
          </select>
          <button
            type="button"
            onClick={() => void loadDailyUsage(usageDays)}
            disabled={isLoadingUsage}
            className="px-3 py-1.5 rounded-xl border border-subtle bg-canvas hover:bg-surface text-xs font-semibold text-secondary hover:text-primary transition-colors disabled:opacity-60"
          >
            {isLoadingUsage ? "Đang tải..." : "Làm mới"}
          </button>
          <button
            type="button"
            onClick={() => setIsUsageTableOpen((prev) => !prev)}
            className="px-3 py-1.5 rounded-xl border border-subtle bg-canvas hover:bg-surface text-xs font-semibold text-secondary hover:text-primary transition-colors"
          >
            {isUsageTableOpen ? "Thu gọn bảng" : "Xem bảng theo ngày"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-1">
          <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
            Chuỗi dịch thuật
          </p>
          <p
            className="text-xs sm:text-sm font-mono font-bold text-primary truncate"
            title={activeModelName}
          >
            {activeModelName}
          </p>
          <p className="text-[11px] text-secondary truncate">
            {(globalConfig?.translationProviderChain ?? ["anthropic"])
              .map((id) => {
                const info = globalConfig?.translationProviders?.find(
                  (p) => p.id === id
                );
                return info?.label ?? id;
              })
              .join(" -> ")}
          </p>
        </div>

        <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-1">
          <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
            Nhà cung cấp TTS dùng chung
          </p>
          <p className="text-xs sm:text-sm font-bold text-primary truncate">
            {sharedProviderLabel}
          </p>
          {isEffectiveTtsPaid && (
            <p
              className="text-[11px] font-mono text-secondary truncate"
              title={effectiveTtsModel}
            >
              {effectiveTtsModel} · In ${effectiveTtsInputCost}/1M · Audio ${effectiveTtsOutputCost}/1M
            </p>
          )}
        </div>

        <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-1">
          <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
            Chi phí hôm nay
          </p>
          <p className="text-base sm:text-lg font-mono font-bold text-primary">
            {formatUsd(dailyUsage?.todayCostUsd ?? 0)}
          </p>
          <p className="text-[11px] text-secondary">
            {dailyUsage?.days?.[0]
              ? `${formatCompactCount(dailyUsage.days[0].requestCount)} lượt gọi API`
              : "Chưa có lượt gọi hôm nay"}
          </p>
        </div>

        <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-1">
          <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
            Tổng chi phí ({usageDays} ngày)
          </p>
          <p className="text-base sm:text-lg font-mono font-bold text-accent">
            {formatUsd(dailyUsage?.periodTotalCostUsd ?? 0)}
          </p>
        </div>
      </div>

      {isUsageTableOpen && dailyUsage && (
        <UsageDailyTables
          dailyUsage={dailyUsage}
          usageDays={usageDays}
          sharedProviderLabel={sharedProviderLabel}
          isEffectiveTtsPaid={isEffectiveTtsPaid}
          effectiveTtsModel={effectiveTtsModel}
        />
      )}
    </section>
  );
}
