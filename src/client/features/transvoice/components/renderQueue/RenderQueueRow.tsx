import type { Market } from "../../../../types/market.ts";
import type {
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
  TaskRenderOverrides,
} from "../../../../types/render.ts";
import type { DubTask, UpdateTaskPayload } from "../../../../types/transvoice.ts";
import {
  lockedReason,
  usableMarketIds,
} from "../../../../utils/marketAccess.ts";
import { getTaskMarketIds } from "../../../../utils/transvoiceLabels.ts";
import {
  PipelineStepsCell,
  RowActionGroup,
  VideoInfoCell,
  VideoSourceCell,
  computeNextPipelineSteps,
  getUnifiedRenderStatusBadge,
} from "../VideoListShared.tsx";
import type { RenderQueueTaskInfo } from "../../hooks/useRenderQueueTasks.ts";
import { ACTIVE_SRT_STATUSES } from "./renderQueueConstants.ts";
import { RenderQueueOverrideControls } from "./RenderQueueOverrideControls.tsx";
import { RenderQueueStatusCell } from "./RenderQueueStatusCell.tsx";

interface RenderQueueRowProps {
  task: DubTask;
  info: RenderQueueTaskInfo;
  activeMarkets: Market[];
  marketById: Map<string, Market>;
  pendingTaskIds: Record<string, boolean>;
  subtitleConfig: RenderSubtitleConfig;
  capabilities: RenderCapabilitiesResponse | null;
  savingOverrideTaskIds: Record<string, boolean>;
  getTaskEffectiveOverrides: (task: DubTask) => TaskRenderOverrides | null;
  saveTaskOverrides: (
    task: DubTask,
    next: TaskRenderOverrides
  ) => Promise<void>;
  onUpdateTask?: (
    taskId: string,
    payload: string | UpdateTaskPayload
  ) => Promise<boolean>;
  onStartRender: (
    task: DubTask,
    marketId: string,
    subtitleConfig: RenderSubtitleConfig,
    force?: boolean
  ) => void;
  onStartRenderAllForTask: (
    task: DubTask,
    subtitleConfig: RenderSubtitleConfig
  ) => void;
  onCancelRender?: (task: DubTask) => void;
  onPreviewVideo: (task: DubTask, marketId: string) => void;
  onDeleteTask?: (taskId: string) => Promise<boolean>;
  getAccessToken?: () => Promise<string | null>;
  onQuickPreview: (value: { task: DubTask; marketIds: string[] }) => void;
  onRequestDelete: (task: DubTask) => void;
}

