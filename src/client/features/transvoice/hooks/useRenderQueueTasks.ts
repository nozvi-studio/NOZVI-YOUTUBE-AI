import { useMemo } from "react";
import type { Market } from "../../../types/market.ts";
import type { RenderJobSummary } from "../../../types/render.ts";
import type { DubBatch, DubTask } from "../../../types/transvoice.ts";
import { DEFAULT_LIST_PAGE_SIZE } from "../../../components/common/PaginationBar.tsx";
import type { NarrationStateSummary } from "../components/TtsQueueTable.tsx";
import {
  getTaskEffectiveMarketIds,
  matchesMarketFilter,
  sortTasksNewestFirst,
} from "../components/VideoListShared.tsx";
import {
  ACTIVE_RENDER_STATES,
  type RenderFilterId,
  type SourceFilterId,
} from "../components/renderQueue/renderQueueConstants.ts";

interface UseRenderQueueTasksArgs {
  batches: DubBatch[];
  activeMarkets: Market[];
  selectedMarketId: string;
  narrationStates: Record<string, NarrationStateSummary>;
  renderJobs: Record<string, RenderJobSummary>;
  startingRenderKeys: Record<string, boolean>;
  statusFilter: RenderFilterId;
  sourceFilter: SourceFilterId;
  marketFilter: string;
  searchQuery: string;
  page: number;
}

export function useRenderQueueTasks({
  batches,
  activeMarkets,
  selectedMarketId,
  narrationStates,
  renderJobs,
  startingRenderKeys,
  statusFilter,
  sourceFilter,
  marketFilter,
  searchQuery,
  page,
}: UseRenderQueueTasksArgs) {
  const marketById = useMemo(
    () => new Map(activeMarkets.map((m) => [m.id, m])),
    [activeMarkets]
  );

  const allTasks = useMemo(
    () => sortTasksNewestFirst(batches.flatMap((batch) => batch.tasks)),
    [batches]
  );

  const getTaskRenderInfo = (task: DubTask) => {
    const marketIds = getTaskEffectiveMarketIds(
      task,
      selectedMarketId,
      marketById
    );
    const jobs = marketIds.map((mid) => ({
      marketId: mid,
      job: renderJobs[`${task.id}:${mid}`],
      narr: narrationStates[`${task.id}:${mid}`],
      isStarting: Boolean(startingRenderKeys[`${task.id}:${mid}`]),
    }));

    const hasAnyActive = jobs.some(
      (x) => x.isStarting || (x.job && ACTIVE_RENDER_STATES.has(x.job.state))
    );
    const readyRenderMarkets = jobs
      .filter((x) => x.job?.state === "ready")
      .map((x) => x.marketId);
    const readyTtsMarkets = jobs
      .filter((x) => x.narr?.state === "ready")
      .map((x) => x.marketId);
    const hasAnyFailed = jobs.some((x) => x.job?.state === "failed");
    const hasReadyForRender = jobs.some(
      (x) =>
        x.narr?.state === "ready" &&
        (!x.job || (!ACTIVE_RENDER_STATES.has(x.job.state) && x.job.state !== "ready"))
    );
    const firstError =
      jobs.find((x) => x.job?.state === "failed" && x.job.message)?.job
        ?.message || null;

    return {
      marketIds,
      jobs,
      hasAnyActive,
      readyRenderMarkets,
      readyTtsMarkets,
      hasAnyFailed,
      hasReadyForRender,
      firstError,
    };
  };

  const counts = useMemo(() => {
    let exported = 0;
    let readyForRender = 0;
    for (const task of allTasks) {
      const info = getTaskRenderInfo(task);
      if (info.readyRenderMarkets.length > 0) exported += 1;
      if (info.hasReadyForRender) readyForRender += 1;
    }
    return { exported, readyForRender };
  }, [allTasks, renderJobs, narrationStates, selectedMarketId, startingRenderKeys]);

  const filteredTasks = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return allTasks.filter((task) => {
      const info = getTaskRenderInfo(task);

      if (statusFilter === "ready_for_render" && !info.hasReadyForRender) {
        return false;
      }
      if (statusFilter === "processing" && !info.hasAnyActive) return false;
      if (statusFilter === "ready" && info.readyRenderMarkets.length === 0) {
        return false;
      }
      if (statusFilter === "failed" && !info.hasAnyFailed) return false;

      if (sourceFilter !== "all" && task.sourceType !== sourceFilter) {
        return false;
      }
      if (!matchesMarketFilter(info.marketIds, marketFilter)) return false;
      if (query && !task.fileName.toLowerCase().includes(query)) return false;
      return true;
    });
  }, [
    allTasks,
    statusFilter,
    sourceFilter,
    marketFilter,
    searchQuery,
    renderJobs,
    narrationStates,
    selectedMarketId,
    startingRenderKeys,
  ]);

  const totalPages = Math.max(
    1,
    Math.ceil(filteredTasks.length / DEFAULT_LIST_PAGE_SIZE)
  );
  const safePage = Math.min(page, totalPages);
  const pagedTasks = useMemo(() => {
    const start = (safePage - 1) * DEFAULT_LIST_PAGE_SIZE;
    return filteredTasks.slice(start, start + DEFAULT_LIST_PAGE_SIZE);
  }, [filteredTasks, safePage]);

  return {
    marketById,
    allTasks,
    getTaskRenderInfo,
    counts,
    filteredTasks,
    safePage,
    pagedTasks,
  };
}

export type RenderQueueTaskInfo = ReturnType<
  ReturnType<typeof useRenderQueueTasks>["getTaskRenderInfo"]
>;
