import { useCallback, useEffect, useState } from "react";
import { BTN_SECONDARY, TABLE_CARD } from "../../../components/ui/uiTokens.ts";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import { getDailyApiUsage } from "../../../services/marketApi.ts";
import type { DailyApiUsageResponse } from "../../../types/market.ts";
import { formatUsd } from "../../markets/components/marketsWorkspace/helpers.ts";
import { UsageDailyTables } from "../../markets/components/marketsWorkspace/UsageDailyTables.tsx";

const PERIODS = [7, 14, 30];

/** Cost of all translation, videos and SRT files together. Voices are not included. */
export function TranslationCostPanel() {
  const { getAccessToken, isProfileVerified } = useAuth();
  const { subscribeLogUpdates } = useTransVoiceActions();
  const [days, setDays] = useState(7);
  const [usage, setUsage] = useState<DailyApiUsageResponse | null>(null);
  const [hasError, setHasError] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!isProfileVerified) return;
    let active = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const next = await getDailyApiUsage(token, days);
        if (!active) return;
        setUsage(next);
        setHasError(false);
      } catch {
        if (active) setHasError(true);
      }
    })();
    return () => {
      active = false;
    };
  }, [days, getAccessToken, isProfileVerified, version]);

  // The cost of a run is saved together with its log entry, so a new entry means new numbers.
  const refresh = useCallback(() => setVersion((n) => n + 1), []);
  useEffect(() => {
    let timer: number | undefined;
    const unsubscribe = subscribeLogUpdates(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(refresh, 1500);
    });
    return () => {
      window.clearTimeout(timer);
      unsubscribe();
    };
  }, [refresh, subscribeLogUpdates]);

  const rows = usage?.translationDays;
  const total = rows?.reduce((sum, day) => sum + day.totalCostUsd, 0);
  const facts = [
    { label: "Model dịch", value: usage?.translationModel },
    // Days run from today backwards.
    { label: "Chi phí dịch hôm nay", value: rows && formatUsd(rows[0]?.totalCostUsd ?? 0) },
    { label: `Tổng ${days} ngày`, value: total === undefined ? undefined : formatUsd(total) },
  ];

  return (
    <section aria-label="Chi phí dịch" className={`${TABLE_CARD} px-4 py-2.5 space-y-3`}>
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5">
          {facts.map((item) => (
            <div key={item.label}>
              <span className="text-muted font-semibold uppercase text-[10px] tracking-wider block">
                {item.label}
              </span>
              <span className="font-mono font-bold text-primary tabular-nums">
                {item.value ?? "—"}
              </span>
            </div>
          ))}
          {hasError && <span className="text-rose-700">Không tải được chi phí.</span>}
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Khoảng thời gian thống kê chi phí"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="h-8 px-3 rounded-lg bg-canvas border border-subtle text-xs font-semibold text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          >
            {PERIODS.map((period) => (
              <option key={period} value={period}>
                {period} ngày gần nhất
              </option>
            ))}
          </select>
          <button type="button" onClick={refresh} className={BTN_SECONDARY}>
            Làm mới
          </button>
          <button
            type="button"
            aria-expanded={isOpen}
            onClick={() => setIsOpen((prev) => !prev)}
            className={BTN_SECONDARY}
          >
            {isOpen ? "Thu gọn bảng" : "Xem bảng theo ngày"}
          </button>
        </div>
      </div>
      {isOpen && usage && (
        <UsageDailyTables
          dailyUsage={{ ...usage, ttsDays: [], days: [] }}
          usageDays={days}
          sharedProviderLabel=""
          isEffectiveTtsPaid={false}
          effectiveTtsModel=""
        />
      )}
    </section>
  );
}