export function RenderQueueRow({
  task,
  info,
  activeMarkets,
  marketById,
  pendingTaskIds,
  subtitleConfig,
  capabilities,
  savingOverrideTaskIds,
  getTaskEffectiveOverrides,
  saveTaskOverrides,
  onUpdateTask,
  onStartRender,
  onStartRenderAllForTask,
  onCancelRender,
  onPreviewVideo,
  onDeleteTask,
  getAccessToken,
  onQuickPreview,
  onRequestDelete,
}: RenderQueueRowProps) {
  const {
    marketIds,
    jobs,
    hasAnyActive,
    readyRenderMarkets,
    readyTtsMarkets,
    hasAnyFailed,
    firstError,
  } = info;
  const taskMarketIds = getTaskMarketIds(task);
  const steps = task.pipelineSteps ?? ["srt"];
  const isPending = Boolean(pendingTaskIds[task.id]);
  const isSrtRunning = ACTIVE_SRT_STATUSES.has(task.status);

  const primaryEntry = jobs[0];
  const primaryMarketId = primaryEntry?.marketId || "";
  const primaryJob = primaryEntry?.job;
  const primaryNarr = primaryEntry?.narr;
  const primaryBadge = getUnifiedRenderStatusBadge(
    primaryJob?.state,
    primaryJob?.progressPct ?? 0,
    primaryNarr?.state,
    primaryJob?.stage
  );
  const readyNotice =
    jobs.find(
      (x) =>
        x.job?.state === "ready" &&
        Boolean(x.job.message?.trim())
    )?.job?.message ?? null;
  const taskOverrides = getTaskEffectiveOverrides(task);
  const isSavingOverride = Boolean(
    savingOverrideTaskIds[task.id]
  );
  const overrideAspect = taskOverrides?.aspectPreset ?? "";
  const overrideFit =
    taskOverrides?.aspectFit ??
    subtitleConfig.aspectFit ??
    "pad";

  const runnableMarkets = usableMarketIds(activeMarkets, readyTtsMarkets);
  const allReadyTtsRendered =
    runnableMarkets.length > 0 &&
    runnableMarkets.every((mid) =>
      readyRenderMarkets.includes(mid)
    );
  const canRunRender = runnableMarkets.length > 0;
  const canOpenDetail = readyRenderMarkets.length > 0;
  const canDelete =
    Boolean(onDeleteTask) && !isSrtRunning && !hasAnyActive;

  let runLabel = "Render";
  let runVariant: "primary" | "secondary" = "primary";
  if (allReadyTtsRendered) {
    runLabel = "Render lại";
    runVariant = "secondary";
  } else if (hasAnyFailed) {
    runLabel = "Thử lại";
  }

  const handleRun = () => {
    if (!canRunRender) return;
    if (runnableMarkets.length > 1 && !allReadyTtsRendered) {
      onStartRenderAllForTask(task, subtitleConfig);
      return;
    }
    const targetMarketId =
      runnableMarkets.find(
        (mid) => !readyRenderMarkets.includes(mid)
      ) || runnableMarkets[0];
    if (targetMarketId) {
      onStartRender(
        task,
        targetMarketId,
        subtitleConfig,
        allReadyTtsRendered
      );
    }
  };

  return (
    <tr
      data-task-id={task.id}
      onClick={() => {
        if (canOpenDetail) {
          onPreviewVideo(task, readyRenderMarkets[0]);
        }
      }}
      className={`hover:bg-canvas/40 transition-colors ${
        canOpenDetail ? "cursor-pointer" : ""
      }`}
    >
      <VideoInfoCell fileName={task.fileName} />
      <VideoSourceCell
        sourceType={task.sourceType}
        fileSize={task.fileSize}
        fileName={task.fileName}
        resolvedFolderId={task.resolvedOutputFolderId}
      />
      <PipelineStepsCell
        steps={steps}
        selectedMarketIds={taskMarketIds}
        activeMarkets={activeMarkets}
        disabled={isPending || !onUpdateTask}
        onToggleStep={(step) => {
          if (!onUpdateTask) return;
          void onUpdateTask(task.id, {
            pipelineSteps: computeNextPipelineSteps(steps, step),
          });
        }}
        onChangeMarkets={(nextIds) => {
          if (!onUpdateTask) return;
          void onUpdateTask(task.id, {
            targetMarketIds: nextIds,
            targetMarketId: nextIds[0] ?? null,
          });
        }}
        extraControls={
          getAccessToken ? (
            <RenderQueueOverrideControls
              task={task}
              subtitleConfig={subtitleConfig}
              capabilities={capabilities}
              taskOverrides={taskOverrides}
              isSavingOverride={isSavingOverride}
              hasAnyActive={hasAnyActive}
              overrideAspect={overrideAspect}
              overrideFit={overrideFit}
              saveTaskOverrides={saveTaskOverrides}
            />
          ) : undefined
        }
      />

      <RenderQueueStatusCell
        task={task}
        marketIds={marketIds}
        jobs={jobs}
        marketById={marketById}
        primaryBadge={primaryBadge}
        primaryJob={primaryJob}
        firstError={firstError}
        readyNotice={readyNotice}
        readyTtsMarkets={readyTtsMarkets}
        getAccessToken={getAccessToken}
        onPreviewVideo={onPreviewVideo}
        onQuickPreview={onQuickPreview}
      />

      <RowActionGroup
        videoName={task.fileName}
        isActiveRunning={hasAnyActive}
        runLabel={runLabel}
        runVariant={runVariant}
        runDisabled={
          isPending || !canRunRender || !primaryMarketId
        }
        runTitle={
          canRunRender
            ? `${runLabel} ${task.fileName}`
            : readyTtsMarkets.length > 0
            ? lockedReason(activeMarkets, readyTtsMarkets)
            : "Cần hoàn tất tạo giọng đọc ở Bước 3 trước khi render"
        }
        onRun={handleRun}
        cancelDisabled={isPending}
        onCancel={() => onCancelRender?.(task)}
        detailDisabled={!canOpenDetail}
        detailTitle={
          canOpenDetail
            ? `Xem chi tiết video ${task.fileName}`
            : "Video chưa render xong"
        }
        onDetail={() => {
          if (canOpenDetail) {
            onPreviewVideo(task, readyRenderMarkets[0]);
          }
        }}
        deleteDisabled={!canDelete || isPending}
        deleteTitle={
          canDelete
            ? `Xóa ${task.fileName}`
            : "Hãy hủy tiến trình đang chạy trước khi xóa"
        }
        onDelete={() => onRequestDelete(task)}
      />
    </tr>
  );
}
