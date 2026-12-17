import React from "react";
import type { PipelineStepId } from "../../../contexts/AuthContext.tsx";
import type { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import { getDailyApiUsage } from "../../../services/marketApi.ts";
import { cancelRenderJobs } from "../../../services/renderApi.ts";
import {
  cancelTaskNarration,
  cancelTaskTranslation,
  downloadTaskSrt,
  downloadTaskTranslatedSrt,
  fetchTaskSrtCompare,
} from "../../../services/transVoiceApi.ts";
import type {
  DailyApiUsageResponse,
  Market,
} from "../../../types/market.ts";
import type {
  DubBatch,
  DubTask,
  TaskSrtCompareResponse,
} from "../../../types/transvoice.ts";
import type { SrtCompareViewMode } from "../components/SrtCompareModal.tsx";

type TransVoiceActions = ReturnType<typeof useTransVoiceActions>;
type SetState<T> = React.Dispatch<React.SetStateAction<T>>;

interface UseTaskPipelineActionsOptions {
  activeStep: PipelineStepId;
  getAccessToken: () => Promise<string | null>;
  batches: DubBatch[];
  activeMarkets: Market[];
  selectedMarketId: string;
  setLocalNotice: SetState<string>;
  setDailyUsage: SetState<DailyApiUsageResponse | null>;
  setIsLoadingUsage: SetState<boolean>;
  setTranslatingTaskIds: SetState<Record<string, boolean>>;
  compareTaskId: string | null;
  compareMarketCode: string | null;
  setCompareTaskId: SetState<string | null>;
  setCompareMarketCode: SetState<string | null>;
  compareData: TaskSrtCompareResponse | null;
  setCompareData: SetState<TaskSrtCompareResponse | null>;
  setIsLoadingCompare: SetState<boolean>;
  setCompareError: SetState<string>;
  retryFailedBatch: TransVoiceActions["retryFailedBatch"];
  translateTask: TransVoiceActions["translateTask"];
  refreshNarrationStates: () => Promise<void>;
  refreshRenderJobs: () => Promise<void>;
}

export function useTaskPipelineActions({
  activeStep,
  getAccessToken,
  batches,
  activeMarkets,
  selectedMarketId,
  setLocalNotice,
  setDailyUsage,
  setIsLoadingUsage,
  setTranslatingTaskIds,
  compareTaskId,
  compareMarketCode,
  setCompareTaskId,
  setCompareMarketCode,
  compareData,
  setCompareData,
  setIsLoadingCompare,
  setCompareError,
  retryFailedBatch,
  translateTask,
  refreshNarrationStates,
  refreshRenderJobs,
}: UseTaskPipelineActionsOptions) {
  const handleRetryAllFailed = async () => {
    const failedBatchIds = batches
      .filter((b) => b.tasks.some((t) => t.status === "failed"))
      .map((b) => b.id);
    for (const batchId of failedBatchIds) {
      await retryFailedBatch(batchId);
    }
  };

  const handleDownloadTaskSrt = async (taskId: string, fileName: string, labeled = false) => {
    try {
      const token = await getAccessToken();
      if (!token) {
        setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      await downloadTaskSrt(token, taskId, fileName, labeled);
    } catch (err) {
      setLocalNotice(
        err instanceof Error ? err.message : "Tải phụ đề SRT thất bại."
      );
    }
  };

  const [compareViewMode, setCompareViewMode] =
    React.useState<SrtCompareViewMode>("single");

  const loadSrtCompare = React.useCallback(
    async (
      taskId: string,
      marketCode?: string | null,
      options?: { allMarkets?: boolean }
    ) => {
      setIsLoadingCompare(true);
      setCompareError("");
      try {
        const token = await getAccessToken();
        if (!token) {
          setCompareError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return;
        }
        const res = await fetchTaskSrtCompare(token, taskId, marketCode, options);
        setCompareData(res);
        setCompareMarketCode(res.marketCode || marketCode || null);
      } catch (err) {
        setCompareError(
          err instanceof Error
            ? err.message
            : "Không thể tải bảng đối chiếu phụ đề SRT."
        );
      } finally {
        setIsLoadingCompare(false);
      }
    },
    [getAccessToken]
  );

  const handleOpenSrtCompare = (task: DubTask, marketCode?: string | null) => {
    setCompareTaskId(task.id);
    setCompareMarketCode(marketCode || null);
    setCompareViewMode("single");
    setCompareData(null);
    void loadSrtCompare(task.id, marketCode || null, { allMarkets: false });
  };

  const handleChangeCompareViewMode = (mode: SrtCompareViewMode) => {
    setCompareViewMode(mode);
    if (!compareTaskId) return;
    if (mode === "parallel") {
      const hasLoadedAll = Boolean(
        compareData?.cues?.some(
          (c) => c.translationsByMarket && Object.keys(c.translationsByMarket).length > 0
        )
      );
      if (!hasLoadedAll) {
        void loadSrtCompare(compareTaskId, compareMarketCode, {
          allMarkets: true,
        });
      }
    }
  };

  const refreshDailyUsage = React.useCallback(async () => {
    setIsLoadingUsage(true);
    try {
      const token = await getAccessToken();
      if (!token) return;
      const usageData = await getDailyApiUsage(token, 7);
      setDailyUsage(usageData);
    } catch {
      // Ignore transient error
    } finally {
      setIsLoadingUsage(false);
    }
  }, [getAccessToken]);

  const handleTranslateTask = async (task: DubTask) => {
    const marketIds =
      task.targetMarketIds && task.targetMarketIds.length > 0
        ? task.targetMarketIds
        : task.targetMarketId
        ? [task.targetMarketId]
        : selectedMarketId
        ? [selectedMarketId]
        : [];
    if (marketIds.length === 0) {
      setLocalNotice("Vui lòng chọn ít nhất một thị trường mục tiêu trước khi dịch.");
      return;
    }
    setLocalNotice("");
    setTranslatingTaskIds((prev) => ({ ...prev, [task.id]: true }));
    try {
      const ok = await translateTask(task.id, marketIds);
      if (ok && compareTaskId === task.id) {
        void loadSrtCompare(task.id);
      }
    } finally {
      setTranslatingTaskIds((prev) => {
        const next = { ...prev };
        delete next[task.id];
        return next;
      });
    }
  };

  const handleCancelTranslate = async (task: DubTask) => {
    setLocalNotice("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      await cancelTaskTranslation(token, task.id);
      if (compareTaskId === task.id) {
        void loadSrtCompare(task.id, compareMarketCode);
      }
    } catch (err) {
      setLocalNotice(
        err instanceof Error ? err.message : "Không thể hủy tiến trình dịch."
      );
    }
  };

  const handleCancelTts = async (task: DubTask) => {
    setLocalNotice("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      await cancelTaskNarration(token, task.id);
      await refreshNarrationStates();
    } catch (err) {
      setLocalNotice(
        err instanceof Error
          ? err.message
          : "Không thể hủy tiến trình tạo giọng đọc."
      );
    }
  };

  const handleCancelRender = async (task: DubTask) => {
    setLocalNotice("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      await cancelRenderJobs(token, task.id);
      await refreshRenderJobs();
    } catch (err) {
      setLocalNotice(
        err instanceof Error
          ? err.message
          : "Không thể hủy tiến trình render video."
      );
    }
  };

  const handleDownloadTranslatedSrt = async (
    task: DubTask,
    overrideMarketCode?: string | null
  ) => {
    try {
      const token = await getAccessToken();
      if (!token) {
        setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const market = activeMarkets.find((m) => m.id === task.targetMarketId);
      const effectiveCode = overrideMarketCode || market?.code;
      await downloadTaskTranslatedSrt(
        token,
        task.id,
        task.fileName,
        effectiveCode
      );
    } catch (err) {
      setLocalNotice(
        err instanceof Error
          ? err.message
          : "Không thể tải file phụ đề sau dịch."
      );
    }
  };

  const activeCompareTask = React.useMemo(() => {
    if (!compareTaskId) return null;
    for (const batch of batches) {
      const found = batch.tasks.find((t) => t.id === compareTaskId);
      if (found) return found;
    }
    return null;
  }, [batches, compareTaskId]);

  const completedTranslationsCount = React.useMemo(
    () =>
      batches.reduce(
        (sum, batch) =>
          sum +
          batch.tasks.filter((t) => t.translateStatus === "completed").length,
        0
      ),
    [batches]
  );

  React.useEffect(() => {
    if (activeStep !== 2) return;
    void refreshDailyUsage();
  }, [activeStep, completedTranslationsCount, refreshDailyUsage]);

  const activeCompareCompletedSig = React.useMemo(() => {
    if (!activeCompareTask) return "";
    const entries = Object.entries(activeCompareTask.marketTranslations || {})
      .filter(([, entry]) => entry?.status === "completed")
      .map(([mid, entry]) => `${mid}:${entry?.updatedAt || ""}`)
      .sort();
    return `${activeCompareTask.translateStatus || ""}|${entries.join(",")}`;
  }, [activeCompareTask]);

  const lastCompareSigRef = React.useRef<string>("");

  React.useEffect(() => {
    if (!compareTaskId || !activeCompareTask) {
      lastCompareSigRef.current = "";
      return;
    }
    if (!lastCompareSigRef.current) {
      lastCompareSigRef.current = activeCompareCompletedSig;
      return;
    }
    if (lastCompareSigRef.current !== activeCompareCompletedSig) {
      lastCompareSigRef.current = activeCompareCompletedSig;
      void loadSrtCompare(compareTaskId, compareMarketCode, {
        allMarkets: compareViewMode === "parallel",
      });
    }
  }, [
    compareTaskId,
    activeCompareTask,
    activeCompareCompletedSig,
    compareMarketCode,
    compareViewMode,
    loadSrtCompare,
  ]);

  return {
    handleRetryAllFailed,
    handleDownloadTaskSrt,
    compareViewMode,
    setCompareViewMode,
    loadSrtCompare,
    handleOpenSrtCompare,
    handleChangeCompareViewMode,
    refreshDailyUsage,
    handleTranslateTask,
    handleCancelTranslate,
    handleCancelTts,
    handleCancelRender,
    handleDownloadTranslatedSrt,
    activeCompareTask,
  };
}
