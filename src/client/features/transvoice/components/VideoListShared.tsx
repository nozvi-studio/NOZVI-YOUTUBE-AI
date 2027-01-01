import type { ReactNode } from "react";
import type { Market } from "../../../types/market.ts";
import type {
  DubTask,
  PipelineStepKey,
  SrtSourceEngine,
  VideoSourceType,
} from "../../../types/transvoice.ts";
import {
  formatFileSize,
  getSourceTypeLabel,
  getTaskMarketIds,
  sanitizeLocalFolderName,
} from "../../../utils/transvoiceLabels.ts";
import { selectableMarkets } from "../../../utils/marketAccess.ts";
import { MarketCheckboxGroup } from "./MarketCheckboxGroup.tsx";
import {
  BADGE_ACCENT,
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BADGE_ROSE,
  BTN_ACTION_DELETE,
  BTN_ACTION_DETAIL,
  BTN_ACTION_RUN,
  BTN_DANGER,
  BTN_PRIMARY,
  BTN_SECONDARY,
  FILTER_PILL_ACTIVE,
  FILTER_PILL_INACTIVE,
  PROGRESS_TRACK,
  TABLE_HEAD_ROW,
  TABLE_TOOLBAR,
  TOOLBAR_CONTROL,
  RENDER_TABLE_COLS,
  VIDEO_TABLE_COLS,
} from "../../../components/ui/uiTokens.ts";

export interface StatusFilterTab<T extends string = string> {
  key: T;
  label: string;
}

export interface UnifiedBadgeSpec {
  label: string;
  className: string;
}

export interface SrtSourceEngineBadgeSpec extends UnifiedBadgeSpec {
  title: string;
  isFallback: boolean;
}

/** Badge for the engine that actually produced the Step 1 SRT (real backend metadata only). */
export function getSrtSourceEngineBadge(
  engine: SrtSourceEngine | null | undefined
): SrtSourceEngineBadgeSpec | null {
  switch (engine) {
    case "hardsub_ocr":
      return {
        label: "Đọc chữ trên hình",
        className: BADGE_NEUTRAL,
        title: "Phụ đề được tạo bằng cách đọc chữ cứng trên khung hình",
        isFallback: false,
      };
    case "hybrid_ocr":
      return {
        label: "Chữ trên hình + giọng nói",
        className: BADGE_NEUTRAL,
        title:
          "Phụ đề kết hợp chữ cứng trên khung hình và nhận dạng giọng nói cho đoạn không có chữ",
        isFallback: false,
      };
    case "ocr_fallback_asr":
      return {
        label: "Đã chuyển sang nhận dạng giọng nói",
        className: BADGE_AMBER,
        title:
          "Không đọc được chữ trên hình nên hệ thống đã tạo phụ đề bằng faster-whisper. Hãy kiểm tra lại phụ đề.",
        isFallback: true,
      };
    case "groq":
      return {
        label: "Giọng nói (Groq)",
        className: BADGE_NEUTRAL,
        title: "Phụ đề được tạo bằng nhận dạng giọng nói Groq",
        isFallback: false,
      };
    case "faster_whisper":
      return {
        label: "Giọng nói",
        className: BADGE_NEUTRAL,
        title: "Phụ đề được tạo bằng nhận dạng giọng nói faster-whisper",
        isFallback: false,
      };
    default:
      return null;
  }
}

export function sortTasksNewestFirst(tasks: DubTask[]): DubTask[] {
  return [...tasks].sort((a, b) => {
    const ta = new Date(a.createdAt || 0).getTime();
    const tb = new Date(b.createdAt || 0).getTime();
    return tb - ta;
  });
}

export function matchesMarketFilter(
  marketIds: string[],
  marketFilter: string
): boolean {
  if (marketFilter === "all") return true;
  if (marketFilter === "unassigned") return marketIds.length === 0;
  return marketIds.includes(marketFilter);
}

export function computeNextPipelineSteps(
  currentSteps: PipelineStepKey[] | undefined,
  step: "translate" | "tts"
): PipelineStepKey[] {
  const set = new Set<PipelineStepKey>(
    currentSteps && currentSteps.length > 0 ? currentSteps : ["srt"]
  );
  set.add("srt");

  if (step === "translate") {
    if (set.has("translate")) {
      set.delete("translate");
      set.delete("tts");
      set.delete("render");
    } else {
      set.add("translate");
    }
  } else {
    if (set.has("tts") || set.has("render")) {
      set.delete("tts");
      set.delete("render");
    } else {
      set.add("translate");
      set.add("tts");
      set.add("render");
    }
  }

  return Array.from(set);
}

