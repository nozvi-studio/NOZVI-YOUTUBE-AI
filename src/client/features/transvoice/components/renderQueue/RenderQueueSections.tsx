import type { RenderSubtitleConfig } from "../../../../types/render.ts";
import { formatRenderConfigSummary } from "../../../../utils/renderConfigStorage.ts";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BTN_PRIMARY,
  BTN_SECONDARY,
  EMPTY_STATE_CARD,
  TABLE_CARD_HEADER,
} from "../../../../components/ui/uiTokens.ts";

interface RenderQueueEmptyStateProps {
  onGoToTtsStep: () => void;
}

export function RenderQueueEmptyState({
  onGoToTtsStep,
}: RenderQueueEmptyStateProps) {
  return (
    <section className={EMPTY_STATE_CARD}>
      <p className="text-sm font-semibold text-primary">
        Chưa có video nào để render thành phẩm
      </p>
      <p className="text-xs text-secondary">
        Hãy hoàn tất tạo giọng đọc ở Bước 3 trước khi ghép âm thanh và xuất
        video thành phẩm.
      </p>
      <div>
        <button
          type="button"
          onClick={onGoToTtsStep}
          className={BTN_PRIMARY}
        >
          Qua Bước 3 (Giọng đọc TTS)
        </button>
      </div>
    </section>
  );
}

interface RenderQueueHeaderProps {
  totalTasks: number;
  counts: { exported: number; readyForRender: number };
  onRefreshRenderJobs?: () => void;
  onGoToTtsStep: () => void;
}

export function RenderQueueHeader({
  totalTasks,
  counts,
  onRefreshRenderJobs,
  onGoToTtsStep,
}: RenderQueueHeaderProps) {
  return (
    <header className={TABLE_CARD_HEADER}>
      <div className="flex flex-wrap items-center gap-2.5">
        <h3 className="text-sm font-bold text-primary">
          Danh sách video ({totalTasks})
        </h3>
        {counts.exported > 0 && (
          <span className={BADGE_EMERALD}>
            {counts.exported} đã xuất video
          </span>
        )}
        {counts.readyForRender > 0 && (
          <span className={BADGE_AMBER}>
            {counts.readyForRender} sẵn sàng render
          </span>
        )}
      </div>
      <div className="flex items-center gap-2">
        {onRefreshRenderJobs && (
          <button
            type="button"
            onClick={onRefreshRenderJobs}
            className={BTN_SECONDARY}
          >
            Làm mới trạng thái
          </button>
        )}
        <button
          type="button"
          onClick={onGoToTtsStep}
          className={BTN_SECONDARY}
        >
          Qua Bước 3 (Giọng đọc TTS)
        </button>
      </div>
    </header>
  );
}

interface RenderQueueConfigNoticesProps {
  subtitleConfig: RenderSubtitleConfig;
  inpaintWarning: string | undefined;
  sep3Warning: string | undefined;
  /** True when any listed video overrides the separation to 3 lớp. */
  anyTaskUses3Stem: boolean;
  overrideError: string;
  onDismissOverrideError: () => void;
  onOpenRenderSettings: () => void;
}

export function RenderQueueConfigNotices({
  subtitleConfig,
  inpaintWarning,
  sep3Warning,
  anyTaskUses3Stem,
  overrideError,
  onDismissOverrideError,
  onOpenRenderSettings,
}: RenderQueueConfigNoticesProps) {
  return (
    <>
      {/* Compact Render Config Summary & Quick-Jump to Settings */}
      <div className="px-5 py-2 border-b border-subtle bg-canvas/40 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span className="font-semibold text-primary">Cấu hình mặc định:</span>
          <span className="text-secondary truncate">
            {formatRenderConfigSummary(subtitleConfig)}
          </span>
        </div>
        <button
          type="button"
          onClick={onOpenRenderSettings}
          className="px-3 py-1 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-accent hover:text-primary transition-colors cursor-pointer shrink-0"
        >
          Cấu hình xuất video
        </button>
      </div>

      {inpaintWarning &&
        subtitleConfig.enabled &&
        subtitleConfig.maskMode === "inpaint" && (
          <div
            role="status"
            className="px-5 py-2 border-b border-amber-200 bg-amber-50 text-[11px] text-amber-900"
          >
            {inpaintWarning}
          </div>
        )}

      {overrideError && (
        <div
          role="alert"
          className="px-5 py-2 border-b border-red-200 bg-red-50 text-[11px] text-red-800 flex items-center justify-between gap-2"
        >
          <span>{overrideError}</span>
          <button
            type="button"
            onClick={onDismissOverrideError}
            className="font-semibold hover:underline"
          >
            Đóng
          </button>
        </div>
      )}

      {sep3Warning &&
        ((subtitleConfig.separationMode ?? "fast_2stem") ===
          "cinematic_3stem" ||
          anyTaskUses3Stem) && (
          <div
            role="status"
            className="px-5 py-2 border-b border-amber-200 bg-amber-50 text-[11px] text-amber-900"
          >
            {sep3Warning}
          </div>
        )}
    </>
  );
}
