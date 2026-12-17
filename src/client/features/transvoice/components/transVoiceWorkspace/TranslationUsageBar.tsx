import type {
  DailyApiUsageResponse,
  MarketGlobalConfig,
} from "../../../../types/market.ts";
import { BTN_SECONDARY } from "../../../../components/ui/uiTokens.ts";

interface TranslationUsageBarProps {
  dailyUsage: DailyApiUsageResponse | null;
  marketConfig: MarketGlobalConfig | null;
  isLoadingUsage: boolean;
  onRefreshUsage: () => void;
  onOpenMarkets: () => void;
}

export function TranslationUsageBar({
  dailyUsage,
  marketConfig,
  isLoadingUsage,
  onRefreshUsage,
  onOpenMarkets,
}: TranslationUsageBarProps) {
  return (
    <section className="bg-surface border border-subtle rounded-2xl px-4 py-2.5 shadow-xs flex flex-wrap items-center justify-between gap-3 text-xs">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
        <div>
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Model dịch
          </span>
          <span className="font-mono font-bold text-primary">
            {dailyUsage?.translationModel ||
              marketConfig?.translationModel ||
              "claude-haiku-5-5"}
          </span>
        </div>
        <div className="h-6 w-px bg-subtle hidden sm:block" />
        <div>
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Chi phí hôm nay
          </span>
          <span className="font-mono font-bold text-primary tabular-nums">
            $
            {(dailyUsage?.todayCostUsd ?? 0) >= 1
              ? (dailyUsage?.todayCostUsd ?? 0).toFixed(2)
              : (dailyUsage?.todayCostUsd ?? 0).toFixed(4)}
          </span>
        </div>
        <div className="h-6 w-px bg-subtle hidden sm:block" />
        <div>
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Tổng 7 ngày
          </span>
          <span className="font-mono font-bold text-accent tabular-nums">
            $
            {(dailyUsage?.periodTotalCostUsd ?? 0) >= 1
              ? (dailyUsage?.periodTotalCostUsd ?? 0).toFixed(2)
              : (dailyUsage?.periodTotalCostUsd ?? 0).toFixed(4)}
          </span>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onRefreshUsage}
          disabled={isLoadingUsage}
          className={BTN_SECONDARY}
        >
          {isLoadingUsage ? "Đang tải..." : "Làm mới chi phí"}
        </button>
        <button
          type="button"
          onClick={onOpenMarkets}
          className={BTN_SECONDARY}
        >
          Chi tiết theo ngày
        </button>
      </div>
    </section>
  );
}