export function getUnifiedTranslateStatusBadge(
  status?: string | null,
  progressPct = 0
): UnifiedBadgeSpec {
  if (status === "completed") {
    return { label: "Đã dịch SRT", className: BADGE_EMERALD };
  }
  if (status === "translating") {
    return { label: `Đang dịch ${progressPct}%`, className: BADGE_ACCENT };
  }
  if (status === "queued") {
    return { label: "Chờ dịch", className: BADGE_AMBER };
  }
  if (status === "failed") {
    return { label: "Lỗi dịch", className: BADGE_ROSE };
  }
  return { label: "Chưa dịch", className: BADGE_NEUTRAL };
}

export function getUnifiedTtsStatusBadge(
  state: string,
  progressPct = 0
): UnifiedBadgeSpec {
  if (state === "ready") {
    return { label: "Đã có bản đọc", className: BADGE_EMERALD };
  }
  if (state === "running") {
    return { label: `Đang tạo giọng ${progressPct}%`, className: BADGE_ACCENT };
  }
  if (state === "queued") {
    return { label: "Chờ tạo giọng", className: BADGE_AMBER };
  }
  if (state === "preparing") {
    return { label: "Đang phân tích", className: BADGE_ACCENT };
  }
  if (state === "review") {
    return { label: "Cần duyệt giọng", className: BADGE_AMBER };
  }
  if (state === "failed") {
    return { label: "Lỗi tạo giọng", className: BADGE_ROSE };
  }
  return { label: "Chưa tạo giọng", className: BADGE_NEUTRAL };
}

export function getUnifiedRenderStatusBadge(
  jobState: string | undefined,
  progressPct: number,
  narrState: string | undefined,
  stage?: string | null
): UnifiedBadgeSpec {
  if (jobState === "ready") {
    return { label: "Đã xuất video", className: BADGE_EMERALD };
  }
  if (jobState === "separating") {
    return { label: `Tách giọng gốc ${progressPct}%`, className: BADGE_ACCENT };
  }
  if (jobState === "mixing") {
    if (stage === "inpainting") {
      return { label: `Xóa phụ đề AI ${progressPct}%`, className: BADGE_ACCENT };
    }
    return { label: `Ghép video ${progressPct}%`, className: BADGE_ACCENT };
  }
  if (jobState === "queued") {
    return { label: "Chờ render", className: BADGE_AMBER };
  }
  if (jobState === "failed") {
    return { label: "Lỗi render", className: BADGE_ROSE };
  }
  if (narrState === "ready") {
    return { label: "Sẵn sàng render", className: BADGE_AMBER };
  }
  if (narrState === "running") {
    return { label: "Đang tạo giọng", className: BADGE_ACCENT };
  }
  if (narrState === "queued") {
    return { label: "Chờ tạo giọng", className: BADGE_AMBER };
  }
  if (narrState === "preparing") {
    return { label: "Đang phân tích", className: BADGE_ACCENT };
  }
  return { label: "Chưa có giọng đọc", className: BADGE_NEUTRAL };
}

export function VideoTableColGroup({
  withChoices = false,
}: {
  withChoices?: boolean;
}) {
  const cols = withChoices ? RENDER_TABLE_COLS : VIDEO_TABLE_COLS;
  return (
    <colgroup>
      <col className={cols.video} />
      <col className={cols.source} />
      <col className={cols.steps} />
      <col className={cols.status} />
      <col className={cols.actions} />
    </colgroup>
  );
}

export function VideoTableHeader() {
  return (
    <thead>
      <tr className={TABLE_HEAD_ROW}>
        <th scope="col" className="py-2.5 px-5 font-semibold">
          Video
        </th>
        <th scope="col" className="py-2.5 px-3 font-semibold">
          Nguồn &amp; File
        </th>
        <th scope="col" className="py-2.5 px-3 font-semibold">
          Bước xử lý
        </th>
        <th scope="col" className="py-2.5 px-3 font-semibold">
          Trạng thái
        </th>
        <th scope="col" className="py-2.5 px-5 font-semibold text-right">
          Thao tác
        </th>
      </tr>
    </thead>
  );
}

