import { useState } from "react";
import { DEFAULT_LIST_PAGE_SIZE, PaginationBar } from "../../../components/common/PaginationBar.tsx";
import {
  BADGE_ACCENT,
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BADGE_ROSE,
  BTN_DANGER,
  BTN_GHOST,
  BTN_PRIMARY,
  BTN_SECONDARY,
  ERROR_TEXT_SM,
  FILTER_PILL_ACTIVE,
  FILTER_PILL_INACTIVE,
  TABLE_CARD,
  TABLE_HEAD_ROW,
  TABLE_TOOLBAR,
  TOOLBAR_CONTROL,
} from "../../../components/ui/uiTokens.ts";
import type { Market } from "../../../types/market.ts";
import { MARKET_NOT_GRANTED, usableMarketIds } from "../../../utils/marketAccess.ts";
import { formatUsd } from "../../markets/components/marketsWorkspace/helpers.ts";
import { MarketCheckboxGroup } from "../../transvoice/components/MarketCheckboxGroup.tsx";
import { MarketProgressRow } from "../../transvoice/components/VideoListShared.tsx";
import {
  deriveJobStatus,
  filterJobs,
  marketsToTranslate,
  type OverallStatus,
  type SrtJob,
  type SrtJobFilter,
  type SrtJobMarket,
} from "../srtJobs.ts";

const FILTERS: ReadonlyArray<{ id: SrtJobFilter; label: string }> = [
  { id: "all", label: "Tất cả" },
  { id: "new", label: "Chưa dịch" },
  { id: "running", label: "Đang dịch" },
  { id: "completed", label: "Đã xong" },
  { id: "failed", label: "Lỗi" },
  { id: "stopped", label: "Đã dừng" },
];

const STATUS_BADGES: Record<OverallStatus, { label: string; className: string }> = {
  new: { label: "Chưa dịch", className: BADGE_NEUTRAL },
  running: { label: "Đang dịch", className: BADGE_ACCENT },
  completed: { label: "Đã xong", className: BADGE_EMERALD },
  failed: { label: "Lỗi", className: BADGE_ROSE },
  stopped: { label: "Đã dừng", className: BADGE_AMBER },
};

function marketProgress(market: SrtJobMarket): { text: string; bar: string } {
  switch (market.status) {
    case "completed":
      return { text: "100%", bar: "bg-emerald-500" };
    case "failed":
      return { text: "Lỗi", bar: "bg-rose-500" };
    case "queued":
      return { text: "Chờ dịch", bar: "bg-accent" };
    case "stopping":
      return { text: "Đang dừng", bar: "bg-border-strong" };
    case "idle":
      return { text: "Đã dừng", bar: "bg-border-strong" };
    default:
      return { text: `${market.progressPct}%`, bar: "bg-accent" };
  }
}

// Keeps ticks that were not translated yet while the user visits another page.
let savedDrafts: Record<string, string[]> = {};

interface SrtJobTableProps {
  jobs: SrtJob[];
  markets: Market[];
  isLoading: boolean;
  busyIds: ReadonlySet<string>;
  onOpen: (job: SrtJob, marketCode: string | null) => void;
  onDownload: (job: SrtJob, marketCodes: string[]) => void;
  onTranslate: (job: SrtJob, marketIds: string[]) => void;
  onCancel: (job: SrtJob) => void;
  onDelete: (job: SrtJob) => void;
}

