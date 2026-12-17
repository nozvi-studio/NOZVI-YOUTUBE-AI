import type { Market } from "../../../../types/market.ts";
import {
  formatCharsPerSecond,
  renderMarketTranslationPrompt,
} from "../../../../utils/translationPrompt.ts";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketPromptPreviewModalProps = Omit<Pick<MarketsWorkspaceViewModel, "globalConfig" | "previewMarket" | "setPreviewMarket" | "activeModelName">, "previewMarket"> & {
  previewMarket: Market;
};

export function MarketPromptPreviewModal({
  globalConfig,
  previewMarket,
  setPreviewMarket,
  activeModelName,
}: MarketPromptPreviewModalProps) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="preview-prompt-title"
      onClick={() => setPreviewMarket(null)}
    >
      <div
        className="w-full max-w-3xl max-h-[85vh] overflow-y-auto rounded-2xl bg-surface border border-subtle shadow-2xl p-6 space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3
              id="preview-prompt-title"
              className="text-base font-bold text-primary"
            >
              Prompt dịch lồng tiếng — [{previewMarket.code}]{" "}
              {previewMarket.name}
            </h3>
            <p className="text-xs text-secondary mt-0.5">
              Model: <span className="font-mono">{activeModelName}</span> ·
              Ngôn ngữ: {previewMarket.targetLanguage} · K ={" "}
              {formatCharsPerSecond(previewMarket.charsPerSecond)} ký tự/giây
            </p>
          </div>
          <button
            type="button"
            onClick={() => setPreviewMarket(null)}
            className="px-3 py-1.5 rounded-lg border border-subtle text-xs font-semibold text-secondary hover:text-primary hover:bg-canvas"
          >
            Đóng
          </button>
        </div>

        <pre className="p-4 rounded-xl bg-canvas border border-subtle text-xs font-mono text-primary whitespace-pre-wrap leading-relaxed">
          {renderMarketTranslationPrompt(
            globalConfig?.translationPromptTemplate ||
              globalConfig?.defaultTranslationPromptTemplate ||
              "",
            {
              targetLanguage: previewMarket.targetLanguage,
              charsPerSecond: previewMarket.charsPerSecond,
              langNotes: previewMarket.langNotes,
            }
          )}
        </pre>
      </div>
    </div>
  );
}
