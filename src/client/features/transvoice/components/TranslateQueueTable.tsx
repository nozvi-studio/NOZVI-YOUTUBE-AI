import { useMemo, useState } from "react";
import type { Market } from "../../../types/market.ts";
import type {
  DubBatch,
  DubTask,
  UpdateTaskPayload,
  VideoSourceType,
} from "../../../types/transvoice.ts";
import {
  lockedReason,
  usableMarketIds,
} from "../../../utils/marketAccess.ts";
import {
  getTaskMarketIds,
  getTaskStatusLabel,
} from "../../../utils/transvoiceLabels.ts";
import { FilmPicker, type FilmControls } from "./FilmPicker.tsx";
import { DeleteVideoModal } from "./DeleteVideoModal.tsx";
import {
  DEFAULT_LIST_PAGE_SIZE,
  PaginationBar,
} from "../../../components/common/PaginationBar.tsx";
import { StageProgressBar } from "./StageProgressBar.tsx";
import { StageStatusBadge } from "./StageStatusBadge.tsx";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BTN_PRIMARY,
  BTN_SECONDARY,
  EMPTY_STATE_CARD,
  ERROR_TEXT_SM,
  PROGRESS_TRACK,
  TABLE_CARD,
  TABLE_CARD_HEADER,
  VIDEO_TABLE_CLASS,
} from "../../../components/ui/uiTokens.ts";
import {
  MarketProgressRow,
  PipelineStepsCell,
  RowActionGroup,
  VideoInfoCell,
  VideoListToolbar,
  VideoSourceCell,
  VideoTableColGroup,
  VideoTableHeader,
  computeNextPipelineSteps,
  filterKnownMarketIds,
  getTaskEffectiveMarketIds,
  getUnifiedTranslateStatusBadge,
  matchesMarketFilter,
  sortTasksNewestFirst,
  type StatusFilterTab,
} from "./VideoListShared.tsx";

type TranslateFilterId =
  | "all"
  | "ready_srt"
  | "translating"
  | "translated"
  | "failed";

type SourceFilterId = "all" | VideoSourceType;

const TRANSLATE_FILTER_TABS: readonly StatusFilterTab<TranslateFilterId>[] = [
  { key: "all", label: "Tất cả" },
  { key: "ready_srt", label: "Sẵn sàng dịch" },
  { key: "translating", label: "Đang dịch" },
  { key: "translated", label: "Đã dịch SRT" },
  { key: "failed", label: "Lỗi" },
];