interface VideoListToolbarProps<T extends string> {
  tabs: readonly StatusFilterTab<T>[];
  activeTab: T;
  onChangeTab: (tab: T) => void;
  sourceFilter: "all" | VideoSourceType;
  onChangeSourceFilter: (value: "all" | VideoSourceType) => void;
  marketFilter: string;
  onChangeMarketFilter: (value: string) => void;
  activeMarkets: Market[];
  searchQuery: string;
  onChangeSearchQuery: (value: string) => void;
}

export function VideoListToolbar<T extends string>({
  tabs,
  activeTab,
  onChangeTab,
  sourceFilter,
  onChangeSourceFilter,
  marketFilter,
  onChangeMarketFilter,
  activeMarkets,
  searchQuery,
  onChangeSearchQuery,
}: VideoListToolbarProps<T>) {
  return (
    <div className={TABLE_TOOLBAR}>
      <div className="flex flex-wrap items-center gap-1.5">
        {tabs.map((tab) => {
          const isSelected = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => onChangeTab(tab.key)}
              className={isSelected ? FILTER_PILL_ACTIVE : FILTER_PILL_INACTIVE}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
        <select
          aria-label="Lọc theo nguồn video"
          value={sourceFilter}
          onChange={(e) =>
            onChangeSourceFilter(e.target.value as "all" | VideoSourceType)
          }
          className={TOOLBAR_CONTROL}
        >
          <option value="all">Tất cả nguồn</option>
          <option value="upload">Tải từ máy</option>
          <option value="gdrive">Google Drive</option>
        </select>
        <select
          aria-label="Lọc theo thị trường"
          value={marketFilter}
          onChange={(e) => onChangeMarketFilter(e.target.value)}
          className={TOOLBAR_CONTROL}
        >
          <option value="all">Tất cả thị trường</option>
          <option value="unassigned">Chưa gán thị trường</option>
          {selectableMarkets(activeMarkets, [marketFilter]).map((market) => (
            <option key={market.id} value={market.id}>
              [{market.code}] {market.name}
            </option>
          ))}
        </select>
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => onChangeSearchQuery(e.target.value)}
          placeholder="Tìm theo tên video..."
          className={`${TOOLBAR_CONTROL} flex-1 sm:w-52`}
        />
      </div>
    </div>
  );
}

interface VideoInfoCellProps {
  fileName: string;
  isEditing?: boolean;
  editingValue?: string;
  onEditingValueChange?: (value: string) => void;
  onSaveRename?: () => void;
  onCancelRename?: () => void;
  canRename?: boolean;
  onStartRename?: () => void;
}

export function VideoInfoCell({
  fileName,
  isEditing = false,
  editingValue = "",
  onEditingValueChange,
  onSaveRename,
  onCancelRename,
  canRename = false,
  onStartRename,
}: VideoInfoCellProps) {
  return (
    <td className="py-3 px-5 align-middle">
      {isEditing ? (
        <div
          className="flex items-center gap-1.5"
          onClick={(e) => e.stopPropagation()}
        >
          <input
            type="text"
            value={editingValue}
            onChange={(e) => onEditingValueChange?.(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") onSaveRename?.();
              if (e.key === "Escape") onCancelRename?.();
            }}
            className="flex-1 min-w-0 h-8 px-2.5 rounded-lg bg-canvas border border-accent text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            autoFocus
          />
          <button
            type="button"
            onClick={onSaveRename}
            className="h-8 px-2.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold shrink-0 cursor-pointer"
          >
            Lưu
          </button>
          <button
            type="button"
            onClick={onCancelRename}
            className="h-8 px-2 rounded-lg bg-canvas hover:bg-elevated text-secondary text-xs border border-subtle shrink-0 cursor-pointer"
          >
            Hủy
          </button>
        </div>
      ) : (
        <div className="flex items-center gap-1.5 min-w-0 group/title">
          <p className="font-semibold text-primary truncate" title={fileName}>
            {fileName}
          </p>
          {canRename && onStartRename ? (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onStartRename();
              }}
              aria-label={`Đổi tên ${fileName}`}
              title="Đổi tên video"
              className="opacity-0 group-hover/title:opacity-100 focus:opacity-100 shrink-0 px-1.5 py-0.5 rounded text-[11px] font-medium text-secondary hover:text-primary hover:bg-elevated border border-transparent hover:border-subtle transition-all cursor-pointer"
            >
              Đổi tên
            </button>
          ) : null}
        </div>
      )}
    </td>
  );
}

