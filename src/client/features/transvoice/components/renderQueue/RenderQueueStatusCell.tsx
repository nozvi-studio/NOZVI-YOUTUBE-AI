import type { Market } from "../../../../types/market.ts";
import type { RenderJobSummary } from "../../../../types/render.ts";
import type { DubTask } from "../../../../types/transvoice.ts";
import {
  formatFileSize,
  getTaskStatusLabel,
} from "../../../../utils/transvoiceLabels.ts";
import {
  ERROR_TEXT_SM,
  PROGRESS_TRACK,
} from "../../../../components/ui/uiTokens.ts";
import { StageProgressBar } from "../StageProgressBar.tsx";
import { StageStatusBadge } from "../StageStatusBadge.tsx";
import {
  MarketProgressRow,
  getUnifiedRenderStatusBadge,
} from "../VideoListShared.tsx";
import type { RenderQueueTaskInfo } from "../../hooks/useRenderQueueTasks.ts";
import {
  ACTIVE_RENDER_STATES,
  ACTIVE_SRT_STATUSES,
} from "./renderQueueConstants.ts";

interface RenderQueueStatusCellProps {
  task: DubTask;
  marketIds: RenderQueueTaskInfo["marketIds"];
  jobs: RenderQueueTaskInfo["jobs"];
  marketById: Map<string, Market>;
  primaryBadge: ReturnType<typeof getUnifiedRenderStatusBadge>;
  primaryJob: RenderJobSummary | undefined;
  firstError: string | null;
  readyNotice: string | null;
  readyTtsMarkets: string[];
  getAccessToken?: () => Promise<string | null>;
  onPreviewVideo: (task: DubTask, marketId: string) => void;
  onQuickPreview: (value: { task: DubTask; marketIds: string[] }) => void;
}

export function RenderQueueStatusCell({
  task,
  marketIds,
  jobs,
  marketById,
  primaryBadge,
  primaryJob,
  firstError,
  readyNotice,
  readyTtsMarkets,
  getAccessToken,
  onPreviewVideo,
  onQuickPreview,
}: RenderQueueStatusCellProps) {
  const hasSrt = task.status === "completed";
  const isSrtRunning = ACTIVE_SRT_STATUSES.has(task.status);

  return (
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
        ) : marketIds.length > 1 ? (
          <div className="space-y-1">
            {jobs.map(({ marketId, job, narr }) => {
              const m = marketById.get(marketId);
              const st = job?.state;
              const pct = job?.progressPct ?? 0;

              let barPct = 0;
              let barColor = "bg-slate-400";
              let rightText = "Chưa TTS";
              let rightCls = "text-muted";

              if (st === "ready") {
                barPct = 100;
                barColor = "bg-emerald-500";
                rightText = job?.fileSize
                  ? formatFileSize(job.fileSize)
                  : "Xong";
                rightCls = "text-emerald-700 font-semibold";
              } else if (
                st === "separating" ||
                st === "mixing"
              ) {
                barPct = Math.max(4, pct);
                barColor = "bg-accent";
                rightText = `${pct}%`;
                rightCls = "text-accent font-semibold";
              } else if (st === "queued") {
                barPct = 8;
                barColor = "bg-amber-500";
                rightText = "Chờ";
                rightCls = "text-amber-700";
              } else if (st === "failed") {
                barPct = 100;
                barColor = "bg-rose-500";
                rightText = "Lỗi";
                rightCls = "text-rose-700 font-semibold";
              } else if (narr?.state === "ready") {
                barPct = 0;
                barColor = "bg-amber-500";
                rightText = "Sẵn sàng";
                rightCls = "text-amber-700";
              }

              return (
                <MarketProgressRow
                  key={marketId}
                  code={m?.code || "?"}
                  barPct={barPct}
                  barColorClass={barColor}
                  rightText={rightText}
                  rightTextClass={rightCls}
                  title={
                    st === "ready"
                      ? `Xem chi tiết video [${m?.code || "?"}]`
                      : undefined
                  }
                  onClick={
                    st === "ready"
                      ? () => onPreviewVideo(task, marketId)
                      : undefined
                  }
                />
              );
            })}
          </div>
        ) : (
          <>
            <div className="flex items-center gap-2">
              <span className={primaryBadge.className}>
                {primaryBadge.label}
              </span>
              {primaryJob?.state === "ready" &&
                primaryJob.fileSize && (
                  <span className="font-mono text-[10px] text-secondary tabular-nums">
                    {formatFileSize(primaryJob.fileSize)}
                  </span>
                )}
            </div>

            {primaryJob &&
              ACTIVE_RENDER_STATES.has(primaryJob.state) && (
                <div className="flex items-center gap-2">
                  <div className={`flex-1 ${PROGRESS_TRACK}`}>
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        primaryJob.state === "queued"
                          ? "bg-amber-500"
                          : "bg-accent"
                      }`}
                      style={{
                        width: `${Math.max(
                          4,
                          primaryJob.progressPct ?? 0
                        )}%`,
                      }}
                    />
                  </div>
                  <span className="font-mono text-[10px] text-secondary tabular-nums w-9 text-right">
                    {primaryJob.progressPct ?? 0}%
                  </span>
                </div>
              )}
          </>
        )}

        {firstError && (
          <p className={ERROR_TEXT_SM} title={firstError}>
            {firstError}
          </p>
        )}

        {readyNotice && (
          <p
            className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-2 py-0.5"
            title={readyNotice}
          >
            {readyNotice}
          </p>
        )}

        {getAccessToken && readyTtsMarkets.length > 0 && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onQuickPreview({
                task,
                marketIds: readyTtsMarkets,
              });
            }}
            title={`Xem nhanh 10 giây ${task.fileName} trước khi render`}
            className="text-[11px] font-semibold text-accent hover:underline"
          >
            Xem nhanh 10s
          </button>
        )}
      </div>
    </td>
  );
}
