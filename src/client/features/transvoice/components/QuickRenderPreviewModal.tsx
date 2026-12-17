import React from "react";
import { fetchQuickRenderPreview } from "../../../services/renderApi.ts";
import type {
  QuickRenderPreviewMeta,
  RenderSubtitleConfig,
  TaskRenderOverrides,
} from "../../../types/render.ts";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BTN_PRIMARY,
  BTN_SECONDARY,
  TOOLBAR_CONTROL,
} from "../../../components/ui/uiTokens.ts";

export interface QuickPreviewMarketOption {
  marketId: string;
  code: string;
  name: string;
}

type PreviewFormat = "mp4" | "png";

interface QuickRenderPreviewModalProps {
  taskId: string;
  videoTitle: string;
  videoDurationSec?: number | null;
  markets: QuickPreviewMarketOption[];
  initialMarketId: string;
  subtitleConfig: RenderSubtitleConfig;
  taskOverrides?: TaskRenderOverrides | null;
  getAccessToken: () => Promise<string | null>;
  onClose: () => void;
}

const PREVIEW_DURATION_SEC = 10;

function formatDialogueSourceLabel(source: string | null): string {
  if (source === "stem") return "Thoại gốc: tách riêng";
  if (source === "residual") return "Thoại gốc: ước lượng";
  return "Thoại gốc: tắt";
}

function formatMaskStatusNotice(
  maskMode: string | null,
  maskStatus: string | null
): { label: string; isFallback: boolean } | null {
  if (!maskStatus || maskStatus === "not_requested") return null;
  if (maskStatus === "cached") {
    return { label: "Xóa phụ đề AI: dùng cache có sẵn", isFallback: false };
  }
  if (maskStatus.startsWith("fallback:")) {
    const code = maskStatus.slice("fallback:".length);
    const modeLabel = maskMode === "box" ? "dải đen" : "làm mờ";
    if (code === "not_cached") {
      return {
        label: `Xem nhanh dùng ${modeLabel} dự phòng (chưa có cache xóa phụ đề AI)`,
        isFallback: true,
      };
    }
    return {
      label: `Xóa phụ đề AI chuyển sang ${modeLabel} dự phòng (${code})`,
      isFallback: true,
    };
  }
  return null;
}