export function SrtJobTable({
  jobs,
  markets,
  isLoading,
  busyIds,
  onOpen,
  onDownload,
  onTranslate,
  onCancel,
  onDelete,
}: SrtJobTableProps) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<SrtJobFilter>("all");
  const [page, setPage] = useState(1);
  const [drafts, setDraftState] = useState(savedDrafts);
  const setDraft = (jobId: string, marketIds: string[] | null) => {
    const { [jobId]: _old, ...rest } = savedDrafts;
    savedDrafts = marketIds ? { ...rest, [jobId]: marketIds } : rest;
    setDraftState(savedDrafts);
  };

  const filtered = filterJobs(jobs, query, filter);
  const pageCount = Math.max(1, Math.ceil(filtered.length / DEFAULT_LIST_PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const visible = filtered.slice((safePage - 1) * DEFAULT_LIST_PAGE_SIZE, safePage * DEFAULT_LIST_PAGE_SIZE);

  return (
    <section aria-label="Danh sách file SRT" className={TABLE_CARD}>
      <div className={TABLE_TOOLBAR}>
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Lọc theo trạng thái">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={filter === item.id}
              onClick={() => {
                setFilter(item.id);
                setPage(1);
              }}
              className={filter === item.id ? FILTER_PILL_ACTIVE : FILTER_PILL_INACTIVE}
            >
              {item.label}
            </button>
          ))}
        </div>
        <input
          type="search"
          value={query}
          placeholder="Tìm theo tên file"
          aria-label="Tìm theo tên file"
          onChange={(e) => {
            setQuery(e.target.value);
            setPage(1);
          }}
          className={`${TOOLBAR_CONTROL} w-56`}
        />
      </div>

      {visible.length === 0 ? (
        <p className="p-8 text-center text-xs text-secondary">
          {isLoading
            ? "Đang tải danh sách..."
            : jobs.length === 0
              ? "Chưa có file SRT nào."
              : "Không có file phù hợp."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1080px] table-fixed text-left border-collapse">
            <thead>
              <tr className={TABLE_HEAD_ROW}>
                <th className="px-5 py-2.5 w-[15%]">Tên file</th>
                <th className="px-3 py-2.5 w-[7%] text-right">Số câu</th>
                <th className="px-3 py-2.5 w-[14%]">Thị trường</th>
                <th className="px-3 py-2.5 w-[10%]">Trạng thái</th>
                <th className="px-3 py-2.5 w-[16%]">Tiến độ</th>
                <th className="px-3 py-2.5 w-[7%] text-right">Chi phí</th>
                <th className="px-5 py-2.5 w-[31%] text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {visible.map((job) => {
                const status = deriveJobStatus(job);
                const badge = STATUS_BADGES[status];
                const isBusy = busyIds.has(job.id);
                const cost = job.markets.reduce((sum, m) => sum + m.costUsd, 0);
                const done = job.markets.filter((m) => m.hasOutput);
                const known = job.markets.map((m) => m.marketId);
                // A market switched off since then cannot be ticked or translated any more.
                const selected = (drafts[job.id] ?? known).filter((id) => markets.some((m) => m.id === id));
                const targets = marketsToTranslate(job, usableMarketIds(markets, selected));
                const isRetry = targets.every((id) => known.includes(id));
                const canStop = job.markets.some((m) => m.status === "queued" || m.status === "translating");
                return (
                  <tr key={job.id} className="align-top">
                    <td className="px-5 py-3">
                      <p className="text-xs font-semibold text-primary truncate" title={job.fileName}>
                        {job.fileName}
                      </p>
                      <p className="text-[11px] text-muted mt-0.5">
                        {new Date(job.createdAt).toLocaleString("vi-VN", {
                          dateStyle: "short",
                          timeStyle: "short",
                        })}
                      </p>
                    </td>
                    <td className="px-3 py-3 text-xs text-primary text-right tabular-nums">
                      {job.cueCount.toLocaleString("vi-VN")}
                    </td>
                    <td className="px-3 py-3">
                      <MarketCheckboxGroup
                        markets={markets}
                        selectedIds={selected}
                        disabled={isBusy || status === "running"}
                        ariaLabel={`Chọn thị trường cho ${job.fileName}`}
                        onChange={(ids) => setDraft(job.id, ids)}
                      />
                    </td>
                    <td className="px-3 py-3">
                      <span className={badge.className}>{badge.label}</span>
                    </td>
                    <td className="px-3 py-3 space-y-1">
                      {job.markets.map((market) => {
                        const { text, bar } = marketProgress(market);
                        return (
                          <div key={market.marketId}>
                            <MarketProgressRow
                              code={market.marketCode}
                              barPct={market.progressPct}
                              barColorClass={bar}
                              rightText={text}
                              title={`Xem bản dịch ${market.marketCode}`}
                              onClick={() => onOpen(job, market.marketCode)}
                            />
                            {market.errorMessage && (
                              <p className={ERROR_TEXT_SM} title={market.errorMessage}>
                                {market.errorMessage}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </td>
                    <td
                      className="px-3 py-3 text-xs text-primary text-right font-mono tabular-nums"
                      title={job.markets
                        .filter((m) => m.costUsd > 0)
                        .map((m) => `${m.marketCode}: ${formatUsd(m.costUsd)}`)
                        .join("\n")}
                    >
                      {cost > 0 ? formatUsd(cost) : "—"}
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {status === "running" ? (
                          <button
                            type="button"
                            disabled={isBusy || !canStop}
                            onClick={() => onCancel(job)}
                            className={BTN_SECONDARY}
                          >
                            {canStop ? "Dừng" : "Đang dừng..."}
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={isBusy || targets.length === 0}
                            title={
                              targets.length > 0
                                ? undefined
                                : selected.length > 0
                                  ? MARKET_NOT_GRANTED
                                  : "Chọn thị trường trước khi dịch"
                            }
                            onClick={() => {
                              setDraft(job.id, null);
                              onTranslate(job, targets);
                            }}
                            className={BTN_PRIMARY}
                          >
                            {status !== "new" && isRetry ? "Dịch lại" : "Dịch"}
                          </button>
                        )}
                        <button type="button" onClick={() => onOpen(job, null)} className={BTN_GHOST}>
                          Xem chi tiết
                        </button>
                        <button
                          type="button"
                          disabled={isBusy || done.length === 0}
                          onClick={() => onDownload(job, done.map((m) => m.marketCode))}
                          className={BTN_GHOST}
                        >
                          Tải về
                        </button>
                        <button
                          type="button"
                          disabled={isBusy || status === "running"}
                          title={status === "running" ? "Dừng dịch trước khi xóa" : undefined}
                          onClick={() => onDelete(job)}
                          className={BTN_DANGER}
                        >
                          Xóa
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <PaginationBar page={safePage} totalItems={filtered.length} itemLabel="file" onPageChange={setPage} />
    </section>
  );
}
