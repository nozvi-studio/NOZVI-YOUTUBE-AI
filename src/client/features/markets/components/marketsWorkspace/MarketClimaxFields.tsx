import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketClimaxFieldsProps = Pick<
  MarketsWorkspaceViewModel,
  "globalConfig" | "draftTtsProvider" | "formState" | "setFormState"
>;

export function MarketClimaxFields({
  globalConfig,
  draftTtsProvider,
  formState,
  setFormState,
}: MarketClimaxFieldsProps) {
  const effectiveProvider = globalConfig?.ttsProvider || draftTtsProvider;
  const parsedThreshold = Number(formState.climaxThreshold);
  const safeThreshold = Number.isFinite(parsedThreshold)
    ? Math.max(0.3, Math.min(0.95, parsedThreshold))
    : 0.6;
  const parsedGainDb = Number(formState.climaxGainDb);
  const safeGainDb = Number.isFinite(parsedGainDb)
    ? Math.max(0, Math.min(6, parsedGainDb))
    : 2.0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold text-primary">Giọng cao trào</p>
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
            className="w-3.5 h-3.5 rounded border-subtle accent-accent"
          />
          <span>Tự động bật cho câu vượt ngưỡng</span>
        </label>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <label className="block space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-secondary">
              Ngưỡng điểm cao trào
            </span>
            <span className="font-bold tabular-nums text-primary">
              {safeThreshold.toFixed(2)}
            </span>
          </div>
          <input
            type="range"
            min={0.3}
            max={0.95}
            step={0.05}
            value={safeThreshold}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxThreshold: e.target.value,
              }))
            }
            className="w-full accent-accent cursor-pointer"
          />
          <div className="flex items-center justify-between text-[11px] text-muted tabular-nums">
            <span>0.30</span>
            <span>0.95</span>
          </div>
        </label>

        <label className="block space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-secondary">Tăng âm lượng</span>
            <span className="font-bold tabular-nums text-primary">
              +{safeGainDb.toFixed(1)} dB
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={6}
            step={0.5}
            value={safeGainDb}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                climaxGainDb: e.target.value,
              }))
            }
            className="w-full accent-accent cursor-pointer"
          />
          <div className="flex items-center justify-between text-[11px] text-muted tabular-nums">
            <span>0 dB</span>
            <span>+6 dB</span>
          </div>
        </label>
      </div>

      {effectiveProvider === "gemini_tts" && (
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
            className="w-full px-3 py-1.5 rounded-xl bg-surface border border-subtle text-primary"
          />
        </label>
      )}
    </div>
  );
}
