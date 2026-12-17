import React, { useEffect, useRef, useState } from "react";
import type { OcrBand } from "../../../types/transvoice.ts";
import {
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BTN_PRIMARY,
  BTN_SECONDARY,
  TOOLBAR_CONTROL,
} from "../../../components/ui/uiTokens.ts";

interface LocalOcrRoiModalProps {
  isOpen: boolean;
  file: File | null;
  fileName: string;
  initialBand: OcrBand | null;
  totalStagedCount: number;
  onSave: (band: OcrBand | null) => void;
  onApplyAll?: (band: OcrBand | null) => void;
  onClose: () => void;
}

const DEFAULT_PREVIEW_BAND: OcrBand = {
  x: 0,
  y: 74,
  w: 100,
  h: 24,
};

function clampPct(val: number): number {
  return Math.max(0, Math.min(100, Math.round(val * 10) / 10));
}

export function LocalOcrRoiModal({
  isOpen,
  file,
  fileName,
  initialBand,
  totalStagedCount,
  onSave,
  onApplyAll,
  onClose,
}: LocalOcrRoiModalProps) {
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [durationSec, setDurationSec] = useState<number>(60);
  const [timeSec, setTimeSec] = useState<number>(5);
  const [isReady, setIsReady] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [band, setBand] = useState<OcrBand | null>(initialBand);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const activePointerIdRef = useRef<number | null>(null);
  const [dragOrigin, setDragOrigin] = useState<{ x: number; y: number } | null>(
    null
  );
  const [dragCurrent, setDragCurrent] = useState<{
    x: number;
    y: number;
  } | null>(null);

  useEffect(() => {
    setBand(initialBand);
  }, [initialBand, file, isOpen]);

  useEffect(() => {
    if (!isOpen || !file) {
      setVideoUrl(null);
      setIsReady(false);
      setLoadError("");
      return;
    }
    const objectUrl = URL.createObjectURL(file);
    setVideoUrl(objectUrl);
    setIsReady(false);
    setLoadError("");
    return () => {
      URL.revokeObjectURL(objectUrl);
    };
  }, [isOpen, file]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  const handleLoadedMetadata = () => {
    const video = videoRef.current;
    if (!video) return;
    const dur =
      Number.isFinite(video.duration) && video.duration > 0
        ? Math.floor(video.duration)
        : 60;
    setDurationSec(dur);
    const initialSeek = dur > 10 ? Math.min(15, Math.floor(dur * 0.15)) : Math.min(2, dur);
    setTimeSec(initialSeek);
    try {
      video.currentTime = initialSeek;
    } catch {
      setIsReady(true);
    }
  };

  const handleSeekTo = (nextSec: number) => {
    const clamped = Math.max(0, Math.min(durationSec, nextSec));
    setTimeSec(clamped);
    const video = videoRef.current;
    if (video && Number.isFinite(video.duration)) {
      try {
        video.currentTime = Math.min(clamped, Math.max(0, video.duration - 0.05));
      } catch {
        // Ignore transient seek errors before metadata completes
      }
    }
  };

  const getRelCoords = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: clampPct(((e.clientX - rect.left) / rect.width) * 100),
      y: clampPct(((e.clientY - rect.top) / rect.height) * 100),
    };
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const pt = getRelCoords(e);
    if (!pt) return;
    activePointerIdRef.current = e.pointerId;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Ignore if pointer capture is unavailable
    }
    setDragOrigin(pt);
    setDragCurrent(pt);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (activePointerIdRef.current !== e.pointerId || !dragOrigin) return;
    const pt = getRelCoords(e);
    if (pt) setDragCurrent(pt);
  };

  const finishDrag = (e: React.PointerEvent<HTMLDivElement>, commit: boolean) => {
    if (activePointerIdRef.current !== e.pointerId) return;
    activePointerIdRef.current = null;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignore implicit capture release
    }

    const finalPt = getRelCoords(e) ?? dragCurrent;
    const origin = dragOrigin;
    setDragOrigin(null);
    setDragCurrent(null);

    if (!commit || !origin || !finalPt) return;

    const x = Math.min(origin.x, finalPt.x);
    const y = Math.min(origin.y, finalPt.y);
    const w = Math.abs(finalPt.x - origin.x);
    const h = Math.abs(finalPt.y - origin.y);
    if (w < 2 || h < 2) return;

    setBand({
      x: clampPct(x),
      y: clampPct(y),
      w: clampPct(w),
      h: clampPct(h),
    });
  };

  if (!isOpen || !file) return null;

  const displayedBand = band ?? DEFAULT_PREVIEW_BAND;
  const dragRect =
    dragOrigin && dragCurrent
      ? {
          x: Math.min(dragOrigin.x, dragCurrent.x),
          y: Math.min(dragOrigin.y, dragCurrent.y),
          w: Math.abs(dragCurrent.x - dragOrigin.x),
          h: Math.abs(dragCurrent.y - dragOrigin.y),
        }
      : null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 bg-slate-900/55 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="local-ocr-roi-modal-title"
      onClick={onClose}
    >
      <div
        className="w-full max-w-5xl max-h-[92vh] flex flex-col rounded-2xl bg-surface border border-subtle shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="px-5 py-3.5 border-b border-subtle bg-canvas/60 flex items-center justify-between gap-3">
          <div className="min-w-0 flex items-center gap-2 flex-wrap">
            <h3
              id="local-ocr-roi-modal-title"
              className="text-sm sm:text-base font-bold text-primary truncate"
              title={fileName}
            >
              Chọn vùng OCR trước khi xử lý — {fileName}
            </h3>
            <span className={band ? BADGE_EMERALD : BADGE_NEUTRAL}>
              {band ? "Đã khoanh vùng riêng" : "Đang dùng vùng mặc định"}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            title="Đóng (Esc)"
            className="h-8 w-8 rounded-lg border border-subtle bg-surface hover:bg-canvas text-sm font-bold text-secondary hover:text-primary inline-flex items-center justify-center transition-colors cursor-pointer shrink-0"
          >
            ×
          </button>
        </header>

        <div className="flex-1 min-h-0 overflow-y-auto p-4 sm:p-5">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start text-xs">
            {/* Left: Local video frame canvas */}
            <div className="lg:col-span-7 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-secondary font-semibold">Khung hình:</span>
                <input
                  type="range"
                  aria-label="Chọn giây lấy khung hình"
                  min={0}
                  max={durationSec}
                  step={1}
                  value={Math.min(timeSec, durationSec)}
                  onChange={(e) => handleSeekTo(Number(e.target.value) || 0)}
                  className="flex-1 min-w-[120px] accent-indigo-600"
                />
                <input
                  type="number"
                  min={0}
                  max={durationSec}
                  value={timeSec}
                  onChange={(e) => handleSeekTo(Number(e.target.value) || 0)}
                  className={`${TOOLBAR_CONTROL} w-16 text-center tabular-nums`}
                />
                <span className="text-secondary">giây</span>
              </div>

              <div className="bg-slate-950 rounded-xl border border-subtle p-2 flex items-center justify-center min-h-[240px]">
                {loadError ? (
                  <p className="text-xs text-rose-300 text-center px-4">
                    {loadError}
                  </p>
                ) : videoUrl ? (
                  <div
                    ref={canvasRef}
                    onPointerDown={handlePointerDown}
                    onPointerMove={handlePointerMove}
                    onPointerUp={(e) => finishDrag(e, true)}
                    onPointerCancel={(e) => finishDrag(e, false)}
                    style={{ touchAction: "none" }}
                    className="relative inline-block max-w-full overflow-hidden rounded select-none cursor-crosshair"
                  >
                    <video
                      ref={videoRef}
                      src={videoUrl}
                      preload="metadata"
                      muted
                      playsInline
                      onLoadedMetadata={handleLoadedMetadata}
                      onSeeked={() => setIsReady(true)}
                      onLoadedData={() => setIsReady(true)}
                      onError={() =>
                        setLoadError(
                          "Trình duyệt không giải mã được định dạng video này để xem khung hình trước. Bạn vẫn có thể bấm Xử lý như bình thường."
                        )
                      }
                      className="block max-h-[58vh] max-w-full w-auto h-auto pointer-events-none rounded"
                    />

                    {isReady && !dragRect && (
                      <div
                        style={{
                          left: `${displayedBand.x}%`,
                          top: `${displayedBand.y}%`,
                          width: `${displayedBand.w}%`,
                          height: `${displayedBand.h}%`,
                        }}
                        className={`absolute border-2 pointer-events-none ${
                          band
                            ? "border-indigo-400 bg-indigo-500/20"
                            : "border-dashed border-sky-400 bg-sky-400/10"
                        }`}
                      >
                        <span className="absolute top-0.5 left-1 px-1 rounded bg-slate-900/80 text-white text-[10px] font-medium">
                          {band ? "Vùng OCR" : "Mặc định"}
                        </span>
                      </div>
                    )}

                    {dragRect && (
                      <div
                        style={{
                          left: `${dragRect.x}%`,
                          top: `${dragRect.y}%`,
                          width: `${dragRect.w}%`,
                          height: `${dragRect.h}%`,
                        }}
                        className="absolute border-2 border-dashed border-white bg-indigo-500/25 pointer-events-none"
                      />
                    )}
                  </div>
                ) : null}
              </div>

              <p className="text-[11px] text-secondary">
                Giữ chuột và kéo trên khung hình để khoanh vùng phụ đề cứng. Vùng này sẽ được áp dụng ngay khi hệ thống bắt đầu tách SRT.
              </p>
            </div>

            {/* Right: Coordinates & Actions */}
            <div className="lg:col-span-5 space-y-3">
              <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-primary">
                    Vùng đọc chữ OCR
                  </span>
                  {band && (
                    <button
                      type="button"
                      onClick={() => setBand(null)}
                      className="text-[11px] font-semibold text-red-600 hover:underline cursor-pointer"
                    >
                      Đặt lại mặc định
                    </button>
                  )}
                </div>
                {band ? (
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-2.5 py-1.5 rounded-lg bg-surface border border-subtle text-[11px] font-mono text-primary">
                    <span>Trái: {band.x}%</span>
                    <span>Trên: {band.y}%</span>
                    <span>Rộng: {band.w}%</span>
                    <span>Cao: {band.h}%</span>
                  </div>
                ) : (
                  <p className="text-[11px] text-secondary">
                    Chưa khoanh vùng riêng — hệ thống dùng vùng đáy mặc định.
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    onSave(band);
                    onClose();
                  }}
                  className={BTN_PRIMARY}
                >
                  Lưu vùng OCR
                </button>
                {totalStagedCount > 1 && onApplyAll && (
                  <button
                    type="button"
                    onClick={() => {
                      onApplyAll(band);
                      onClose();
                    }}
                    className={BTN_SECONDARY}
                  >
                    Áp dụng cả {totalStagedCount} video đang chờ
                  </button>
                )}
                <button
                  type="button"
                  onClick={onClose}
                  className={BTN_SECONDARY}
                >
                  Hủy
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
