import React from "react";
import type { PipelineStepId } from "../../../contexts/AuthContext.tsx";
import {
  getDailyApiUsage,
  getMarketGlobalConfig,
  listMarkets,
} from "../../../services/marketApi.ts";
import type {
  DailyApiUsageResponse,
  Market,
  MarketGlobalConfig,
} from "../../../types/market.ts";
import type { TaskSrtCompareResponse } from "../../../types/transvoice.ts";
import { getDefaultMarketId } from "../../../utils/userSettings.ts";
import type { StagedItem } from "../components/StagedVideoList.tsx";

interface UseTransVoiceWorkspaceDataOptions {
  activeStep: PipelineStepId;
  getAccessToken: () => Promise<string | null>;
  isProfileVerified: boolean;
}

export function useTransVoiceWorkspaceData({
  activeStep,
  getAccessToken,
  isProfileVerified,
}: UseTransVoiceWorkspaceDataOptions) {
  const [localNotice, setLocalNotice] = React.useState<string>("");
  const [stagedItems, setStagedItems] = React.useState<StagedItem[]>([]);
  const [activeMarkets, setActiveMarkets] = React.useState<Market[]>([]);
  const [marketConfig, setMarketConfig] =
    React.useState<MarketGlobalConfig | null>(null);
  const [dailyUsage, setDailyUsage] =
    React.useState<DailyApiUsageResponse | null>(null);
  const [isLoadingUsage, setIsLoadingUsage] = React.useState(false);
  const [selectedMarketId, setSelectedMarketId] = React.useState<string>(
    () => getDefaultMarketId() || ""
  );
  const [translatingTaskIds, setTranslatingTaskIds] = React.useState<
    Record<string, boolean>
  >({});
  const [generatingTtsKeys, setGeneratingTtsKeys] = React.useState<
    Record<string, boolean>
  >({});
  const [compareTaskId, setCompareTaskId] = React.useState<string | null>(null);
  const [compareMarketCode, setCompareMarketCode] = React.useState<
    string | null
  >(null);
  const [compareData, setCompareData] =
    React.useState<TaskSrtCompareResponse | null>(null);
  const [isLoadingCompare, setIsLoadingCompare] = React.useState(false);
  const [compareError, setCompareError] = React.useState("");

  React.useEffect(() => {
    if (
      !isProfileVerified ||
      (activeStep !== 1 &&
        activeStep !== 2 &&
        activeStep !== 3 &&
        activeStep !== 4)
    ) {
      return;
    }
    let cancelled = false;
    async function loadMarkets() {
      const token = await getAccessToken();
      if (!token) return;
      try {
        const [items, globalCfg, usageData] = await Promise.all([
          listMarkets(token, { isActive: true }),
          getMarketGlobalConfig(token).catch(() => null),
          activeStep === 2
            ? getDailyApiUsage(token, 7).catch(() => null)
            : Promise.resolve(null),
        ]);
        if (cancelled) return;
        setActiveMarkets(items);
        if (globalCfg) setMarketConfig(globalCfg);
        if (usageData) setDailyUsage(usageData);
        setSelectedMarketId((prev) => {
          const preferred = prev || getDefaultMarketId() || "";
          if (preferred && items.some((m) => m.id === preferred)) {
            return preferred;
          }
          return items[0]?.id || "";
        });
      } catch {
        // Keep empty market list on transient error
      }
    }
    void loadMarkets();
    return () => {
      cancelled = true;
    };
  }, [activeStep, getAccessToken, isProfileVerified]);

  return {
    localNotice,
    setLocalNotice,
    stagedItems,
    setStagedItems,
    activeMarkets,
    marketConfig,
    dailyUsage,
    setDailyUsage,
    isLoadingUsage,
    setIsLoadingUsage,
    selectedMarketId,
    translatingTaskIds,
    setTranslatingTaskIds,
    generatingTtsKeys,
    setGeneratingTtsKeys,
    compareTaskId,
    setCompareTaskId,
    compareMarketCode,
    setCompareMarketCode,
    compareData,
    setCompareData,
    isLoadingCompare,
    setIsLoadingCompare,
    compareError,
    setCompareError,
  };
}