export function QuickRenderPreviewModal({
  taskId,
  videoTitle,
  videoDurationSec,
  markets,
  initialMarketId,
  subtitleConfig,
  taskOverrides,
  getAccessToken,
  onClose,
}: QuickRenderPreviewModalProps) {
  const [marketId, setMarketId] = React.useState(
    markets.some((m) => m.marketId === initialMarketId)
      ? initialMarketId
      : markets[0]?.marketId ?? ""
  );
  const [startSec, setStartSec] = React.useState(0);
  const [format, setFormat] = React.useState<PreviewFormat>("mp4");
  const [isLoading, setIsLoading] = React.useState(false);
  const [errorMessage, setErrorMessage] = React.useState("");
  const [result, setResult] = React.useState<{
    url: string;
    format: PreviewFormat;
    meta: QuickRenderPreviewMeta;
  } | null>(null);
  const resultUrlRef = React.useRef<string | null>(null);
  const requestIdRef = React.useRef(0);
  const abortRef = React.useRef<AbortController | null>(null);

  const maxStartSec =
    typeof videoDurationSec === "number" && videoDurationSec > 0
      ? Math.max(0, Math.floor(videoDurationSec - 2))
      : 86400;

  React.useEffect(() => {
    return () => {
      requestIdRef.current += 1;
      abortRef.current?.abort();
      if (resultUrlRef.current) URL.revokeObjectURL(resultUrlRef.current);
    };
  }, []);

  const replaceResult = (
    next: { url: string; format: PreviewFormat; meta: QuickRenderPreviewMeta } | null
  ) => {
    if (resultUrlRef.current) URL.revokeObjectURL(resultUrlRef.current);
    resultUrlRef.current = next?.url ?? null;
    setResult(next);
  };

  const handleGenerate = async () => {
    if (!marketId || isLoading) return;
    const requestId = ++requestIdRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setIsLoading(true);
    setErrorMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
      }
      const previewRes = await fetchQuickRenderPreview(token, taskId, marketId, {
        startSec,
        durationSec: PREVIEW_DURATION_SEC,
        format,
        subtitleConfig,
        taskOverrides: taskOverrides ?? undefined,
        signal: controller.signal,
      });
      if (requestId !== requestIdRef.current || controller.signal.aborted) return;
      replaceResult({
        url: URL.createObjectURL(previewRes.blob),
        format,
        meta: previewRes.meta,
      });
    } catch (err) {
      if (requestId !== requestIdRef.current || controller.signal.aborted) return;
      if (err instanceof DOMException && err.name === "AbortError") return;
      setErrorMessage(
        err instanceof Error ? err.message : "Không thể tạo bản xem nhanh."
      );
    } finally {
      if (requestId === requestIdRef.current) setIsLoading(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Xem nhanh ${videoTitle}`}
        className="w-full max-w-4xl rounded-2xl bg-surface border border-subtle shadow-2xl overflow-hidden flex flex-col max-h-[90vh]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-subtle">
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-primary truncate">
              Xem nhanh {PREVIEW_DURATION_SEC} giây — {videoTitle}
            </h3>
            <p className="text-xs text-secondary truncate">
              Dùng cấu hình phụ đề, khung hình và âm thanh đang chọn
            </p>
          </div>
          <button type="button" onClick={onClose} className={BTN_SECONDARY}>
            Đóng
          </button>
        </div>

        <form
          className="px-5 py-2.5 border-b border-subtle bg-canvas/40 flex flex-wrap items-center gap-3 text-xs"
          onSubmit={(e) => {
            e.preventDefault();
            void handleGenerate();
          }}
        >
          <label className="inline-flex items-center gap-1.5 text-secondary">
            <span>Thị trường</span>
            <select
              aria-label="Thị trường xem nhanh"
              value={marketId}
              disabled={isLoading}
              onChange={(e) => setMarketId(e.target.value)}
              className={TOOLBAR_CONTROL}
            >
              {markets.map((m) => (
                <option key={m.marketId} value={m.marketId}>
                  [{m.code}] {m.name}
                </option>
              ))}
            </select>
          </label>

          <label className="inline-flex items-center gap-1.5 text-secondary">
            <span>Bắt đầu từ giây</span>
            <input
              type="number"
              min={0}
              max={maxStartSec}
              step={1}
              value={startSec}
              disabled={isLoading}
              onChange={(e) =>
                setStartSec(
                  Math.max(0, Math.min(maxStartSec, Number(e.target.value) || 0))
                )
              }
              className={`${TOOLBAR_CONTROL} w-20 text-center tabular-nums`}
            />
          </label>

          <label className="inline-flex items-center gap-1.5 text-secondary">
            <span>Dạng</span>
            <select
              aria-label="Dạng bản xem nhanh"
              value={format}
              disabled={isLoading}
              onChange={(e) => setFormat(e.target.value as PreviewFormat)}
              className={TOOLBAR_CONTROL}
            >
              <option value="mp4">Đoạn video {PREVIEW_DURATION_SEC} giây</option>
              <option value="png">Một khung hình</option>
            </select>
          </label>

          <button
            type="submit"
            disabled={isLoading || !marketId}
            className={BTN_PRIMARY}
          >
            {isLoading ? "Đang tạo..." : "Tạo bản xem nhanh"}
          </button>
        </form>

        {result?.meta && (
          <div className="px-5 py-2 border-b border-subtle bg-canvas/30 flex flex-wrap items-center gap-2 text-[11px]">
            {result.meta.aspect && (
              <span className={BADGE_NEUTRAL}>
                Khung hình: {result.meta.aspect.replace(";", " · ")}
              </span>
            )}
            {result.meta.dialogueSource && (
              <span className={BADGE_NEUTRAL}>
                {formatDialogueSourceLabel(result.meta.dialogueSource)}
              </span>
            )}
            {(() => {
              const notice = formatMaskStatusNotice(
                result.meta.maskMode,
                result.meta.maskStatus
              );
              if (!notice) return null;
              return (
                <span
                  className={notice.isFallback ? BADGE_AMBER : BADGE_EMERALD}
                >
                  {notice.label}
                </span>
              );
            })()}
          </div>
        )}

        <div className="p-4 sm:p-5 bg-slate-950 flex items-center justify-center min-h-[300px] overflow-auto">
          {isLoading ? (
            <p className="text-xs text-slate-300">Đang tạo bản xem nhanh...</p>
          ) : errorMessage ? (
            <p className="text-xs text-red-300 text-center max-w-md">
              {errorMessage}
            </p>
          ) : result ? (
            result.format === "png" ? (
              <img
                src={result.url}
                alt={`Khung hình xem nhanh ${videoTitle}`}
                className="w-full max-h-[70vh] object-contain rounded-lg bg-black"
              />
            ) : (
              <video
                src={result.url}
                controls
                autoPlay
                className="w-full max-h-[70vh] rounded-lg bg-black"
              />
            )
          ) : (
            <p className="text-xs text-slate-300 text-center max-w-md">
              Chọn thị trường và thời điểm bắt đầu rồi bấm "Tạo bản xem nhanh"
              để kiểm tra phụ đề và âm thanh trước khi render toàn bộ video.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