const PROCESSING_SRT_STATUSES = new Set<DubTask["status"]>([
  "uploading",
  "queued",
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);

interface TranslateQueueTableProps {
  batches: DubBatch[];
  activeMarkets: Market[];
  selectedMarketId: string;
  pendingTaskIds?: Record<string, boolean>;
  translatingTaskIds?: Record<string, boolean>;
  filmControls: FilmControls;
  onUpdateTask?: (
    taskId: string,
    payload: string | UpdateTaskPayload
  ) => Promise<boolean>;
  onTranslateTask?: (task: DubTask) => void;
  onCancelTranslate?: (task: DubTask) => void;
  onOpenSrtCompare?: (task: DubTask, marketCode?: string | null) => void;
  onDeleteTask?: (taskId: string) => Promise<boolean>;
  onGoToSrtStep: () => void;
}

export function TranslateQueueTable({
  batches,
  activeMarkets,
  selectedMarketId,
  pendingTaskIds = {},
  translatingTaskIds = {},
  filmControls,
  onUpdateTask,
  onTranslateTask,
  onCancelTranslate,
  onOpenSrtCompare,
  onDeleteTask,
  onGoToSrtStep,
}: TranslateQueueTableProps) {
  const [statusFilter, setStatusFilter] = useState<TranslateFilterId>("all");
  const [sourceFilter, setSourceFilter] = useState<SourceFilterId>("all");
  const [marketFilter, setMarketFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<DubTask | null>(null);

  const marketById = useMemo(
    () => new Map(activeMarkets.map((m) => [m.id, m])),
    [activeMarkets]
  );

  const allTasks = useMemo(
    () => sortTasksNewestFirst(batches.flatMap((batch) => batch.tasks)),
    [batches]
  );

  const counts = useMemo(() => {
    let hasSrt = 0;
    let translated = 0;
    for (const task of allTasks) {
      if (task.status === "completed") hasSrt += 1;
      if (task.translateStatus === "completed") translated += 1;
    }
    return { hasSrt, translated };
  }, [allTasks]);

  const filteredTasks = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return allTasks.filter((task) => {
      const hasSrt = task.status === "completed";
      const tStatus = task.translateStatus;

      if (statusFilter === "ready_srt") {
        if (!hasSrt || tStatus === "completed" || tStatus === "translating" || tStatus === "queued") {
          return false;
        }
      } else if (statusFilter === "translating") {
        if (tStatus !== "translating" && tStatus !== "queued") return false;
      } else if (statusFilter === "translated") {
        if (tStatus !== "completed") return false;
      } else if (statusFilter === "failed") {
        if (tStatus !== "failed" && task.status !== "failed") return false;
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
  }, [allTasks, statusFilter, sourceFilter, marketFilter, searchQuery]);

  const totalPages = Math.max(
    1,
    Math.ceil(filteredTasks.length / DEFAULT_LIST_PAGE_SIZE)
  );
  const safePage = Math.min(page, totalPages);
  const pagedTasks = useMemo(() => {
    const start = (safePage - 1) * DEFAULT_LIST_PAGE_SIZE;
    return filteredTasks.slice(start, start + DEFAULT_LIST_PAGE_SIZE);
  }, [filteredTasks, safePage]);

  if (allTasks.length === 0) {
    return (
      <section className={EMPTY_STATE_CARD}>
        <p className="text-sm font-semibold text-primary">
          Chưa có video nào để dịch phụ đề
        </p>
        <p className="text-xs text-secondary">
          Hãy thêm video và tách phụ đề ở Bước 1 trước khi dịch sang thị trường
          mục tiêu.
        </p>
        <div>
          <button type="button" onClick={onGoToSrtStep} className={BTN_PRIMARY}>
            Qua Bước 1 (Phụ đề SRT)
          </button>
        </div>
      </section>
    );
  }

  return (
    <>
      <section className={TABLE_CARD}>
        <header className={TABLE_CARD_HEADER}>
          <div className="flex flex-wrap items-center gap-2.5">
            <h3 className="text-sm font-bold text-primary">
              Danh sách video ({allTasks.length})
            </h3>
            <span className={BADGE_EMERALD}>
              {counts.translated} đã dịch SRT
            </span>
            <span className={BADGE_AMBER}>
              {counts.hasSrt} đã có SRT
            </span>
          </div>
          <button
            type="button"
            onClick={onGoToSrtStep}
            className={BTN_SECONDARY}
          >
            Thêm video / Tách SRT
          </button>
        </header>

        <VideoListToolbar
          tabs={TRANSLATE_FILTER_TABS}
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
                pagedTasks.map((task) => {
                  const hasSrt = task.status === "completed";
                  const isSrtProcessing = PROCESSING_SRT_STATUSES.has(
                    task.status
                  );
                  const isPending = Boolean(pendingTaskIds[task.id]);
                  const isStartingTranslate = Boolean(
                    translatingTaskIds[task.id]
                  );
                  const marketIds = filterKnownMarketIds(
                    getTaskMarketIds(task),
                    marketById
                  );
                  const effectiveMarketIds = getTaskEffectiveMarketIds(
                    task,
                    selectedMarketId,
                    marketById
                  );
                  const steps = task.pipelineSteps ?? ["srt"];

                  const isTranslating =
                    isStartingTranslate ||
                    task.translateStatus === "translating" ||
                    task.translateStatus === "queued" ||
                    Object.values(task.marketTranslations || {}).some(
                      (entry) =>
                        entry?.status === "translating" ||
                        entry?.status === "queued"
                    );

                  const translateBadge = getUnifiedTranslateStatusBadge(
                    task.translateStatus,
                    task.translateProgressPct ?? 0
                  );

                  // The first table that waits for this account's approval.
                  const isWaiting =
                    !isTranslating && task.translateStatus === "waiting_names";
                  const tableMarketIds = usableMarketIds(activeMarkets, marketIds);
                  const waitingMarketId = tableMarketIds.find(
                    (id) => task.marketTranslations?.[id]?.status === "waiting_names"
                  );
                  const openCharacters = (marketId?: string) => {
                    if (task.filmId) {
                      filmControls.onOpenCharacters(task.filmId, tableMarketIds, marketId);
                    }
                  };

                  const runLabel = !hasSrt
                    ? "Mở SRT"
                    : isWaiting
                    ? "Xem bảng"
                    : task.translateStatus === "completed"
                    ? "Dịch lại"
                    : task.translateStatus === "failed"
                    ? "Thử lại"
                    : "Dịch ngay";

                  const canDelete =
                    Boolean(onDeleteTask) && !isSrtProcessing && !isTranslating;

                  return (
                    <tr
                      key={task.id}
                      data-task-id={task.id}
                      onClick={() => {
                        if (hasSrt && onOpenSrtCompare) {
                          onOpenSrtCompare(task);
                        }
                      }}
                      className={`hover:bg-canvas/40 transition-colors ${
                        hasSrt && onOpenSrtCompare ? "cursor-pointer" : ""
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
                        selectedMarketIds={marketIds}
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
                          <FilmPicker
                            filmId={task.filmId ?? null}
                            controls={filmControls}
                            marketIds={tableMarketIds}
                            disabled={isPending || isTranslating || !onUpdateTask}
                            onChange={(filmId) => void onUpdateTask?.(task.id, { filmId })}
                          />
                        }
                      />

                      <td className="py-3 px-3 align-middle">
                        <div className="space-y-1.5">
                          {!hasSrt ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <StageStatusBadge
                                status={task.status}
                                label={getTaskStatusLabel(
                                  task.status,
                                  task.srtSourceEngine || task.asrProvider
                                )}
                              />
                            </div>
                          ) : marketIds.length <= 1 ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className={translateBadge.className}>
                                {translateBadge.label}
                              </span>
                            </div>
                          ) : null}

                          {isSrtProcessing && (
                            <StageProgressBar
                              ariaLabel={`Tiến độ xử lý ${task.fileName}`}
                              progressPct={task.progressPct}
                              status={task.status}
                            />
                          )}

                          {hasSrt && marketIds.length > 1 && (
                            <div className="space-y-1 pt-0.5">
                              {marketIds.map((mid) => {
                                const m = marketById.get(mid);
                                const entry = task.marketTranslations?.[mid];
                                const mStatus = entry?.status ?? "idle";
                                const mPct = entry?.progressPct ?? 0;

                                let barPct = 0;
                                let barColor = "bg-slate-400";
                                let rightText = "Chưa dịch";
                                let rightCls = "text-muted";

                                if (mStatus === "completed") {
                                  barPct = 100;
                                  barColor = "bg-emerald-500";
                                  rightText = "100%";
                                  rightCls = "text-emerald-700 font-semibold";
                                } else if (mStatus === "translating") {
                                  barPct = Math.max(4, mPct);
                                  barColor = "bg-accent";
                                  rightText = `${mPct}%`;
                                  rightCls = "text-accent font-semibold";
                                } else if (mStatus === "queued") {
                                  barPct = 8;
                                  barColor = "bg-amber-500";
                                  rightText = "Chờ dịch";
                                  rightCls = "text-amber-700";
                                } else if (mStatus === "waiting_names") {
                                  barPct = 8;
                                  barColor = "bg-amber-500";
                                  rightText = "Chờ bảng";
                                  rightCls = "text-amber-700";
                                } else if (mStatus === "failed") {
                                  barPct = 100;
                                  barColor = "bg-rose-500";
                                  rightText = "Lỗi";
                                  rightCls = "text-rose-700 font-semibold";
                                }

                                return (
                                  <MarketProgressRow
                                    key={mid}
                                    code={m?.code || "?"}
                                    barPct={barPct}
                                    barColorClass={barColor}
                                    rightText={rightText}
                                    rightTextClass={rightCls}
                                    title={
                                      mStatus === "waiting_names"
                                        ? "Mở bảng nhân vật"
                                        : m?.code
                                        ? `Xem chi tiết bản dịch [${m.code}]`
                                        : undefined
                                    }
                                    onClick={
                                      mStatus === "waiting_names" && tableMarketIds.includes(mid)
                                        ? () => openCharacters(mid)
                                        : onOpenSrtCompare && m?.code
                                        ? () => onOpenSrtCompare(task, m.code)
                                        : undefined
                                    }
                                  />
                                );
                              })}
                            </div>
                          )}

                          {hasSrt &&
                            marketIds.length <= 1 &&
                            (task.translateStatus === "translating" ||
                              task.translateStatus === "queued") && (
                              <div className="flex items-center gap-2">
                                <div className={`flex-1 ${PROGRESS_TRACK}`}>
                                  <div
                                    className={`h-full rounded-full transition-all duration-300 ${
                                      task.translateStatus === "queued"
                                        ? "bg-amber-500"
                                        : "bg-accent"
                                    }`}
                                    style={{
                                      width: `${Math.max(
                                        4,
                                        task.translateProgressPct ?? 0
                                      )}%`,
                                    }}
                                  />
                                </div>
                                <span className="font-mono text-[10px] text-secondary tabular-nums w-9 text-right">
                                  {task.translateProgressPct ?? 0}%
                                </span>
                              </div>
                            )}

                          {isWaiting && (
                            <button
                              type="button"
                              disabled={isPending}
                              onClick={(e) => {
                                e.stopPropagation();
                                onCancelTranslate?.(task);
                              }}
                              className="text-[11px] font-semibold text-secondary hover:text-primary hover:underline cursor-pointer disabled:opacity-50"
                            >
                              Dừng dịch
                            </button>
                          )}

                          {task.translateErrorMessage && (
                            <p
                              className={ERROR_TEXT_SM}
                              title={task.translateErrorMessage}
                            >
                              {task.translateErrorMessage}
                            </p>
                          )}
                        </div>
                      </td>

                      <RowActionGroup
                        videoName={task.fileName}
                        isActiveRunning={isTranslating}
                        runLabel={runLabel}
                        runVariant={
                          !hasSrt || task.translateStatus === "completed"
                            ? "secondary"
                            : "primary"
                        }
                        runDisabled={
                          isPending ||
                          (isWaiting && !waitingMarketId) ||
                          (hasSrt &&
                            usableMarketIds(activeMarkets, effectiveMarketIds)
                              .length === 0)
                        }
                        runTitle={
                          !hasSrt
                            ? "Mở Bước 1 để tách phụ đề SRT"
                            : effectiveMarketIds.length === 0
                            ? "Chọn ít nhất một thị trường trước khi dịch"
                            : usableMarketIds(activeMarkets, effectiveMarketIds)
                                .length === 0
                            ? lockedReason(activeMarkets, effectiveMarketIds)
                            : `${runLabel} ${task.fileName}`
                        }
                        onRun={() => {
                          if (!hasSrt) {
                            onGoToSrtStep();
                            return;
                          }
                          if (isWaiting) {
                            openCharacters(waitingMarketId);
                            return;
                          }
                          onTranslateTask?.(task);
                        }}
                        cancelDisabled={isPending}
                        onCancel={() => onCancelTranslate?.(task)}
                        detailDisabled={!hasSrt || !onOpenSrtCompare}
                        detailTitle={
                          hasSrt
                            ? `Xem chi tiết bản dịch ${task.fileName}`
                            : "Video chưa có phụ đề SRT"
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
          totalItems={filteredTasks.length}
          pageSize={DEFAULT_LIST_PAGE_SIZE}
          itemLabel="video"
          onPageChange={setPage}
        />
      </section>

      <DeleteVideoModal
        task={deleteTarget}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  );
}
