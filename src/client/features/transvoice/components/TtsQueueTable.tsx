import type { TtsProviderChoice } from "../../../types/market.ts";
import { describeProviders, providerForMarket } from "../../../utils/ttsProvider.ts";
import { useMemo, useState } from "react";
import type { Market } from "../../../types/market.ts";
import {
  canUseMarket,
  lockedReason,
  usableMarketIds,
} from "../../../utils/marketAccess.ts";
import type {
  DubBatch,
  DubTask,
  UpdateTaskPayload,
  VideoSourceType,
} from "../../../types/transvoice.ts";
import {
  getTaskMarketIds,
  getTaskStatusLabel,
} from "../../../utils/transvoiceLabels.ts";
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
  BADGE_NEUTRAL,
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
  getTaskEffectiveMarketIds,
  getUnifiedTranslateStatusBadge,
  getUnifiedTtsStatusBadge,
  matchesMarketFilter,
  sortTasksNewestFirst,
  type StatusFilterTab,
} from "./VideoListShared.tsx";

export type NarrationStateValue =
  | "new"
  | "preparing"
  | "review"
  | "queued"
  | "running"
  | "ready"
  | "failed";

export interface NarrationProgress {
  completed: number;
  total: number;
  percent: number;
  stage: "preparing" | "synthesizing" | "encoding" | "done" | string;
}

export interface NarrationStateSummary {
  state: NarrationStateValue;
  version: number;
  message?: string | null;
  provider?: string;
  progress?: NarrationProgress | null;
}

type TtsFilterId =
  | "all"
  | "review"
  | "processing"
  | "ready"
  | "untranslated"
  | "failed";

type SourceFilterId = "all" | VideoSourceType;

const TTS_FILTER_TABS: readonly StatusFilterTab<TtsFilterId>[] = [
  { key: "all", label: "Tất cả" },
  { key: "review", label: "Cần duyệt giọng" },
  { key: "processing", label: "Đang xử lý" },
  { key: "ready", label: "Đã có bản đọc" },
  { key: "untranslated", label: "Chưa dịch" },
  { key: "failed", label: "Lỗi" },
];

