import type { Market } from "../../../../types/market.ts";
import { VoiceSampleEditor } from "../VoiceSampleEditor.tsx";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketClimaxFieldsProps = Omit<Pick<MarketsWorkspaceViewModel, "setMarkets" | "globalConfig" | "draftTtsProvider" | "editingMarket" | "setEditingMarket" | "formState" | "setFormState">, "editingMarket"> & {
  editingMarket: Market;
};

export function MarketClimaxFields({
  setMarkets,
  globalConfig,
  draftTtsProvider,
  editingMarket,
  setEditingMarket,
  formState,
  setFormState,
}: MarketClimaxFieldsProps) {
  return (
    <div className="space-y-3 pt-2 border-t border-subtle">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold text-primary">
          Giọng cao trào (câu thoại cảm xúc mạnh / gào thét)
        </p>
        <label className="inline-flex items-center gap-2 text-xs font-semibold text-primary cursor-pointer select-none">
          <input
            type="checkbox"
            checked={formState.climaxEnabled}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxEnabled: e.target.checked,
              }))
            }
            className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
          />
          <span>Tự động bật cho câu vượt ngưỡng</span>
        </label>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <label className="space-y-1">
          <span className="block font-semibold text-secondary">
            Ngưỡng điểm cao trào (0.3 – 0.95)
          </span>
          <input
            type="number"
            min={0.3}
            max={0.95}
            step={0.05}
            value={formState.climaxThreshold}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxThreshold: e.target.value,
              }))
            }
            className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
          />
        </label>

        <label className="space-y-1">
          <span className="block font-semibold text-secondary">
            Tăng âm lượng OmniVoice (0 – 6 dB)
          </span>
          <input
            type="number"
            min={0}
            max={6}
            step={0.5}
            value={formState.climaxGainDb}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxGainDb: e.target.value,
              }))
            }
            className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
          />
        </label>
      </div>

      {(globalConfig?.ttsProvider || draftTtsProvider) ===
        "gemini_tts" && (
        <label className="block space-y-1 text-xs">
          <span className="block font-semibold text-secondary">
            Chỉ dẫn cảm xúc Gemini TTS (tối đa 300 ký tự)
          </span>
          <input
            type="text"
            maxLength={300}
            value={formState.climaxGeminiStyle}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxGeminiStyle: e.target.value,
              }))
            }
            className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
          />
        </label>
      )}

      {(globalConfig?.ttsProvider || draftTtsProvider) ===
        "omnivoice" && (
        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold text-secondary">
            Giọng mẫu cao trào riêng (tùy chọn — bỏ trống sẽ dùng
            giọng thường + tăng dB)
          </p>
          <VoiceSampleEditor
            market={editingMarket}
            variant="climax"
            compact
            onUpdated={(updated) => {
              setEditingMarket(updated);
              setMarkets((prev) =>
                prev.map((m) => (m.id === updated.id ? updated : m))
              );
            }}
          />
        </div>
      )}
    </div>
  );
}
