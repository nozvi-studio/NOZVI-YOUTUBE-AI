import React from "react";
import {
  fetchRenderedVideoStreamUrl,
  invalidateRenderedVideoStreamUrl,
} from "../../../services/renderApi.ts";

interface RenderPreviewMarketOption {
  marketId: string;
  code: string;
  name: string;
}

interface RenderPreviewModalProps {
  taskId: string;
  marketId: string;
  videoTitle: string;
  marketLabel: string;
  availableMarkets?: RenderPreviewMarketOption[];
  onSelectMarket?: (marketId: string) => void;
  getAccessToken: () => Promise<string | null>;
  onDownload: () => void;
  onClose: () => void;
}

export function RenderPreviewModal({
  taskId,
  marketId,
  videoTitle,
  marketLabel,
  availableMarkets = [],
  onSelectMarket,
  getAccessToken,
  onDownload,
  onClose,
}: RenderPreviewModalProps) {
  const [videoUrl, setVideoUrl] = React.useState<string | null>(null);
  const [isLoading, setIsLoading] = React.useState(true);
  const [isBuffering, setIsBuffering] = React.useState(false);
  const [errorMessage, setErrorMessage] = React.useState("");
  const retriedStreamRef = React.useRef(false);

  const loadStreamUrl = React.useCallback(
    async (signal: AbortSignal, forceRefresh = false) => {
      setIsLoading(true);
      setErrorMessage("");
      try {
        const token = await getAccessToken();
        if (!token) {
          throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        }
        const streamUrl = await fetchRenderedVideoStreamUrl(
          token,
          taskId,
          marketId,
          signal,
          { forceRefresh }
        );
        if (signal.aborted) return;
        setVideoUrl(streamUrl);
        setIsBuffering(true);
      } catch (err) {
        if (signal.aborted) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        setErrorMessage(
          err instanceof Error
            ? err.message
            : "Không thể tải video thành phẩm để xem trước."
        );
      } finally {
        if (!signal.aborted) setIsLoading(false);
      }
    },
    [getAccessToken, marketId, taskId]
  );

  React.useEffect(() => {
    const controller = new AbortController();
    retriedStreamRef.current = false;
    setVideoUrl(null);
    setIsBuffering(false);
    void loadStreamUrl(controller.signal, false);

    return () => {
      controller.abort();
    };
  }, [loadStreamUrl]);

  const handleVideoError = React.useCallback(() => {
    setIsBuffering(false);
    if (!retriedStreamRef.current) {
      retriedStreamRef.current = true;
      invalidateRenderedVideoStreamUrl(taskId, marketId);
      const controller = new AbortController();
      void loadStreamUrl(controller.signal, true);
      return;
    }
    setErrorMessage("Không thể phát tệp video thành phẩm.");
  }, [loadStreamUrl, marketId, taskId]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl rounded-2xl bg-surface border border-subtle shadow-2xl overflow-hidden flex flex-col max-h-[90vh]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-subtle">
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-primary truncate">
              Xem trước video — {videoTitle}
            </h3>
            <p className="text-xs text-secondary truncate">
              Thị trường: {marketLabel}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onDownload}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-accent hover:bg-accent-hover text-white transition-colors"
            >
              Tải video
            </button>
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 rounded-lg text-xs font-medium border border-subtle text-secondary hover:text-primary hover:bg-canvas transition-colors"
            >
              Đóng
            </button>
          </div>
        </div>

        {availableMarkets.length > 1 && onSelectMarket ? (
          <div className="px-5 py-2.5 border-b border-subtle bg-canvas/40 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-[11px] font-semibold text-muted mr-1">
              Video đã render ({availableMarkets.length}):
            </span>
            {availableMarkets.map((item) => {
              const isActive = item.marketId === marketId;
              return (
                <button
                  key={item.marketId}
                  type="button"
                  onClick={() => onSelectMarket(item.marketId)}
                  className={`px-3 py-1 rounded-lg font-semibold transition-colors cursor-pointer ${
                    isActive
                      ? "bg-accent text-white shadow-xs"
                      : "bg-surface text-secondary border border-subtle hover:text-primary hover:bg-canvas"
                  }`}
                >
                  [{item.code}] {item.name}
                </button>
              );
            })}
          </div>
        ) : null}

        <div className="relative p-4 sm:p-5 bg-slate-950 flex items-center justify-center min-h-[300px] overflow-auto">
          {isLoading ? (
            <p className="text-xs text-slate-300">
              Đang nạp video thành phẩm...
            </p>
          ) : errorMessage ? (
            <p className="text-xs text-red-300 text-center max-w-md">
              {errorMessage}
            </p>
          ) : videoUrl ? (
            <>
              <video
                key={videoUrl}
                src={videoUrl}
                controls
                autoPlay
                preload="auto"
                playsInline
                onLoadedData={() => setIsBuffering(false)}
                onCanPlay={() => setIsBuffering(false)}
                onError={handleVideoError}
                className="w-full max-h-[70vh] rounded-lg bg-black"
              />
              {isBuffering ? (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-slate-950/60">
                  <p className="text-xs text-slate-200">
                    Đang tải khung hình đầu tiên...
                  </p>
                </div>
              ) : null}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