interface VideoSourceCellProps {
  sourceType: VideoSourceType;
  fileSize?: number | null;
  fileName: string;
  resolvedFolderId?: string | null;
}

export function VideoSourceCell({
  sourceType,
  fileSize,
  fileName,
  resolvedFolderId,
}: VideoSourceCellProps) {
  const folderName =
    resolvedFolderId || sanitizeLocalFolderName(fileName);
  return (
    <td className="py-3 px-3 align-middle">
      <p className="text-[11px] text-primary font-medium truncate">
        {getSourceTypeLabel(sourceType)}
        {fileSize ? ` · ${formatFileSize(fileSize)}` : ""}
      </p>
      <p
        className="text-[10px] font-mono text-muted truncate mt-0.5"
        title={`data/${folderName}`}
      >
        data/{folderName}
      </p>
    </td>
  );
}

interface PipelineStepsCellProps {
  steps: PipelineStepKey[];
  selectedMarketIds: string[];
  activeMarkets: Market[];
  disabled?: boolean;
  stepsDisabled?: boolean;
  marketsDisabled?: boolean;
  onToggleStep: (step: "translate" | "tts") => void;
  onChangeMarkets: (nextIds: string[]) => void;
  marketAriaLabel?: string;
  extraControls?: ReactNode;
}

export function PipelineStepsCell({
  steps,
  selectedMarketIds,
  activeMarkets,
  disabled = false,
  stepsDisabled = false,
  marketsDisabled = false,
  onToggleStep,
  onChangeMarkets,
  marketAriaLabel = "Chọn thị trường mục tiêu",
  extraControls,
}: PipelineStepsCellProps) {
  const hasTranslate = steps.includes("translate");
  const hasTts = steps.includes("tts") || steps.includes("render");
  const isStepDisabled = disabled || stepsDisabled;
  const isMarketDisabled = disabled || marketsDisabled;

  return (
    <td
      className="py-3 px-3 align-middle"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="space-y-1.5">
        <div className="flex items-center gap-2.5 text-[11px] font-medium text-secondary">
          <label className="inline-flex items-center gap-1 opacity-60 cursor-not-allowed">
            <input
              type="checkbox"
              checked
              disabled
              className="rounded border-subtle accent-indigo-600"
            />
            <span>SRT</span>
          </label>
          <label
            className={`inline-flex items-center gap-1 ${
              isStepDisabled
                ? "opacity-50 cursor-not-allowed"
                : "cursor-pointer hover:text-primary"
            }`}
          >
            <input
              type="checkbox"
              checked={hasTranslate}
              disabled={isStepDisabled}
              onChange={() => onToggleStep("translate")}
              className="rounded border-subtle accent-indigo-600"
            />
            <span>Dịch</span>
          </label>
          <label
            className={`inline-flex items-center gap-1 ${
              isStepDisabled
                ? "opacity-50 cursor-not-allowed"
                : "cursor-pointer hover:text-primary"
            }`}
          >
            <input
              type="checkbox"
              checked={hasTts}
              disabled={isStepDisabled}
              onChange={() => onToggleStep("tts")}
              className="rounded border-subtle accent-indigo-600"
            />
            <span>TTS</span>
          </label>
        </div>

        <MarketCheckboxGroup
          markets={activeMarkets}
          selectedIds={selectedMarketIds}
          disabled={isMarketDisabled}
          onChange={onChangeMarkets}
          ariaLabel={marketAriaLabel}
        />

        {extraControls}
      </div>
    </td>
  );
}

interface MarketProgressRowProps {
  code: string;
  barPct: number;
  barColorClass: string;
  rightText: string;
  rightTextClass?: string;
  title?: string;
  onClick?: () => void;
}

export function MarketProgressRow({
  code,
  barPct,
  barColorClass,
  rightText,
  rightTextClass = "text-secondary",
  title,
  onClick,
}: MarketProgressRowProps) {
  const clampedPct = Math.max(0, Math.min(100, barPct));
  const inner = (
    <>
      <span className="font-mono text-[10px] font-bold text-primary w-8 shrink-0 truncate">
        {code}
      </span>
      <div className={`flex-1 ${PROGRESS_TRACK}`}>
        <div
          className={`h-full rounded-full transition-all duration-300 ${barColorClass}`}
          style={{ width: `${clampedPct}%` }}
        />
      </div>
      <span
        className={`font-mono text-[10px] tabular-nums w-16 text-right shrink-0 truncate ${rightTextClass}`}
      >
        {rightText}
      </span>
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onClick();
        }}
        title={title}
        className="w-full flex items-center gap-1.5 text-left hover:bg-canvas/80 rounded px-1 py-0.5 -mx-1 transition-colors cursor-pointer"
      >
        {inner}
      </button>
    );
  }

  return (
    <div className="flex items-center gap-1.5" title={title}>
      {inner}
    </div>
  );
}

