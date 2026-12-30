import { useContext, useMemo, useState } from "react";
import type { Market } from "../../../types/market.ts";
import type {
  ActiveTusUpload,
  DubBatch,
  DubTask,
  OcrBand,
  PipelineStepKey,
  UpdateTaskPayload,
  VideoSourceType,
} from "../../../types/transvoice.ts";
import { TransVoiceLiveUploadsContext } from "../../../contexts/TransVoiceUploadContext.tsx";
import {
  canRetryTask,
  getTaskMarketIds,
  getTaskStatusLabel,
  isTaskCancellable,
} from "../../../utils/transvoiceLabels.ts";
import { usableMarketIds } from "../../../utils/marketAccess.ts";
import { FilmPicker, type FilmControls } from "./FilmPicker.tsx";
import { DeleteVideoModal } from "./DeleteVideoModal.tsx";
import {
  DEFAULT_LIST_PAGE_SIZE,
  PaginationBar,
} from "../../../components/common/PaginationBar.tsx";
import { StageProgressBar } from "./StageProgressBar.tsx";
import { StageStatusBadge } from "./StageStatusBadge.tsx";
import type { NarrationStateSummary } from "./TtsQueueTable.tsx";
import type { StagedItem } from "./StagedVideoList.tsx";
import { LocalOcrRoiModal } from "./LocalOcrRoiModal.tsx";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_ROSE,
  BTN_DANGER,
  BTN_PRIMARY,
  BTN_SECONDARY,
  ERROR_TEXT_SM,
  TABLE_CARD,
  TABLE_CARD_HEADER,
  VIDEO_TABLE_CLASS,
} from "../../../components/ui/uiTokens.ts";
import {
  MarketProgressRow,
  PipelineStepsCell,
  RowActionGroup,
  VideoInfoCell,
  getSrtSourceEngineBadge,
  VideoListToolbar,
  VideoSourceCell,
  VideoTableColGroup,
  VideoTableHeader,
  computeNextPipelineSteps,
  filterKnownMarketIds,
  matchesMarketFilter,
  sortTasksNewestFirst,
  type StatusFilterTab,
} from "./VideoListShared.tsx";

type StatusFilterId =
  | "all"
  | "staged"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled";

type SourceFilterId = "all" | VideoSourceType;

const STATUS_FILTER_TABS: readonly StatusFilterTab<StatusFilterId>[] = [
  { key: "all", label: "Tất cả" },
  { key: "staged", label: "Chuẩn bị gửi" },
  { key: "processing", label: "Đang xử lý" },
  { key: "completed", label: "Hoàn thành" },
  { key: "failed", label: "Lỗi" },
  { key: "cancelled", label: "Đã hủy" },
];

