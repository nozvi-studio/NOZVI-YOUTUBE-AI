import React from "react";
import type { PipelineStepId } from "../../../contexts/AuthContext.tsx";
import type { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import type { RenderJobSummary } from "../../../types/render.ts";
import type { LocalDataScanResponse } from "../../../types/transvoice.ts";
import { scanLocalDataFolders } from "../services/localDataApi.ts";
import type { NarrationStateSummary } from "../components/TtsQueueTable.tsx";

type TransVoiceActions = ReturnType<typeof useTransVoiceActions>;

interface UseTransVoiceLiveSyncOptions {
  activeStep: PipelineStepId;
  getAccessToken: () => Promise<string | null>;
  setLocalNotice: React.Dispatch<React.SetStateAction<string>>;
  refreshState: TransVoiceActions["refreshState"];
  subscribeNarrationUpdates: TransVoiceActions["subscribeNarrationUpdates"];
  subscribeRenderUpdates: TransVoiceActions["subscribeRenderUpdates"];
  setNarrationStates: React.Dispatch<
    React.SetStateAction<Record<string, NarrationStateSummary>>
  >;
  setRenderJobs: React.Dispatch<
    React.SetStateAction<Record<string, RenderJobSummary>>
  >;
  hasPendingNarration: boolean;
  selectedTtsVideo: { taskId: string; marketId: string } | null;
  isSseConnected: boolean;
  refreshNarrationStates: () => Promise<void>;
}

export function useTransVoiceLiveSync({
  activeStep,
  getAccessToken,
  setLocalNotice,
  refreshState,
  subscribeNarrationUpdates,
  subscribeRenderUpdates,
  setNarrationStates,
  setRenderJobs,
  hasPendingNarration,
  selectedTtsVideo,
  isSseConnected,
  refreshNarrationStates,
}: UseTransVoiceLiveSyncOptions) {
  const handleScanLocalData =
    React.useCallback(async (): Promise<LocalDataScanResponse | null> => {
      try {
        const token = await getAccessToken();
        if (!token) {
          setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return null;
        }
        const result = await scanLocalDataFolders(token);
        await refreshState();
        return result;
      } catch (err) {
        setLocalNotice(
          err instanceof Error
            ? err.message
            : "Không thể quét folder dữ liệu trên máy."
        );
        return null;
      }
    }, [getAccessToken, refreshState]);

  React.useEffect(() => {
    if (activeStep !== 1 && activeStep !== 3 && activeStep !== 4) return;
    return subscribeNarrationUpdates((ev) => {
      const key = `${ev.taskId}:${ev.marketId}`;
      setNarrationStates((prev) => ({
        ...prev,
        [key]: {
          state: ev.state,
          version: ev.version,
          message: ev.message,
          provider: ev.provider ?? prev[key]?.provider,
          progress: ev.progress ?? prev[key]?.progress,
        },
      }));
    });
  }, [activeStep, subscribeNarrationUpdates]);

  React.useEffect(() => {
    if (activeStep !== 4) return;
    return subscribeRenderUpdates((ev) => {
      const key = `${ev.taskId}:${ev.marketId}`;
      setRenderJobs((prev) => {
        if (ev.state === "deleted") {
          const next = { ...prev };
          delete next[key];
          return next;
        }
        return {
          ...prev,
          [key]: {
            taskId: ev.taskId,
            marketId: ev.marketId,
            state: ev.state,
            progressPct: ev.progressPct,
            stage: ev.stage ?? prev[key]?.stage,
            outputPath: ev.outputPath ?? prev[key]?.outputPath,
            fileSize: ev.fileSize ?? prev[key]?.fileSize,
            message: ev.message,
            hasInstrumental:
              ev.state === "mixing" || ev.state === "ready"
                ? true
                : prev[key]?.hasInstrumental,
            updatedAt: ev.updatedAt,
          },
        };
      });
    });
  }, [activeStep, subscribeRenderUpdates]);

  React.useEffect(() => {
    // When SSE is connected, narration_update events push realtime progress without polling.
    // Keep only a slow 15s safety fallback when SSE is temporarily disconnected.
    if (
      activeStep !== 3 ||
      !hasPendingNarration ||
      selectedTtsVideo ||
      isSseConnected
    ) {
      return;
    }
    const timer = setInterval(() => {
      if (
        typeof document !== "undefined" &&
        document.visibilityState !== "visible"
      ) {
        return;
      }
      void refreshNarrationStates();
    }, 15000);
    return () => clearInterval(timer);
  }, [
    activeStep,
    hasPendingNarration,
    isSseConnected,
    selectedTtsVideo,
    refreshNarrationStates,
  ]);

  return { handleScanLocalData };
}
