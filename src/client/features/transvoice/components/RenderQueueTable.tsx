import { useState } from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import type { Market } from "../../../types/market.ts";
import {
  type RenderCapabilitiesResponse,
  type RenderJobSummary,
  type RenderSubtitleConfig,
  type TaskRenderOverrides,
} from "../../../types/render.ts";
import {
  loadSavedSubtitleConfig,
  setPendingSettingsSection,
} from "../../../utils/renderConfigStorage.ts";
import type {
  DubBatch,
  DubTask,
  UpdateTaskPayload,
} from "../../../types/transvoice.ts";
import { ConfirmModal } from "../../../components/common/ConfirmModal.tsx";
import {
  DEFAULT_LIST_PAGE_SIZE,
  PaginationBar,
} from "../../../components/common/PaginationBar.tsx";
import type { NarrationStateSummary } from "./TtsQueueTable.tsx";
import { QuickRenderPreviewModal } from "./QuickRenderPreviewModal.tsx";
import {
  TABLE_CARD,
  VIDEO_TABLE_CLASS,
} from "../../../components/ui/uiTokens.ts";
import {
  VideoListToolbar,
  VideoTableColGroup,
  VideoTableHeader,
} from "./VideoListShared.tsx";
import {
  RENDER_FILTER_TABS,
  type RenderFilterId,
  type SourceFilterId,
} from "./renderQueue/renderQueueConstants.ts";
import {
  RenderQueueConfigNotices,
  RenderQueueEmptyState,
  RenderQueueHeader,
} from "./renderQueue/RenderQueueSections.tsx";
import { RenderQueueRow } from "./renderQueue/RenderQueueRow.tsx";
import { useRenderQueueOverrides } from "../hooks/useRenderQueueOverrides.ts";
import { useRenderQueueTasks } from "../hooks/useRenderQueueTasks.ts";

interface RenderQueueTableProps {
  batches: DubBatch[];
  activeMarkets: Market[];
  selectedMarketId: string;
  narrationStates: Record<string, NarrationStateSummary>;
  renderJobs: Record<string, RenderJobSummary>;
  pendingTaskIds?: Record<string, boolean>;
  startingRenderKeys?: Record<string, boolean>;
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
  onRefreshRenderJobs?: () => void;
  onGoToTtsStep: () => void;
  getAccessToken?: () => Promise<string | null>;
}

