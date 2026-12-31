import type {
  MarketGlobalConfig,
  TtsProviderChoice,
} from "../../../../types/market.ts";
import { TtsProviderPicker } from "../../../../components/TtsProviderPicker.tsx";
import { BTN_SECONDARY } from "../../../../components/ui/uiTokens.ts";
import { VINA_TTS } from "../../../../utils/ttsProvider.ts";

interface TtsProviderBarProps {
  marketConfig: MarketGlobalConfig | null;
  choice: TtsProviderChoice | null;
  loadFailed: boolean;
  onRetry: () => void;
  onSaved: (choice: TtsProviderChoice) => void;
  onOpenMarkets: () => void;
}

export function TtsProviderBar({
  marketConfig,
  choice,
  loadFailed,
  onRetry,
  onSaved,
  onOpenMarkets,
}: TtsProviderBarProps) {
  const provider = choice?.provider ?? marketConfig?.ttsProvider;
  return (
    <section className="bg-surface border border-subtle rounded-2xl px-4 py-2.5 shadow-xs flex flex-wrap items-center justify-between gap-3 text-xs">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
        <div className="space-y-1">
          <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
            Nhà cung cấp giọng đọc
          </span>
          <TtsProviderPicker
            choice={choice}
            loadFailed={loadFailed}
            onRetry={onRetry}
            onSaved={onSaved}
          />
        </div>
        {provider !== VINA_TTS && (
          <>
            <div className="h-6 w-px bg-subtle hidden sm:block" />
            <div>
              <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
                Số luồng đồng thời
              </span>
              <span className="font-mono font-bold text-accent">
                {marketConfig?.ttsConcurrency ?? 3}{" "}
                {provider === "omnivoice" ? "câu / lô" : "luồng"}
              </span>
            </div>
          </>
        )}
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
