import React from "react";
import type { PipelineStepId } from "../../../contexts/AuthContext.tsx";
import { requestAuthorizedJson } from "../../../services/httpClient.ts";
import {
  downloadRenderedVideo,
  listRenderJobs,
  startRenderBatchForTask,
  startRenderJob,
} from "../../../services/renderApi.ts";
import type { Market } from "../../../types/market.ts";
import type {
  RenderJobSummary,
  RenderSubtitleConfig,
} from "../../../types/render.ts";
import type { DubTask } from "../../../types/transvoice.ts";
import type { NarrationStateSummary } from "../components/TtsQueueTable.tsx";

interface UseNarrationRenderStateOptions {
  activeStep: PipelineStepId;
  getAccessToken: () => Promise<string | null>;
  activeMarkets: Market[];
  setLocalNotice: React.Dispatch<React.SetStateAction<string>>;
  setGeneratingTtsKeys: React.Dispatch<
    React.SetStateAction<Record<string, boolean>>
  >;
}

export function useNarrationRenderState({
  activeStep,
  getAccessToken,
  activeMarkets,
  setLocalNotice,
  setGeneratingTtsKeys,
}: UseNarrationRenderStateOptions) {
  const [narrationStates, setNarrationStates] = React.useState<
    Record<string, NarrationStateSummary>
  >({});
  const [selectedTtsVideo, setSelectedTtsVideo] = React.useState<{
    taskId: string;
    marketId: string;
  } | null>(null);
  const [renderJobs, setRenderJobs] = React.useState<
    Record<string, RenderJobSummary>
  >({});
  const [startingRenderKeys, setStartingRenderKeys] = React.useState<
    Record<string, boolean>
  >({});
  const [previewRenderTarget, setPreviewRenderTarget] = React.useState<{
    taskId: string;
    marketId: string;
    videoTitle: string;
    marketLabel: string;
  } | null>(null);

  const refreshRenderJobs = React.useCallback(async () => {
    try {
      const token = await getAccessToken();
      if (!token) return;
      const data = await listRenderJobs(token);
      setRenderJobs(data.jobs || {});
    } catch {
      // Keep last known render states on transient error
    }
  }, [getAccessToken]);

  const handleStartRender = React.useCallback(
    async (
      task: DubTask,
      marketId: string,
      subtitleConfig?: RenderSubtitleConfig,
      force?: boolean
    ) => {
      const key = `${task.id}:${marketId}`;
      setStartingRenderKeys((prev) => ({ ...prev, [key]: true }));
      setLocalNotice("");
      try {
        const token = await getAccessToken();
        if (!token) {
          setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return;
        }
        const job = await startRenderJob(
          token,
          task.id,
          marketId,
          subtitleConfig,
          force
        );
        setRenderJobs((prev) => ({ ...prev, [key]: job }));
        setLocalNotice(`Đã đưa video "${task.fileName}" vào hàng đợi render.`);
      } catch (err) {
        setLocalNotice(
          err instanceof Error
            ? err.message
            : "Không thể đưa video vào hàng đợi render."
        );
      } finally {
        setStartingRenderKeys((prev) => {
          const next = { ...prev };
          delete next[key];
          return next;
        });
      }
    },
    [getAccessToken]
  );

  const handleStartRenderAllForTask = React.useCallback(
    async (task: DubTask, subtitleConfig?: RenderSubtitleConfig) => {
      setLocalNotice("");
      try {
        const token = await getAccessToken();
        if (!token) {
          setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return;
        }
        const res = await startRenderBatchForTask(
          token,
          task.id,
          subtitleConfig
        );
        setRenderJobs((prev) => ({ ...prev, ...(res.jobs || {}) }));
        setLocalNotice(
          `Đã đưa tất cả thị trường sẵn sàng của "${task.fileName}" vào hàng đợi render.`
        );
      } catch (err) {
        setLocalNotice(
          err instanceof Error
            ? err.message
            : "Không thể bắt đầu render hàng loạt cho video này."
        );
      }
    },
    [getAccessToken]
  );

  const handleDownloadRenderedVideo = React.useCallback(
    async (task: DubTask, marketId: string) => {
      setLocalNotice("");
      try {
        const token = await getAccessToken();
        if (!token) {
          setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return;
        }
        const market = activeMarkets.find((m) => m.id === marketId);
        const stem = task.fileName.replace(/\.[^.]+$/, "");
        const fallback = market ? `${stem}.${market.code}.mp4` : `${stem}.mp4`;
        await downloadRenderedVideo(token, task.id, marketId, fallback);
      } catch (err) {
        setLocalNotice(
          err instanceof Error
            ? err.message
            : "Không thể tải file video thành phẩm."
        );
      }
    },
    [activeMarkets, getAccessToken]
  );

  const refreshNarrationStates = React.useCallback(async () => {
    try {
      const token = await getAccessToken();
      if (!token) return;
      const data = await requestAuthorizedJson<{
        states: Record<string, NarrationStateSummary>;
      }>("/api/v1/tts/states", token);
      setNarrationStates(data.states || {});
    } catch {
      // Keep last known TTS states on transient error
    }
  }, [getAccessToken]);

  const handleGenerateTtsFromList = React.useCallback(
    async (
      task: DubTask,
      marketId: string,
      options?: { force?: boolean }
    ) => {
      if (!marketId) return;
      const key = `${task.id}:${marketId}`;
      setGeneratingTtsKeys((prev) => ({ ...prev, [key]: true }));
      setLocalNotice("");
      try {
        const token = await getAccessToken();
        if (!token) {
          setLocalNotice("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
          return;
        }
        const query = options?.force ? "?force=true" : "";
        await requestAuthorizedJson(
          `/api/v1/tts/${task.id}/${marketId}/generate${query}`,
          token,
          { method: "POST" },
          "Không thể bắt đầu tạo giọng đọc."
        );
        setLocalNotice(`Đã đưa video "${task.fileName}" vào hàng đợi tạo giọng đọc.`);
        await refreshNarrationStates();
      } catch (err) {
        const message =
          err instanceof Error
            ? err.message
            : "Không thể bắt đầu tạo giọng đọc.";
        setLocalNotice(message);
      } finally {
        setGeneratingTtsKeys((prev) => {
          const next = { ...prev };
          delete next[key];
          return next;
        });
      }
    },
    [getAccessToken, refreshNarrationStates]
  );

  React.useEffect(() => {
    if (activeStep !== 3) {
      setSelectedTtsVideo(null);
    }
    if (activeStep !== 4) {
      setPreviewRenderTarget(null);
    }
    if (activeStep === 1 || activeStep === 3 || activeStep === 4) {
      void refreshNarrationStates();
    }
    if (activeStep === 4) {
      void refreshRenderJobs();
    }
  }, [activeStep, refreshNarrationStates, refreshRenderJobs]);

  const hasPendingNarration = React.useMemo(
    () =>
      Object.values(narrationStates).some(
        (item) =>
          item.state === "preparing" ||
          item.state === "queued" ||
          item.state === "running"
      ),
    [narrationStates]
  );

  return {
    narrationStates,
    setNarrationStates,
    selectedTtsVideo,
    setSelectedTtsVideo,
    renderJobs,
    setRenderJobs,
    startingRenderKeys,
    previewRenderTarget,
    setPreviewRenderTarget,
    refreshRenderJobs,
    handleStartRender,
    handleStartRenderAllForTask,
    handleDownloadRenderedVideo,
    refreshNarrationStates,
    handleGenerateTtsFromList,
    hasPendingNarration,
  };
}