export function RenderQueueTable({
  batches,
  activeMarkets,
  selectedMarketId,
  narrationStates,
  renderJobs,
  pendingTaskIds = {},
  startingRenderKeys = {},
  onUpdateTask,
  onStartRender,
  onStartRenderAllForTask,
  onCancelRender,
  onPreviewVideo,
  onDeleteTask,
  onRefreshRenderJobs,
  onGoToTtsStep,
  getAccessToken,
}: RenderQueueTableProps) {
  const { setActiveWorkspace } = useAuth();
  const [statusFilter, setStatusFilter] = useState<RenderFilterId>("all");
  const [sourceFilter, setSourceFilter] = useState<SourceFilterId>("all");
  const [marketFilter, setMarketFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [subtitleConfig] = useState<RenderSubtitleConfig>(
    loadSavedSubtitleConfig
  );
  const [deleteTarget, setDeleteTarget] = useState<DubTask | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [capabilities, setCapabilities] =
    useState<RenderCapabilitiesResponse | null>(null);
  const [quickPreviewTask, setQuickPreviewTask] = useState<{
    task: DubTask;
    marketIds: string[];
  } | null>(null);
  const [localOverridesByTask, setLocalOverridesByTask] = useState<
    Record<string, TaskRenderOverrides | null>
  >({});
  const [savingOverrideTaskIds, setSavingOverrideTaskIds] = useState<
    Record<string, boolean>
  >({});
  const [overrideError, setOverrideError] = useState("");


  const {
    inpaintStatus,
    getTaskEffectiveOverrides,
    saveTaskOverrides,
    sep3Status,
  } = useRenderQueueOverrides({
    getAccessToken,
    capabilities,
    setCapabilities,
    localOverridesByTask,
    setLocalOverridesByTask,
    setSavingOverrideTaskIds,
    setOverrideError,
  });

  const {
    marketById,
    allTasks,
    getTaskRenderInfo,
    counts,
    filteredTasks,
    safePage,
    pagedTasks,
  } = useRenderQueueTasks({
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
  });

  const handleConfirmDelete = async () => {
    if (!deleteTarget || !onDeleteTask) return;
    setIsDeleting(true);
    try {
      const ok = await onDeleteTask(deleteTarget.id);
      if (ok) setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  if (allTasks.length === 0) {
    return <RenderQueueEmptyState onGoToTtsStep={onGoToTtsStep} />;
  }

  return (
    <>
      <section className={TABLE_CARD}>
        <RenderQueueHeader
          totalTasks={allTasks.length}
          counts={counts}
          onRefreshRenderJobs={onRefreshRenderJobs}
          onGoToTtsStep={onGoToTtsStep}
        />

        <VideoListToolbar
          tabs={RENDER_FILTER_TABS}
          activeTab={statusFilter}
          onChangeTab={(next) => {
            setStatusFilter(next);
            setPage(1);
          }}
          sourceFilter={sourceFilter}
          onChangeSourceFilter={(next) => {
            setSourceFilter(next);
            setPage(1);
          }}
          marketFilter={marketFilter}
          onChangeMarketFilter={(next) => {
            setMarketFilter(next);
            setPage(1);
          }}
          activeMarkets={activeMarkets}
          searchQuery={searchQuery}
          onChangeSearchQuery={(next) => {
            setSearchQuery(next);
            setPage(1);
          }}
        />

        <RenderQueueConfigNotices
          subtitleConfig={subtitleConfig}
          inpaintWarning={inpaintStatus?.warning}
          sep3Warning={sep3Status?.warning}
          anyTaskUses3Stem={pagedTasks.some(
            (task) =>
              getTaskEffectiveOverrides(task)?.separationMode ===
              "cinematic_3stem"
          )}
          overrideError={overrideError}
          onDismissOverrideError={() => setOverrideError("")}
          onOpenRenderSettings={() => {
            setPendingSettingsSection("render");
            setActiveWorkspace("settings");
          }}
        />

        <div className="overflow-x-auto">
          <table className={VIDEO_TABLE_CLASS}>
            <VideoTableColGroup />
            <VideoTableHeader />
            <tbody className="divide-y divide-subtle text-xs">
              {pagedTasks.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 px-5 text-center text-secondary">
                    Không có video nào khớp bộ lọc hiện tại.
                  </td>
                </tr>
              ) : (
                pagedTasks.map((task) => (
                  <RenderQueueRow
                    key={task.id}
                    task={task}
                    info={getTaskRenderInfo(task)}
                    activeMarkets={activeMarkets}
                    marketById={marketById}
                    pendingTaskIds={pendingTaskIds}
                    subtitleConfig={subtitleConfig}
                    capabilities={capabilities}
                    savingOverrideTaskIds={savingOverrideTaskIds}
                    getTaskEffectiveOverrides={getTaskEffectiveOverrides}
                    saveTaskOverrides={saveTaskOverrides}
                    onUpdateTask={onUpdateTask}
                    onStartRender={onStartRender}
                    onStartRenderAllForTask={onStartRenderAllForTask}
                    onCancelRender={onCancelRender}
                    onPreviewVideo={onPreviewVideo}
                    onDeleteTask={onDeleteTask}
                    getAccessToken={getAccessToken}
                    onQuickPreview={setQuickPreviewTask}
                    onRequestDelete={setDeleteTarget}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>

        <PaginationBar
          page={safePage}
          totalItems={filteredTasks.length}
          pageSize={DEFAULT_LIST_PAGE_SIZE}
          itemLabel="video"
          onPageChange={setPage}
        />
      </section>

      {quickPreviewTask && getAccessToken && (
        <QuickRenderPreviewModal
          taskId={quickPreviewTask.task.id}
          videoTitle={quickPreviewTask.task.fileName}
          videoDurationSec={quickPreviewTask.task.duration}
          markets={quickPreviewTask.marketIds.map((mid) => {
            const m = marketById.get(mid);
            return {
              marketId: mid,
              code: m?.code || "?",
              name: m?.name || "Thị trường",
            };
          })}
          initialMarketId={quickPreviewTask.marketIds[0] ?? ""}
          subtitleConfig={subtitleConfig}
          taskOverrides={getTaskEffectiveOverrides(quickPreviewTask.task)}
          getAccessToken={getAccessToken}
          onClose={() => setQuickPreviewTask(null)}
        />
      )}

      <ConfirmModal
        isOpen={Boolean(deleteTarget)}
        title="Xác nhận xóa video"
        description={
          deleteTarget
            ? `Bạn có chắc muốn xóa "${deleteTarget.fileName}" cùng dữ liệu phụ đề, bản dịch, giọng đọc và video đã render liên quan không?`
            : ""
        }
        confirmLabel={isDeleting ? "Đang xóa..." : "Xóa video"}
        cancelLabel="Hủy bỏ"
        isDangerous
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => {
          if (!isDeleting) setDeleteTarget(null);
        }}
      />
    </>
  );
}