export interface RowActionGroupProps {
  videoName: string;
  isActiveRunning: boolean;
  runLabel: string;
  runTitle?: string;
  runDisabled?: boolean;
  runVariant?: "primary" | "secondary";
  onRun: () => void;
  cancelLabel?: string;
  cancelTitle?: string;
  cancelDisabled?: boolean;
  onCancel?: () => void;
  detailLabel?: string;
  detailTitle?: string;
  detailDisabled?: boolean;
  onDetail: () => void;
  deleteTitle?: string;
  deleteDisabled?: boolean;
  onDelete: () => void;
}

export function RowActionGroup({
  videoName,
  isActiveRunning,
  runLabel,
  runTitle,
  runDisabled = false,
  runVariant = "primary",
  onRun,
  cancelLabel = "Hủy",
  cancelTitle,
  cancelDisabled = false,
  onCancel,
  detailLabel = "Xem chi tiết",
  detailTitle,
  detailDisabled = false,
  onDetail,
  deleteTitle,
  deleteDisabled = false,
  onDelete,
}: RowActionGroupProps) {
  return (
    <td
      className="py-3 px-5 align-middle text-right whitespace-nowrap"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="inline-flex items-center justify-end gap-1.5">
        {isActiveRunning && onCancel ? (
          <button
            type="button"
            onClick={onCancel}
            disabled={cancelDisabled}
            title={cancelTitle || `Hủy tiến trình ${videoName}`}
            aria-label={`${cancelLabel} ${videoName}`}
            className={`${BTN_DANGER} ${BTN_ACTION_RUN}`}
          >
            {cancelLabel}
          </button>
        ) : (
          <button
            type="button"
            onClick={onRun}
            disabled={runDisabled}
            title={runTitle || `${runLabel} ${videoName}`}
            aria-label={`${runLabel} ${videoName}`}
            className={`${
              runVariant === "secondary" ? BTN_SECONDARY : BTN_PRIMARY
            } ${BTN_ACTION_RUN}`}
          >
            {runLabel}
          </button>
        )}

        <button
          type="button"
          onClick={onDetail}
          disabled={detailDisabled}
          title={detailTitle || `Xem chi tiết ${videoName}`}
          aria-label={`${detailLabel} ${videoName}`}
          className={`${BTN_SECONDARY} ${BTN_ACTION_DETAIL}`}
        >
          {detailLabel}
        </button>

        <button
          type="button"
          onClick={onDelete}
          disabled={deleteDisabled}
          title={deleteTitle || `Xóa ${videoName}`}
          aria-label={`Xóa ${videoName}`}
          className={`${BTN_DANGER} ${BTN_ACTION_DELETE}`}
        >
          Xóa
        </button>
      </div>
    </td>
  );
}

export function filterKnownMarketIds(
  ids: string[],
  knownMarkets?: ReadonlyMap<string, Market> | readonly Market[]
): string[] {
  if (!knownMarkets) return ids;
  if (Array.isArray(knownMarkets)) {
    if (knownMarkets.length === 0) return ids;
    const set = new Set(knownMarkets.map((m) => m.id));
    return ids.filter((id) => set.has(id));
  }
  const map = knownMarkets as ReadonlyMap<string, Market>;
  if (map.size === 0) return ids;
  return ids.filter((id) => map.has(id));
}

export function getTaskEffectiveMarketIds(
  task: DubTask,
  fallbackMarketId?: string,
  knownMarkets?: ReadonlyMap<string, Market> | readonly Market[]
): string[] {
  const ids = filterKnownMarketIds(getTaskMarketIds(task), knownMarkets);
  if (ids.length > 0) return ids;
  if (fallbackMarketId) {
    const filteredFallback = filterKnownMarketIds(
      [fallbackMarketId],
      knownMarkets
    );
    if (filteredFallback.length > 0) return filteredFallback;
  }
  return [];
}