const ACTIVE_SRT_STATUSES = new Set<DubTask["status"]>([
  "uploading",
  "queued",
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);

const ACTIVE_TTS_STATES = new Set<NarrationStateValue>([
  "queued",
  "preparing",
  "running",
]);

interface TtsQueueTableProps {
  batches: DubBatch[];
  activeMarkets: Market[];
  selectedMarketId: string;
  ttsChoice: TtsProviderChoice | null;
  narrationStates: Record<string, NarrationStateSummary>;
  pendingTaskIds?: Record<string, boolean>;
  generatingTtsKeys?: Record<string, boolean>;
  onUpdateTask?: (
    taskId: string,
    payload: string | UpdateTaskPayload
  ) => Promise<boolean>;
  onSelectVideo: (task: DubTask, marketId: string) => void;
  onGenerateTts?: (
    task: DubTask,
    marketId: string,
    options?: { force?: boolean }
  ) => void;
  onCancelTts?: (task: DubTask) => void;
  onDeleteTask?: (taskId: string) => Promise<boolean>;
  onGoToTranslateStep: () => void;
  onGoToSrtStep: () => void;
}

export function TtsQueueTable({
  batches,
  activeMarkets,
  selectedMarketId,
  ttsChoice,
  narrationStates,
  pendingTaskIds = {},
  generatingTtsKeys = {},
  onUpdateTask,
  onSelectVideo,
  onGenerateTts,
  onCancelTts,
  onDeleteTask,
  onGoToTranslateStep,
  onGoToSrtStep,
}: TtsQueueTableProps) {
  const [statusFilter, setStatusFilter] = useState<TtsFilterId>("all");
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

  const getTaskSummary = (task: DubTask) => {
    const marketIds = getTaskEffectiveMarketIds(
      task,
      selectedMarketId,
      marketById
    );
    const primaryMarketId =
      usableMarketIds(activeMarkets, marketIds)[0] || marketIds[0] || "";
    const primarySummary = primaryMarketId
      ? narrationStates[`${task.id}:${primaryMarketId}`]
      : undefined;

    const statesForMarkets = marketIds.map(
      (mid) => narrationStates[`${task.id}:${mid}`]?.state ?? "new"
    );

    const hasAnyActive =
      statesForMarkets.some((s) => ACTIVE_TTS_STATES.has(s)) ||
      marketIds.some((mid) => Boolean(generatingTtsKeys[`${task.id}:${mid}`]));
    const hasAnyReady = statesForMarkets.some((s) => s === "ready");
    const hasAnyReview = statesForMarkets.some((s) => s === "review");
    const hasAnyFailed = statesForMarkets.some((s) => s === "failed");

    const hasSrt = task.status === "completed";
    const hasTranslation =
      task.translateStatus === "completed" ||
      Boolean(task.translatedSrtPath) ||
      Object.values(task.marketTranslations || {}).some(
        (entry) => entry?.status === "completed"
      );

    return {
      marketIds,
      primaryMarketId,
      primarySummary,
      primaryState: (primarySummary?.state ?? "new") as NarrationStateValue,
      hasAnyActive,
      hasAnyReady,
      hasAnyReview,
      hasAnyFailed,
      hasSrt,
      hasTranslation,
    };
  };

  const counts = useMemo(() => {
    let readyAudio = 0;
    let needsReview = 0;
    let translated = 0;
    for (const task of allTasks) {
      const info = getTaskSummary(task);
      if (info.hasTranslation) translated += 1;
      if (info.hasAnyReady) readyAudio += 1;
      if (info.hasAnyReview) needsReview += 1;
    }
    return { readyAudio, needsReview, translated };
  }, [allTasks, narrationStates, selectedMarketId, generatingTtsKeys]);

  const filteredTasks = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return allTasks.filter((task) => {
      const info = getTaskSummary(task);

      if (statusFilter === "review" && !info.hasAnyReview) return false;
      if (statusFilter === "processing" && !info.hasAnyActive) return false;
      if (statusFilter === "ready" && !info.hasAnyReady) return false;
      if (
        statusFilter === "untranslated" &&
        (!info.hasSrt || info.hasTranslation)
      ) {
        return false;
      }
      if (statusFilter === "failed" && !info.hasAnyFailed) return false;

      if (sourceFilter !== "all" && task.sourceType !== sourceFilter) {
        return false;
      }
      if (!matchesMarketFilter(getTaskMarketIds(task), marketFilter)) {
        return false;
      }
      if (query && !task.fileName.toLowerCase().includes(query)) return false;
      return true;
    });
  }, [
    allTasks,
    statusFilter,
    sourceFilter,
    marketFilter,
    searchQuery,
    narrationStates,
    selectedMarketId,
    generatingTtsKeys,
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

  if (allTasks.length === 0) {
    return (
      <section className={EMPTY_STATE_CARD}>
        <p className="text-sm font-semibold text-primary">
          Chưa có video nào để tạo giọng đọc TTS
        </p>
        <p className="text-xs text-secondary">
          Hãy tách phụ đề (Bước 1) và dịch sang thị trường mục tiêu (Bước 2)
          trước khi tạo bản đọc.
        </p>
        <div className="flex items-center justify-center gap-2">
          <button type="button" onClick={onGoToSrtStep} className={BTN_PRIMARY}>
            Qua Bước 1 (Phụ đề SRT)
          </button>
          <button
            type="button"
            onClick={onGoToTranslateStep}
            className={BTN_SECONDARY}
          >
            Qua Bước 2 (Dịch thuật)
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
              {counts.readyAudio} đã có bản đọc
            </span>
            <span className={BADGE_AMBER}>
              {counts.needsReview} cần duyệt giọng
            </span>
            <span className={BADGE_NEUTRAL}>
              {counts.translated} đã dịch SRT
            </span>
          </div>
          <button
            type="button"
            onClick={onGoToTranslateStep}
            className={BTN_SECONDARY}
          >
            Qua Bước 2 (Dịch thuật)
          </button>
        </header>

        <VideoListToolbar
          tabs={TTS_FILTER_TABS}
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
                  const info = getTaskSummary(task);
                  const {
                    marketIds,
                    primaryMarketId,
                    primarySummary,
                    primaryState,
                    hasAnyActive,
                    hasSrt,
                    hasTranslation,
                  } = info;
                  const taskMarketIds = getTaskMarketIds(task);
                  const steps = task.pipelineSteps ?? ["srt"];
                  const isPending = Boolean(pendingTaskIds[task.id]);
                  const isSrtRunning = ACTIVE_SRT_STATUSES.has(task.status);
                  const isTranslating =
                    task.translateStatus === "translating" ||
                    task.translateStatus === "queued";

                  const primaryProgress = primarySummary?.progress;
                  const primaryPct =
                    primaryState === "ready"
                      ? 100
                      : primaryProgress && primaryProgress.total > 0
                      ? Math.min(
                          99,
                          Math.round(
                            (primaryProgress.completed / primaryProgress.total) *
                              100
                          )
                        )
                      : 0;
                  const hasSavedCheckpoint = Boolean(
                    primaryProgress &&
                      primaryProgress.total > 0 &&
                      primaryProgress.completed > 0
                  );
                  const hasProviderMismatch = Boolean(
                    primarySummary?.provider &&
                      ttsChoice &&
                      primarySummary.provider !==
                        providerForMarket(ttsChoice, primaryMarketId)
                  );

                  const canOpenDetail =
                    hasSrt && hasTranslation && Boolean(primaryMarketId);
                  const canDelete =
                    Boolean(onDeleteTask) &&
                    !isSrtRunning &&
                    !isTranslating &&
                    !hasAnyActive;

                  const ttsBadge = getUnifiedTtsStatusBadge(
                    primaryState,
                    primaryPct
                  );
                  const translateBadge = getUnifiedTranslateStatusBadge(
                    task.translateStatus,
                    task.translateProgressPct ?? 0
                  );

                  let runLabel = "Tạo giọng";
                  let runVariant: "primary" | "secondary" = "primary";
                  if (!hasSrt) {
                    runLabel = "Mở SRT";
                    runVariant = "secondary";
                  } else if (!hasTranslation) {
                    runLabel = "Mở Dịch";
                    runVariant = "secondary";
                  } else if (primaryState === "ready" || hasProviderMismatch) {
                    runLabel = "Tạo lại";
                    runVariant = "secondary";
                  } else if (primaryState === "failed") {
                    runLabel = hasSavedCheckpoint ? "Tiếp tục" : "Thử lại";
                  }

                  const handleRun = () => {
                    if (!hasSrt) {
                      onGoToSrtStep();
                      return;
                    }
                    if (!hasTranslation) {
                      onGoToTranslateStep();
                      return;
                    }
                    if (!primaryMarketId) return;
                    if (primaryState === "new") {
                      onSelectVideo(task, primaryMarketId);
                      return;
                    }
                    onGenerateTts?.(task, primaryMarketId, {
                      force: primaryState === "ready" || hasProviderMismatch,
                    });
                  };

                  return (
                    <tr
                      key={task.id}
                      data-task-id={task.id}
                      onClick={() => {
                        if (canOpenDetail) {
                          onSelectVideo(task, primaryMarketId);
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
                      />

                      <td className="py-3 px-3 align-middle">
                        <div className="space-y-1.5">
                          {!hasSrt ? (
                            <>
                              <StageStatusBadge
                                status={task.status}
                                label={getTaskStatusLabel(
                                  task.status,
                                  task.srtSourceEngine || task.asrProvider
                                )}
                              />
                              {isSrtRunning && (
                                <StageProgressBar
                                  ariaLabel={`Tiến độ xử lý ${task.fileName}`}
                                  progressPct={task.progressPct}
                                  status={task.status}
                                />
                              )}
                            </>
                          ) : !hasTranslation ? (
                            <span className={translateBadge.className}>
                              {translateBadge.label}
                            </span>
                          ) : marketIds.length > 1 ? (
                            <div className="space-y-1">
                              {marketIds.map((mid) => {
                                const m = marketById.get(mid);
                                const s = narrationStates[`${task.id}:${mid}`];
                                const st = s?.state ?? "new";
                                const p = s?.progress;
                                const pct =
                                  st === "ready"
                                    ? 100
                                    : p && p.total > 0
                                    ? Math.min(
                                        99,
                                        Math.round((p.completed / p.total) * 100)
                                      )
                                    : 0;

                                let barPct = 0;
                                let barColor = "bg-slate-400";
                                let rightText = "Chưa tạo";
                                let rightCls = "text-muted";

                                if (st === "ready") {
                                  barPct = 100;
                                  barColor = "bg-emerald-500";
                                  rightText = "100%";
                                  rightCls = "text-emerald-700 font-semibold";
                                } else if (st === "running") {
                                  barPct = Math.max(4, pct);
                                  barColor = "bg-accent";
                                  rightText =
                                    pct >= 99
                                      ? "MP3 99%"
                                      : p && p.total > 0
                                      ? `${p.completed}/${p.total}`
                                      : `${pct}%`;
                                  rightCls = "text-accent font-semibold";
                                } else if (st === "preparing") {
                                  barPct = 15;
                                  barColor = "bg-accent";
                                  rightText = "Phân tích";
                                  rightCls = "text-accent";
                                } else if (st === "queued") {
                                  barPct = 8;
                                  barColor = "bg-amber-500";
                                  rightText = "Chờ TTS";
                                  rightCls = "text-amber-700";
                                } else if (st === "review") {
                                  barPct = 50;
                                  barColor = "bg-amber-500";
                                  rightText = "Cần duyệt";
                                  rightCls = "text-amber-700";
                                } else if (st === "failed") {
                                  barPct = Math.max(10, pct);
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
                                    title={`Mở chi tiết giọng đọc [${m?.code || "?"}]`}
                                    onClick={() => onSelectVideo(task, mid)}
                                  />
                                );
                              })}
                            </div>
                          ) : (
                            <>
                              <span className={ttsBadge.className}>
                                {ttsBadge.label}
                              </span>
                              {(primaryState === "running" ||
                                primaryState === "queued" ||
                                primaryState === "preparing") && (
                                <div className="flex items-center gap-2">
                                  <div className={`flex-1 ${PROGRESS_TRACK}`}>
                                    <div
                                      className={`h-full rounded-full transition-all duration-300 ${
                                        primaryState === "queued"
                                          ? "bg-amber-500"
                                          : "bg-accent"
                                      }`}
                                      style={{
                                        width: `${Math.max(4, primaryPct)}%`,
                                      }}
                                    />
                                  </div>
                                  <span className="font-mono text-[10px] text-secondary tabular-nums w-12 text-right">
                                    {primaryProgress && primaryProgress.total > 0
                                      ? `${primaryProgress.completed}/${primaryProgress.total}`
                                      : `${primaryPct}%`}
                                  </span>
                                </div>
                              )}
                              {primaryState === "failed" && hasSavedCheckpoint && primaryProgress && (
                                <p className="text-[11px] text-amber-800 font-medium">
                                  Đã lưu {primaryProgress.completed}/
                                  {primaryProgress.total} câu ({primaryPct}%)
                                </p>
                              )}
                              {primarySummary?.message && (
                                <p
                                  className={ERROR_TEXT_SM}
                                  title={primarySummary.message}
                                >
                                  {primarySummary.message}
                                </p>
                              )}
                            </>
                          )}
                          {hasSrt && hasTranslation && ttsChoice && marketIds.length > 0 && (
                            <p className="text-[11px] text-secondary">
                              {describeProviders(
                                ttsChoice,
                                marketIds.map((mid) => ({
                                  id: mid,
                                  code: marketById.get(mid)?.code ?? "?",
                                  state: narrationStates[`${task.id}:${mid}`]?.state,
                                  provider: narrationStates[`${task.id}:${mid}`]?.provider,
                                }))
                              )}
                            </p>
                          )}
                        </div>
                      </td>

                      <RowActionGroup
                        videoName={task.fileName}
                        isActiveRunning={hasAnyActive}
                        runLabel={runLabel}
                        runVariant={runVariant}
                        runDisabled={
                          isPending ||
                          (hasSrt &&
                            hasTranslation &&
                            !canUseMarket(activeMarkets, primaryMarketId))
                        }
                        runTitle={
                          hasSrt &&
                          hasTranslation &&
                          primaryMarketId &&
                          !canUseMarket(activeMarkets, primaryMarketId)
                            ? lockedReason(activeMarkets, [primaryMarketId])
                            : undefined
                        }
                        onRun={handleRun}
                        cancelDisabled={isPending}
                        onCancel={() => onCancelTts?.(task)}
                        detailDisabled={!canOpenDetail}
                        detailTitle={
                          canOpenDetail
                            ? `Xem chi tiết giọng đọc ${task.fileName}`
                            : "Cần hoàn tất phụ đề và bản dịch trước"
                        }
                        onDetail={() => {
                          if (canOpenDetail) {
                            onSelectVideo(task, primaryMarketId);
                          }
                        }}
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
