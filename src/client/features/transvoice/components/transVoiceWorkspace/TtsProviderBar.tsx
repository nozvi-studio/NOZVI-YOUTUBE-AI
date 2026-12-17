import type { MarketGlobalConfig } from "../../../../types/market.ts";
import { getTtsProviderLabel } from "../../../../utils/translationPrompt.ts";
import { BTN_SECONDARY } from "../../../../components/ui/uiTokens.ts";

interface TtsProviderBarProps {
  marketConfig: MarketGlobalConfig | null;
  onOpenMarkets: () => void;
}

export function TtsProviderBar({ marketConfig, onOpenMarkets }: TtsProviderBarProps) {
  return (
    <section className="bg-surface border border-subtle rounded-2xl px-4 py-2.5 shadow-xs flex flex-wrap items-center justify-between gap-3 text-xs">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
        <div>
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Nhà cung cấp giọng đọc
          </span>
          <span className="font-mono font-bold text-primary">
            {getTtsProviderLabel(marketConfig?.ttsProvider)}
          </span>
        </div>
        <div className="h-6 w-px bg-subtle hidden sm:block" />
        <div>
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Số luồng đồng thời
          </span>
          <span className="font-mono font-bold text-accent">
            {marketConfig?.ttsConcurrency ?? 3}{" "}
            {marketConfig?.ttsProvider === "omnivoice"
              ? "câu / lô"
              : "luồng"}
          </span>
        </div>
      </div>
      <button
        type="button"
        onClick={onOpenMarkets}
        className={BTN_SECONDARY}
      >
        Quản lý thị trường
      </button>
    </section>
  );
}
