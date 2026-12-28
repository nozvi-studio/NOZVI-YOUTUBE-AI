import type { DailyApiUsageResponse } from "../../../../types/market.ts";
import { getTtsProviderLabel } from "../../../../utils/translationPrompt.ts";
import {
  formatCompactCount,
  formatIsoDateVi,
  formatUsd,
} from "./helpers.ts";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type UsageDailyTablesProps = Omit<Pick<MarketsWorkspaceViewModel, "dailyUsage" | "usageDays" | "sharedProviderLabel" | "isEffectiveTtsPaid" | "effectiveTtsModel">, "dailyUsage"> & {
  dailyUsage: DailyApiUsageResponse;
};

export function UsageDailyTables({
  dailyUsage,
  usageDays,
  sharedProviderLabel,
  isEffectiveTtsPaid,
  effectiveTtsModel,
}: UsageDailyTablesProps) {
  const translationRows = dailyUsage.translationDays ?? dailyUsage.days;
  const ttsRows =
    dailyUsage.ttsDays && dailyUsage.ttsDays.length > 0
      ? dailyUsage.ttsDays
      : dailyUsage.days.map((d) => ({
          date: d.date,
          totalCostUsd: 0,
          requestCount: 0,
          inputTokens: 0,
          outputTokens: 0,
          cacheWriteTokens: 0,
          cacheReadTokens: 0,
          charactersCount: 0,
          byModel: [],
        }));
  const showTtsTable =
    isEffectiveTtsPaid ||
    ttsRows.some((d) => d.requestCount > 0 || d.totalCostUsd > 0);
  return (
    <div className="space-y-4">
      {/* Table 1: Translation Cost */}
    <div className="space-y-1.5">
        <h4 className="text-xs font-bold text-primary">
          Chi phí Dịch thuật
        </h4>
        <div className="overflow-x-auto border border-subtle rounded-xl">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-canvas border-b border-subtle text-[11px] font-bold uppercase tracking-wider text-muted">
                <th className="py-2.5 px-3 w-28">Ngày</th>
                <th className="py-2.5 px-3">Model</th>
                <th className="py-2.5 px-3 text-right w-24">Lượt gọi</th>
                <th className="py-2.5 px-3 text-right">Token (In / Cache / Out)</th>
                <th className="py-2.5 px-3 text-right w-28">Chi phí</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {translationRows.map((day) => {
                const cacheRead = day.cacheReadTokens ?? 0;
                const cacheWrite = day.cacheWriteTokens ?? 0;
                const hasTokens =
                  day.inputTokens > 0 ||
                  cacheRead > 0 ||
                  cacheWrite > 0 ||
                  day.outputTokens > 0;
                const tokenParts: string[] = [];
                if (hasTokens) {
                  tokenParts.push(`${formatCompactCount(day.inputTokens)} in`);
                  if (cacheRead > 0) {
                    tokenParts.push(`${formatCompactCount(cacheRead)} cache-r`);
                  }
                  if (cacheWrite > 0) {
                    tokenParts.push(`${formatCompactCount(cacheWrite)} cache-w`);
                  }
                  tokenParts.push(`${formatCompactCount(day.outputTokens)} out`);
                }
                return (
                  <tr
                    key={`tr-${day.date}`}
                    className="hover:bg-canvas/60 transition-colors"
                  >
                    <td className="py-2.5 px-3 font-mono font-semibold text-primary whitespace-nowrap">
                      {formatIsoDateVi(day.date)}
                    </td>
                    <td className="py-2.5 px-3 text-secondary">
                      {day.byModel.length === 0 ? (
                        <span className="font-mono text-muted">
                          {dailyUsage.translationModel}
                        </span>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {/* Videos and SRT files may use the same model on one day. */}
                          {[...new Set(day.byModel.map((item) => item.modelName))].map((modelName) => (
                            <span
                              key={`tr-${day.date}-${modelName}`}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-canvas border border-subtle text-[11px] font-mono font-semibold text-primary"
                            >
                              {modelName}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-primary">
                      {formatCompactCount(day.requestCount)}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-secondary whitespace-nowrap">
                      {tokenParts.length > 0 ? tokenParts.join(" / ") : "—"}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums font-bold text-primary whitespace-nowrap">
                      {formatUsd(day.totalCostUsd)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Table 2: Paid TTS Cost (auto-shown when using a paid TTS provider or when TTS usage exists) */}
      {showTtsTable && (
    <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-bold text-primary">
              Chi phí Giọng đọc TTS
            </h4>
            <span className="text-xs font-mono font-bold text-accent tabular-nums">
              Tổng {usageDays} ngày: {formatUsd(dailyUsage.ttsPeriodTotalCostUsd ?? 0)}
            </span>
          </div>
          <div className="overflow-x-auto border border-subtle rounded-xl">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-canvas border-b border-subtle text-[11px] font-bold uppercase tracking-wider text-muted">
                  <th className="py-2.5 px-3 w-28">Ngày</th>
                  <th className="py-2.5 px-3">Model</th>
                  <th className="py-2.5 px-3 w-44">Nhà cung cấp</th>
                  <th className="py-2.5 px-3 text-right w-24">Lượt gọi</th>
                  <th className="py-2.5 px-3 text-right">Token / Ký tự</th>
                  <th className="py-2.5 px-3 text-right w-28">Chi phí</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-subtle">
                {ttsRows.map((day) => {
                  const hasTokens =
                    day.inputTokens > 0 || day.outputTokens > 0;
                  const usageParts: string[] = [];
                  if (hasTokens) {
                    usageParts.push(
                      `${formatCompactCount(day.inputTokens)} in / ${formatCompactCount(day.outputTokens)} audio`
                    );
                  }
                  if (day.charactersCount > 0) {
                    usageParts.push(
                      `${formatCompactCount(day.charactersCount)} ký tự`
                    );
                  }
                  const providers = Array.from(
                    new Set(day.byModel.map((m) => m.provider))
                  );
                  return (
                    <tr
                      key={`tts-${day.date}`}
                      className="hover:bg-canvas/60 transition-colors"
                    >
                      <td className="py-2.5 px-3 font-mono font-semibold text-primary whitespace-nowrap">
                        {formatIsoDateVi(day.date)}
                      </td>
                      <td className="py-2.5 px-3 text-secondary">
                        {day.byModel.length === 0 ? (
                          <span className="font-mono text-muted">
                            {effectiveTtsModel || "—"}
                          </span>
                        ) : (
                          <div className="flex flex-wrap gap-1.5">
                            {day.byModel.map((item) => (
                              <span
                                key={`tts-${day.date}-${item.modelName}-${item.provider}`}
                                className="inline-flex items-center px-2 py-0.5 rounded-md bg-canvas border border-subtle text-[11px] font-mono font-semibold text-primary"
                              >
                                {item.modelName}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-secondary whitespace-nowrap">
                        {providers.length > 0
                          ? providers
                              .map((p) => getTtsProviderLabel(p))
                              .join(", ")
                          : sharedProviderLabel}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-primary">
                        {formatCompactCount(day.requestCount)}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-secondary whitespace-nowrap">
                        {usageParts.length > 0 ? usageParts.join(" · ") : "—"}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums font-bold text-primary whitespace-nowrap">
                        {formatUsd(day.totalCostUsd)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