const PROCESSING_TASK_STATUSES = new Set<DubTask["status"]>([
  "uploading",
  "queued",
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);

const NON_EDITABLE_STATUSES = new Set<DubTask["status"]>([
  "uploading",
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);

const NON_DELETABLE_STATUSES = new Set<DubTask["status"]>([
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);

interface BatchQueueTableProps {
  batches: DubBatch[];
  stagedItems?: StagedItem[];
  activeMarkets?: Market[];
  narrationStates?: Record<string, NarrationStateSummary>;
  isSubmitting?: boolean;
  activeUploads?: Record<string, ActiveTusUpload>;
  pendingTaskIds?: Record<string, boolean>;
  onSubmitStagedAll?: () => void;
  onSubmitStagedItem?: (itemKey: string) => void;
  onRenameStagedItem?: (itemKey: string, newFileName: string) => void;
  onUpdateStagedSteps?: (itemKey: string, steps: PipelineStepKey[]) => void;
  onUpdateStagedMarkets?: (itemKey: string, marketIds: string[]) => void;
  onBulkApplyStagedSteps?: (steps: PipelineStepKey[]) => void;
  filmControls: FilmControls;
  /** `null` as key: every video that waits to be sent. */
  onUpdateStagedFilm: (itemKey: string | null, filmId: string | null) => void;
  onUpdateStagedOcrBand?: (itemKey: string, band: OcrBand | null) => void;
  onBulkApplyStagedOcrBand?: (band: OcrBand | null) => void;
  onRemoveStagedItem?: (itemKey: string) => void;
  onClearStagedItems?: () => void;
  onCancelTask: (taskId: string) => void;
  onRetryTask: (taskId: string) => void;
  onUpdateTask?: (
    taskId: string,
    payload: string | UpdateTaskPayload
  ) => Promise<boolean>;
  onDeleteTask?: (taskId: string) => Promise<boolean>;
  onRetryAllFailed?: () => void;
  onOpenSrtCompare?: (task: DubTask, marketCode?: string | null) => void;
  onOpenOcrConfig?: (task: DubTask) => void;
}

type UnifiedRow =
  | { kind: "staged"; key: string; item: StagedItem }
  | { kind: "task"; key: string; task: DubTask };

export function BatchQueueTable({
  batches,
  stagedItems = [],
  activeMarkets = [],
  narrationStates = {},
  isSubmitting = false,
  activeUploads: propActiveUploads,
  pendingTaskIds = {},
  onSubmitStagedAll,
  onSubmitStagedItem,
  onRenameStagedItem,
  onUpdateStagedSteps,
  onUpdateStagedMarkets,
  onBulkApplyStagedSteps,
  filmControls,
  onUpdateStagedFilm,
  onUpdateStagedOcrBand,
  onBulkApplyStagedOcrBand,
  onRemoveStagedItem,
  onClearStagedItems,
  onCancelTask,
  onRetryTask,
  onUpdateTask,
  onDeleteTask,
  onRetryAllFailed,
  onOpenSrtCompare,
  onOpenOcrConfig,
}: BatchQueueTableProps) {
  const liveUploadsCtx = useContext(TransVoiceLiveUploadsContext);
  const activeUploads = propActiveUploads ?? liveUploadsCtx?.activeUploads ?? {};
  const [localOcrTargetKey, setLocalOcrTargetKey] = useState<string | null>(
    null
  );
  const localOcrTargetItem = useMemo(() => {
    if (!localOcrTargetKey) return null;
    const found = stagedItems.find(
      (item): item is Extract<StagedItem, { source: "upload" }> =>
        item.key === localOcrTargetKey && item.source === "upload"
    );
    return found ?? null;
  }, [localOcrTargetKey, stagedItems]);

  const [statusFilter, setStatusFilter] = useState<StatusFilterId>("all");
  const [sourceFilter, setSourceFilter] = useState<SourceFilterId>("all");
  const [marketFilter, setMarketFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editingName, setEditingName] = useState("");
  const [isSavingRename, setIsSavingRename] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<DubTask | null>(null);

  const marketById = useMemo(
    () => new Map(activeMarkets.map((m) => [m.id, m])),
    [activeMarkets]
  );

  const allTasks = useMemo(
    () => sortTasksNewestFirst(batches.flatMap((batch) => batch.tasks)),
    [batches]
  );

  const unifiedRows = useMemo<UnifiedRow[]>(() => {
    const stagedRows: UnifiedRow[] = stagedItems.map((item) => ({
      kind: "staged",
      key: `staged:${item.key}`,
      item,
    }));
    const taskRows: UnifiedRow[] = allTasks.map((task) => ({
      kind: "task",
      key: `task:${task.id}`,
      task,
    }));
    return [...stagedRows, ...taskRows];
  }, [stagedItems, allTasks]);

  const failedCount = useMemo(
    () => allTasks.filter((t) => t.status === "failed").length,
    [allTasks]
  );

  const completedCount = useMemo(
    () => allTasks.filter((t) => t.status === "completed").length,
    [allTasks]
  );

  const filteredRows = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return unifiedRows.filter((row) => {
      if (row.kind === "staged") {
        if (statusFilter !== "all" && statusFilter !== "staged") return false;
        const src: VideoSourceType = row.item.source;
        if (sourceFilter !== "all" && src !== sourceFilter) return false;
        if (!matchesMarketFilter(getTaskMarketIds(row.item), marketFilter)) {
          return false;
        }
        if (query && !row.item.fileName.toLowerCase().includes(query)) {
          return false;
        }
        return true;
      }

      const { task } = row;
      if (statusFilter === "staged") return false;
      if (
        statusFilter === "processing" &&
        !PROCESSING_TASK_STATUSES.has(task.status)
      ) {
        return false;
      }
      if (statusFilter === "completed" && task.status !== "completed") {
        return false;
      }
      if (statusFilter === "failed" && task.status !== "failed") return false;
      if (statusFilter === "cancelled" && task.status !== "cancelled") {
        return false;
      }
      if (sourceFilter !== "all" && task.sourceType !== sourceFilter) {
        return false;
      }
      if (!matchesMarketFilter(getTaskMarketIds(task), marketFilter)) {
        return false;
      }
      if (query && !task.fileName.toLowerCase().includes(query)) return false;
      return true;
    });
  }, [unifiedRows, statusFilter, sourceFilter, marketFilter, searchQuery]);

  const totalPages = Math.max(
    1,
    Math.ceil(filteredRows.length / DEFAULT_LIST_PAGE_SIZE)
  );
  const safePage = Math.min(page, totalPages);
  const pagedRows = useMemo(() => {
    const start = (safePage - 1) * DEFAULT_LIST_PAGE_SIZE;
    return filteredRows.slice(start, start + DEFAULT_LIST_PAGE_SIZE);
  }, [filteredRows, safePage]);

  if (unifiedRows.length === 0) {
    return null;
  }

  const firstFilmId = stagedItems[0]?.filmId ?? null;
  const sharedFilmId = stagedItems.every((item) => (item.filmId ?? null) === firstFilmId)
    ? firstFilmId
    : null;

  const beginEdit = (key: string, currentName: string) => {
    setEditingKey(key);
    setEditingName(currentName);
  };

  const cancelEdit = () => {
    setEditingKey(null);
    setEditingName("");
  };

  const commitEdit = async (row: UnifiedRow) => {
    const trimmed = editingName.trim();
    if (!trimmed) {
      cancelEdit();
      return;
    }
    if (row.kind === "staged") {
      onRenameStagedItem?.(row.item.key, trimmed);
      cancelEdit();
      return;
    }
    if (!onUpdateTask) {
      cancelEdit();
      return;
    }
    setIsSavingRename(true);
    try {
      const ok = await onUpdateTask(row.task.id, trimmed);
      if (ok) cancelEdit();
    } finally {
      setIsSavingRename(false);
    }
  };

  return (
    <>
      <section className={TABLE_CARD}>
        <header className={TABLE_CARD_HEADER}>
          <div className="flex flex-wrap items-center gap-2.5">
            <h3 className="text-sm font-bold text-primary">
              Danh sách video ({unifiedRows.length})
            </h3>
            <span className={BADGE_EMERALD}>{completedCount} đã có SRT</span>
            {stagedItems.length > 0 && (
              <span className={BADGE_AMBER}>
                {stagedItems.length} chuẩn bị gửi
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {stagedItems.length > 0 && onClearStagedItems && (
              <button
                type="button"
                disabled={isSubmitting}
                onClick={onClearStagedItems}
                className={BTN_DANGER}
              >
                Xóa nháp
              </button>
            )}
            {stagedItems.length > 0 && onSubmitStagedAll && (
              <button
                type="button"
                disabled={isSubmitting}
                onClick={onSubmitStagedAll}
                className={BTN_PRIMARY}
              >
                {isSubmitting
                  ? "Đang gửi..."
                  : `Bắt đầu xử lý (${stagedItems.length})`}
              </button>
            )}
            {failedCount > 0 && onRetryAllFailed && (
              <button
                type="button"
                onClick={onRetryAllFailed}
                className={BTN_DANGER}
              >
                Thử lại video lỗi ({failedCount})
              </button>
            )}
          </div>
        </header>

        <VideoListToolbar
          tabs={STATUS_FILTER_TABS}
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

        {stagedItems.length > 0 && onBulkApplyStagedSteps && (
          <div className="px-5 py-2 border-b border-subtle bg-canvas/40 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-secondary font-medium">
              Áp dụng nhanh bước xử lý cho {stagedItems.length} video nháp:
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => onBulkApplyStagedSteps(["srt"])}
                className={BTN_SECONDARY}
              >
                Chỉ SRT
              </button>
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => onBulkApplyStagedSteps(["srt", "translate"])}
                className={BTN_SECONDARY}
              >
                SRT + Dịch
              </button>
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() =>
                  onBulkApplyStagedSteps(["srt", "translate", "tts", "render"])
                }
                className={BTN_SECONDARY}
              >
                SRT + Dịch + TTS
              </button>
              <div className="w-56">
                <FilmPicker
                  filmId={sharedFilmId}
                  controls={filmControls}
                  disabled={isSubmitting}
                  onChange={(filmId) => onUpdateStagedFilm(null, filmId)}
                />
              </div>
            </div>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className={VIDEO_TABLE_CLASS}>
            <VideoTableColGroup />
            <VideoTableHeader />
            <tbody className="divide-y divide-subtle text-xs">
              {pagedRows.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 px-5 text-center text-secondary">
                    Không có video nào khớp bộ lọc hiện tại.
                  </td>
                </tr>
              ) : (
                pagedRows.map((row) => {
                  const isEditing = editingKey === row.key;

                  if (row.kind === "staged") {
                    const { item } = row;
                    const src: VideoSourceType = item.source;
                    const steps = item.pipelineSteps ?? ["srt"];
                    const marketIds = getTaskMarketIds(item);

                    return (
                      <tr
                        key={row.key}
                        className="hover:bg-canvas/40 transition-colors"
                      >
                        <VideoInfoCell
                          fileName={item.fileName}
                          isEditing={isEditing}
                          editingValue={editingName}
                          onEditingValueChange={setEditingName}
                          onSaveRename={() => void commitEdit(row)}
                          onCancelRename={cancelEdit}
                          canRename={Boolean(onRenameStagedItem)}
                          onStartRename={() => beginEdit(row.key, item.fileName)}
                        />
                        <VideoSourceCell
                          sourceType={src}
                          fileSize={item.fileSize}
                          fileName={item.fileName}
                        />
                        <PipelineStepsCell
                          steps={steps}
                          selectedMarketIds={marketIds}
                          activeMarkets={activeMarkets}
                          disabled={isSubmitting}
                          onToggleStep={(step) =>
                            onUpdateStagedSteps?.(
                              item.key,
                              computeNextPipelineSteps(steps, step)
                            )
                          }
                          onChangeMarkets={(nextIds) =>
                            onUpdateStagedMarkets?.(item.key, nextIds)
                          }
                          extraControls={
                            <FilmPicker
                              filmId={item.filmId ?? null}
                              controls={filmControls}
                              marketIds={usableMarketIds(activeMarkets, marketIds)}
                              disabled={isSubmitting}
                              onChange={(filmId) => onUpdateStagedFilm(item.key, filmId)}
                            />
                          }
                        />
                        <td className="py-3 px-3 align-middle">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className={BADGE_AMBER}>Chuẩn bị gửi</span>
                            {item.source === "upload" &&
                              onUpdateStagedOcrBand && (
                                <button
                                  type="button"
                                  disabled={isSubmitting}
                                  onClick={() => setLocalOcrTargetKey(item.key)}
                                  className="text-[11px] font-semibold text-accent hover:underline cursor-pointer disabled:opacity-50"
                                >
                                  {item.ocrBand
                                    ? "Sửa vùng OCR"
                                    : "Chọn vùng OCR"}
                                </button>
                              )}
                          </div>
                        </td>
                        <RowActionGroup
                          videoName={item.fileName}
                          isActiveRunning={false}
                          runLabel="Xử lý"
                          runDisabled={isSubmitting || !onSubmitStagedItem}
                          onRun={() => onSubmitStagedItem?.(item.key)}
                          detailDisabled
                          detailTitle="Cần tách phụ đề SRT trước khi xem chi tiết"
                          onDetail={() => undefined}
                          deleteDisabled={isSubmitting || !onRemoveStagedItem}
                          onDelete={() => onRemoveStagedItem?.(item.key)}
                        />
                      </tr>
                    );
                  }

                  const { task } = row;
                  const liveUpload = activeUploads[task.id];
                  const effectiveProgress =
                    task.status === "uploading" && liveUpload
                      ? Math.max(task.progressPct, liveUpload.progressPct)
                      : task.progressPct;
                  const effectiveError =
                    task.errorMessage || liveUpload?.errorMessage || null;
                  const showUploadFailure =
                    task.status === "failed" || liveUpload?.state === "failed";
                  const isPending = Boolean(pendingTaskIds[task.id]);
                  const isActiveSrt = isTaskCancellable(task.status);
                  const isCompleted = task.status === "completed";
                  const canRename =
                    Boolean(onUpdateTask) &&
                    !NON_EDITABLE_STATUSES.has(task.status) &&
                    !isSavingRename;
                  const canDelete =
                    Boolean(onDeleteTask) &&
                    !NON_DELETABLE_STATUSES.has(task.status) &&
                    !isActiveSrt;

                  const steps = task.pipelineSteps ?? ["srt"];
                  const marketIds = filterKnownMarketIds(
                    getTaskMarketIds(task),
                    marketById
                  );
                  const tableMarketIds = usableMarketIds(activeMarkets, marketIds);
                  const showMarketRows =
                    isCompleted &&
                    (steps.includes("translate") ||
                      steps.includes("tts") ||
                      steps.includes("render")) &&
                    marketIds.length > 0;
                  const isTtsEnabled =
                    steps.includes("tts") || steps.includes("render");

                  const runLabel = canRetryTask(task)
                    ? "Thử lại"
                    : isCompleted
                    ? "Tách lại"
                    : "Xử lý";

                  return (
                    <tr
                      key={row.key}
                      data-task-id={task.id}
                      onClick={() => {
                        if (isCompleted && onOpenSrtCompare && !isEditing) {
                          onOpenSrtCompare(task);
                        }
                      }}
                      className={`hover:bg-canvas/40 transition-colors ${
                        isCompleted && onOpenSrtCompare ? "cursor-pointer" : ""
                      }`}
                    >
                      <VideoInfoCell
                        fileName={task.fileName}
                        isEditing={isEditing}
                        editingValue={editingName}
                        onEditingValueChange={setEditingName}
                        onSaveRename={() => void commitEdit(row)}
                        onCancelRename={cancelEdit}
                        canRename={canRename}
                        onStartRename={() => beginEdit(row.key, task.fileName)}
                      />
                      <VideoSourceCell
                        sourceType={task.sourceType}
                        fileSize={task.fileSize}
                        fileName={task.fileName}
                        resolvedFolderId={task.resolvedOutputFolderId}
                      />
                      <PipelineStepsCell
                        steps={steps}
                        selectedMarketIds={marketIds}
                        activeMarkets={activeMarkets}
                        disabled={isPending || !onUpdateTask}
                        onToggleStep={(step) => {
                          if (!onUpdateTask) return;
                          const nextSteps = computeNextPipelineSteps(steps, step);
                          void onUpdateTask(task.id, {
                            pipelineSteps: nextSteps,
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
                          <FilmPicker
                            filmId={task.filmId ?? null}
                            controls={filmControls}
                            marketIds={tableMarketIds}
                            disabled={
                              isPending ||
                              !onUpdateTask ||
                              task.translateStatus === "queued" ||
                              task.translateStatus === "translating"
                            }
                            onChange={(filmId) => void onUpdateTask?.(task.id, { filmId })}
                          />
                        }
                      />

                      <td className="py-3 px-3 align-middle">
                        <div className="space-y-1.5">
                          {isCompleted ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              {(() => {
                                const engineBadge = getSrtSourceEngineBadge(
                                  task.srtSourceEngine
                                );
                                return (
                                  <>
                                    <span
                                      className={BADGE_EMERALD}
                                      title={engineBadge?.title}
                                    >
                                      Đã có SRT
                                    </span>
                                    {engineBadge?.isFallback && (
                                      <span
                                        className={engineBadge.className}
                                        title={engineBadge.title}
                                      >
                                        {engineBadge.label}
                                      </span>
                                    )}
                                  </>
                                );
                              })()}
                              {task.srtQuality && (
                                <span
                                  className={
                                    task.srtQuality.score >= 80
                                      ? BADGE_EMERALD
                                      : task.srtQuality.score >=
                                          (task.srtQuality.threshold ?? 60)
                                        ? BADGE_AMBER
                                        : BADGE_ROSE
                                  }
                                  title={`Điểm chất lượng phụ đề: ${task.srtQuality.score}/100 (${task.srtQuality.lowCount} câu điểm thấp)`}
                                >
                                  {task.srtQuality.score}/100
                                  {task.srtQuality.lowCount > 0
                                    ? ` · ${task.srtQuality.lowCount} thấp`
                                    : ""}
                                </span>
                              )}
                            </div>
                          ) : (
                            <>
                              <div className="flex flex-wrap items-center gap-1.5">
                                <StageStatusBadge
                                  status={task.status}
                                  label={getTaskStatusLabel(
                                    task.status,
                                    task.srtSourceEngine || task.asrProvider
                                  )}
                                />
                                {onOpenOcrConfig &&
                                  (task.status === "queued" ||
                                    task.status === "failed" ||
                                    task.status === "cancelled") && (
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        onOpenOcrConfig(task);
                                      }}
                                      className="text-[11px] font-semibold text-accent hover:underline cursor-pointer"
                                    >
                                      {task.ocrConfig?.bands?.length
                                        ? "Sửa vùng OCR"
                                        : "Chọn vùng OCR"}
                                    </button>
                                  )}
                              </div>
                              {isActiveSrt && (
                                <StageProgressBar
                                  ariaLabel={`Tiến độ xử lý ${task.fileName}`}
                                  progressPct={effectiveProgress}
                                  status={task.status}
                                />
                              )}
                            </>
                          )}

                          {showMarketRows && (
                            <div className="space-y-1 pt-0.5">
                              {marketIds.map((mid) => {
                                const m = marketById.get(mid);
                                const code = m?.code || "?";
                                const mtEntry = task.marketTranslations?.[mid];
                                const tStatus =
                                  mtEntry?.status ??
                                  (marketIds.length === 1
                                    ? task.translateStatus
                                    : undefined);
                                const tPct =
                                  mtEntry?.progressPct ??
                                  (marketIds.length === 1
                                    ? task.translateProgressPct
                                    : 0) ??
                                  0;
                                const narr =
                                  narrationStates[`${task.id}:${mid}`];
                                const nState = narr?.state;
                                const nCompleted =
                                  narr?.progress?.completed ?? 0;
                                const nTotal = narr?.progress?.total ?? 0;
                                const nPct =
                                  nState === "ready"
                                    ? 100
                                    : nTotal > 0
                                    ? Math.min(
                                        99,
                                        Math.round((nCompleted / nTotal) * 100)
                                      )
                                    : 0;

                                let barPct = 0;
                                let barColor = "bg-slate-400";
                                let rightText = "Chưa dịch";
                                let rightCls = "text-muted";

                                if (isTtsEnabled && tStatus === "completed") {
                                  if (nState === "ready") {
                                    barPct = 100;
                                    barColor = "bg-emerald-500";
                                    rightText = "TTS 100%";
                                    rightCls = "text-emerald-700 font-semibold";
                                  } else if (nState === "running") {
                                    barPct = Math.max(4, nPct);
                                    barColor = "bg-accent";
                                    rightText =
                                      nPct >= 99 ? "MP3 99%" : `TTS ${nPct}%`;
                                    rightCls = "text-accent font-semibold";
                                  } else if (nState === "preparing") {
                                    barPct = 15;
                                    barColor = "bg-accent";
                                    rightText = "Phân tích";
                                    rightCls = "text-accent";
                                  } else if (nState === "queued") {
                                    barPct = 8;
                                    barColor = "bg-amber-500";
                                    rightText = "Chờ TTS";
                                    rightCls = "text-amber-700";
                                  } else if (nState === "review") {
                                    barPct = 50;
                                    barColor = "bg-amber-500";
                                    rightText = "Duyệt TTS";
                                    rightCls = "text-amber-700";
                                  } else if (nState === "failed") {
                                    barPct = Math.max(10, nPct);
                                    barColor = "bg-rose-500";
                                    rightText = "Lỗi TTS";
                                    rightCls = "text-rose-700 font-semibold";
                                  } else {
                                    barPct = 100;
                                    barColor = "bg-emerald-500";
                                    rightText = "Dịch 100%";
                                    rightCls = "text-emerald-700";
                                  }
                                } else if (tStatus === "completed") {
                                  barPct = 100;
                                  barColor = "bg-emerald-500";
                                  rightText = "Dịch 100%";
                                  rightCls = "text-emerald-700 font-semibold";
                                } else if (tStatus === "translating") {
                                  barPct = Math.max(4, tPct);
                                  barColor = "bg-accent";
                                  rightText = `Dịch ${tPct}%`;
                                  rightCls = "text-accent font-semibold";
                                } else if (tStatus === "queued") {
                                  barPct = 8;
                                  barColor = "bg-amber-500";
                                  rightText = "Chờ dịch";
                                  rightCls = "text-amber-700";
                                } else if (tStatus === "waiting_names") {
                                  barPct = 8;
                                  barColor = "bg-amber-500";
                                  rightText = "Chờ bảng";
                                  rightCls = "text-amber-700";
                                } else if (tStatus === "failed") {
                                  barPct = 100;
                                  barColor = "bg-rose-500";
                                  rightText = "Lỗi dịch";
                                  rightCls = "text-rose-700 font-semibold";
                                }

                                return (
                                  <MarketProgressRow
                                    key={mid}
                                    code={code}
                                    barPct={barPct}
                                    barColorClass={barColor}
                                    rightText={rightText}
                                    rightTextClass={rightCls}
                                    title={
                                      tStatus === "waiting_names"
                                        ? "Mở bảng nhân vật"
                                        : m?.code
                                        ? `Xem chi tiết phụ đề [${m.code}]`
                                        : undefined
                                    }
                                    onClick={
                                      tStatus === "waiting_names" &&
                                      task.filmId &&
                                      tableMarketIds.includes(mid)
                                        ? () =>
                                            filmControls.onOpenCharacters(
                                              task.filmId as string,
                                              tableMarketIds,
                                              mid
                                            )
                                        : onOpenSrtCompare && m?.code
                                        ? () => onOpenSrtCompare(task, m.code)
                                        : undefined
                                    }
                                  />
                                );
                              })}
                            </div>
                          )}

                          {showUploadFailure && effectiveError && (
                            <p className={ERROR_TEXT_SM} title={effectiveError}>
                              {effectiveError}
                            </p>
                          )}
                        </div>
                      </td>

                      <RowActionGroup
                        videoName={task.fileName}
                        isActiveRunning={isActiveSrt}
                        runLabel={runLabel}
                        runVariant={isCompleted ? "secondary" : "primary"}
                        runDisabled={
                          isPending || (!isCompleted && !canRetryTask(task))
                        }
                        onRun={() => onRetryTask(task.id)}
                        cancelDisabled={isPending}
                        onCancel={() => onCancelTask(task.id)}
                        detailDisabled={!isCompleted || !onOpenSrtCompare}
                        detailTitle={
                          isCompleted
                            ? `Xem chi tiết phụ đề ${task.fileName}`
                            : "Video chưa có phụ đề SRT hoàn tất"
                        }
                        onDetail={() => onOpenSrtCompare?.(task)}
                        deleteDisabled={!canDelete || isPending}
                        deleteTitle={
                          canDelete
                            ? `Xóa ${task.fileName}`
                            : "Hãy hủy tiến trình đang chạy trước khi xóa"
                        }
                        onDelete={() => setDeleteTarget(task)}
                      />
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <PaginationBar
          page={safePage}
          totalItems={filteredRows.length}
          pageSize={DEFAULT_LIST_PAGE_SIZE}
          itemLabel="video"
          onPageChange={setPage}
        />
      </section>

      <LocalOcrRoiModal
        isOpen={Boolean(localOcrTargetItem)}
        file={localOcrTargetItem?.file ?? null}
        fileName={localOcrTargetItem?.fileName ?? ""}
        initialBand={localOcrTargetItem?.ocrBand ?? null}
        totalStagedCount={stagedItems.length}
        onSave={(band) => {
          if (localOcrTargetItem && onUpdateStagedOcrBand) {
            onUpdateStagedOcrBand(localOcrTargetItem.key, band);
          }
        }}
        onApplyAll={
          onBulkApplyStagedOcrBand
            ? (band) => onBulkApplyStagedOcrBand(band)
            : undefined
        }
        onClose={() => setLocalOcrTargetKey(null)}
      />

      <DeleteVideoModal
        task={deleteTarget}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  );
}
