import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchTaskFrame,
  getTaskOcrConfig,
  previewTaskOcr,
  rerunTaskOcr,
  resetTaskOcrConfig,
  updateBatchOcrConfig,
  updateTaskOcrConfig,
} from "../../../services/transVoiceApi.ts";
import type {
  OcrBand,
  OcrConfig,
  OcrPreviewResponse,
  TaskFrameSnapshot,
} from "../../../types/transvoice.ts";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BTN_PRIMARY,
  BTN_SECONDARY,
  TOOLBAR_CONTROL,
} from "../../../components/ui/uiTokens.ts";

interface OcrRoiEditorPanelProps {
  taskId: string;
  batchId?: string | null;
  fileName: string;
  videoDurationSec?: number | null;
  getAccessToken: () => Promise<string | null>;
  onConfigSaved?: (config: OcrConfig | null) => void;
  onRerunStarted?: () => void;
  onClose?: () => void;
}

const DEFAULT_OCR_CONFIG: OcrConfig = {
  bands: [],
  boxguard: true,
  edgetrim: true,
  zhBigram: true,
  recheck: true,
  fps: null,
  minConfidence: null,
  diffThreshold: null,
};

const MAX_CACHED_FRAMES = 30;

function clampPct(val: number): number {
  return Math.max(0, Math.min(100, Math.round(val * 10) / 10));
}

function normalizeSingleBandConfig(cfg: OcrConfig): OcrConfig {
  return {
    ...cfg,
    bands: cfg.bands.length > 0 ? [cfg.bands[0]] : [],
  };
}

export function OcrRoiEditorPanel({
  taskId,
  batchId,
  fileName,
  videoDurationSec,
  getAccessToken,
  onConfigSaved,
  onRerunStarted,
  onClose,
}: OcrRoiEditorPanelProps) {
  const [config, setConfig] = useState<OcrConfig>(DEFAULT_OCR_CONFIG);
  const [defaults, setDefaults] = useState<OcrConfig | null>(null);
  const [isDefault, setIsDefault] = useState(true);
  const [ocrAvailable, setOcrAvailable] = useState(true);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Frame state & client-side cache
  const initialTimeSec =
    videoDurationSec && videoDurationSec > 10
      ? Math.min(15, Math.floor(videoDurationSec * 0.15))
      : 5;
  const [timeSec, setTimeSec] = useState<number>(initialTimeSec);
  const [frame, setFrame] = useState<TaskFrameSnapshot | null>(null);
  const [isLoadingFrame, setIsLoadingFrame] = useState(false);
  const frameCacheRef = useRef<Map<number, TaskFrameSnapshot>>(new Map());
  const frameAbortRef = useRef<AbortController | null>(null);
  const initializedRef = useRef(false);

  // Pointer-capture drag-to-draw state
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const activePointerIdRef = useRef<number | null>(null);
  const [dragOrigin, setDragOrigin] = useState<{ x: number; y: number } | null>(
    null
  );
  const [dragCurrent, setDragCurrent] = useState<{
    x: number;
    y: number;
  } | null>(null);

  // Preview & action states
  const [preview, setPreview] = useState<OcrPreviewResponse | null>(null);
  const [isPreviewing, setIsPreviewing] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isRerunning, setIsRerunning] = useState(false);
  const [rerunMode, setRerunMode] = useState<"hardsub_ocr" | "hybrid_ocr">(
    "hardsub_ocr"
  );

  const clearFrameCache = useCallback(() => {
    frameAbortRef.current?.abort();
    frameAbortRef.current = null;
    for (const snap of frameCacheRef.current.values()) {
      URL.revokeObjectURL(snap.blobUrl);
    }
    frameCacheRef.current.clear();
  }, []);

  useEffect(() => {
    return () => {
      clearFrameCache();
    };
  }, [clearFrameCache]);

  const loadFrameAt = useCallback(
    async (t: number, { force = false }: { force?: boolean } = {}) => {
      const bucket = Math.max(0, Math.round(t));
      if (!force) {
        const cached = frameCacheRef.current.get(bucket);
        if (cached) {
          setFrame(cached);
          setPreview(null);
          return;
        }
      }

      frameAbortRef.current?.abort();
      const controller = new AbortController();
      frameAbortRef.current = controller;

      setIsLoadingFrame(true);
      setError("");
      try {
        const token = await getAccessToken();
        if (!token || controller.signal.aborted) return;
        const snap = await fetchTaskFrame(token, taskId, bucket, 720, {
          format: "jpeg",
          signal: controller.signal,
        });
        if (controller.signal.aborted) {
          URL.revokeObjectURL(snap.blobUrl);
          return;
        }
        const prevCached = frameCacheRef.current.get(bucket);
        if (prevCached) {
          URL.revokeObjectURL(prevCached.blobUrl);
        }
        if (frameCacheRef.current.size >= MAX_CACHED_FRAMES) {
          const oldestKey = frameCacheRef.current.keys().next().value;
          if (oldestKey !== undefined) {
            const oldest = frameCacheRef.current.get(oldestKey);
            if (oldest) URL.revokeObjectURL(oldest.blobUrl);
            frameCacheRef.current.delete(oldestKey);
          }
        }
        frameCacheRef.current.set(bucket, snap);
        setFrame(snap);
        setPreview(null);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(
          err instanceof Error
            ? err.message
            : "Không thể trích khung hình từ video."
        );
      } finally {
        if (frameAbortRef.current === controller) {
          setIsLoadingFrame(false);
        }
      }
    },
    [getAccessToken, taskId]
  );

  useEffect(() => {
    let active = true;
    initializedRef.current = false;
    clearFrameCache();
    setFrame(null);
    setPreview(null);
    setIsLoading(true);
    setError("");
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token || !active) return;
        const [configRes] = await Promise.all([
          getTaskOcrConfig(token, taskId),
          loadFrameAt(initialTimeSec),
        ]);
        if (!active) return;
        setConfig(normalizeSingleBandConfig(configRes.config));
        setDefaults(configRes.defaults);
        setIsDefault(configRes.isDefault);
        setOcrAvailable(configRes.ocrAvailable);
        initializedRef.current = true;
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Không thể tải cấu hình vùng OCR."
          );
        }
      } finally {
        if (active) setIsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskId]);

  // Auto-load frame when user drags the timeline slider (debounced)
  useEffect(() => {
    if (!initializedRef.current) return;
    const timer = window.setTimeout(() => {
      void loadFrameAt(timeSec);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [timeSec, loadFrameAt]);

  const effectiveDuration =
    frame?.duration && frame.duration > 0
      ? Math.floor(frame.duration)
      : videoDurationSec && videoDurationSec > 0
        ? Math.floor(videoDurationSec)
        : 600;

  const customBand: OcrBand | null = config.bands[0] ?? null;
  const displayedBand: OcrBand | null =
    customBand ?? defaults?.bands[0] ?? null;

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
      // Ignore if pointer capture is unavailable in synthetic test events.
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
      // Ignore if capture was already released implicitly.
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

    const nextBand: OcrBand = {
      x: clampPct(x),
      y: clampPct(y),
      w: clampPct(w),
      h: clampPct(h),
    };
    setConfig((prev) => ({ ...prev, bands: [nextBand] }));
    setIsDefault(false);
    setNotice("");
  };

  const handleClearBand = () => {
    setConfig((prev) => ({ ...prev, bands: [] }));
    setIsDefault(true);
    setPreview(null);
  };

  const handlePreviewOcr = async () => {
    if (!ocrAvailable) {
      setError("Máy chủ chưa cài thư viện OCR phụ đề cứng.");
      return;
    }
    setIsPreviewing(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const res = await previewTaskOcr(
        token,
        taskId,
        timeSec,
        normalizeSingleBandConfig(config)
      );
      setPreview(res);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Không thể đọc thử chữ trên khung hình."
      );
    } finally {
      setIsPreviewing(false);
    }
  };

  const handleSave = async () => {
    setIsSaving(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const payload = normalizeSingleBandConfig(config);
      const res = await updateTaskOcrConfig(token, taskId, payload);
      setConfig(normalizeSingleBandConfig(res.config));
      setIsDefault(res.isDefault);
      setNotice("Đã lưu vùng OCR cho video này.");
      onConfigSaved?.(res.isDefault ? null : res.config);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể lưu cấu hình vùng OCR."
      );
    } finally {
      setIsSaving(false);
    }
  };

  const handleApplyBatch = async () => {
    if (!batchId) return;
    setIsSaving(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const res = await updateBatchOcrConfig(
        token,
        batchId,
        normalizeSingleBandConfig(config)
      );
      setNotice(`Đã áp dụng vùng OCR cho ${res.updated} video trong lô.`);
      onConfigSaved?.(res.config);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Không thể áp dụng vùng OCR cho cả lô."
      );
    } finally {
      setIsSaving(false);
    }
  };

  const handleReset = async () => {
    setIsSaving(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const res = await resetTaskOcrConfig(token, taskId);
      setConfig(normalizeSingleBandConfig(res.config));
      setIsDefault(res.isDefault);
      setPreview(null);
      setNotice("Đã đặt lại vùng OCR về mặc định.");
      onConfigSaved?.(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể đặt lại mặc định."
      );
    } finally {
      setIsSaving(false);
    }
  };

  const handleRerunOcr = async () => {
    setIsRerunning(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      await rerunTaskOcr(token, taskId, {
        config: normalizeSingleBandConfig(config),
        mode: rerunMode,
      });
      setNotice(
        "Đã đưa video vào hàng đợi đọc lại phụ đề bằng OCR với vùng đã chọn."
      );
      onRerunStarted?.();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Không thể chạy lại OCR cho video này."
      );
    } finally {
      setIsRerunning(false);
    }
  };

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
    <div className="p-4 border-b border-subtle bg-canvas/60 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="font-bold text-primary">
            Chọn vùng đọc OCR — {fileName}
          </h4>
          <span className={customBand ? BADGE_EMERALD : BADGE_NEUTRAL}>
            {customBand ? "Đã khoanh vùng riêng" : "Đang dùng vùng mặc định"}
          </span>
          {!ocrAvailable && (
            <span className={BADGE_AMBER}>Chưa cài thư viện OCR</span>
          )}
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="text-xs font-semibold text-secondary hover:text-primary"
          >
            Thu gọn vùng OCR
          </button>
        )}
      </div>

      {notice && (
        <div
          role="status"
          className="px-3 py-2 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900 font-medium"
        >
          {notice}
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="px-3 py-2 rounded-lg bg-red-50 border border-red-200 text-red-800 font-medium"
        >
          {error}
        </div>
      )}

      {isLoading ? (
        <p className="text-secondary py-4 text-center">
          Đang tải khung hình và cấu hình vùng OCR...
        </p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* Left: Compact Interactive Frame Canvas */}
          <div className="lg:col-span-6 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-secondary font-semibold">Khung hình:</span>
              <input
                type="range"
                aria-label="Chọn giây lấy khung hình"
                min={0}
                max={effectiveDuration}
                step={1}
                value={Math.min(timeSec, effectiveDuration)}
                onChange={(e) => setTimeSec(Number(e.target.value) || 0)}
                className="flex-1 min-w-[120px] accent-indigo-600"
              />
              <input
                type="number"
                min={0}
                max={effectiveDuration}
                value={timeSec}
                onChange={(e) =>
                  setTimeSec(
                    Math.max(
                      0,
                      Math.min(effectiveDuration, Number(e.target.value) || 0)
                    )
                  )
                }
                className={`${TOOLBAR_CONTROL} w-16 text-center tabular-nums`}
              />
              <span className="text-secondary">giây</span>
              {isLoadingFrame && (
                <span className="text-[11px] text-secondary">Đang tải...</span>
              )}
            </div>

            <div className="bg-slate-950 rounded-xl border border-subtle p-2 flex items-center justify-center min-h-[220px]">
              {frame ? (
                <div
                  ref={canvasRef}
                  onPointerDown={handlePointerDown}
                  onPointerMove={handlePointerMove}
                  onPointerUp={(e) => finishDrag(e, true)}
                  onPointerCancel={(e) => finishDrag(e, false)}
                  style={{ touchAction: "none" }}
                  className="relative inline-block max-w-full overflow-hidden rounded select-none cursor-crosshair"
                >
                  <img
                    src={frame.blobUrl}
                    alt={`Khung hình ${fileName}`}
                    draggable={false}
                    className="block max-h-[58vh] max-w-full w-auto h-auto pointer-events-none"
                  />

                  {/* Saved or Default single ROI band */}
                  {displayedBand && !dragRect && (
                    <div
                      style={{
                        left: `${displayedBand.x}%`,
                        top: `${displayedBand.y}%`,
                        width: `${displayedBand.w}%`,
                        height: `${displayedBand.h}%`,
                      }}
                      className={`absolute border-2 pointer-events-none ${
                        customBand
                          ? "border-indigo-400 bg-indigo-500/20"
                          : "border-dashed border-sky-400 bg-sky-400/10"
                      }`}
                    >
                      <span className="absolute top-0.5 left-1 px-1 rounded bg-slate-900/80 text-white text-[10px] font-medium">
                        {customBand ? "Vùng OCR" : "Mặc định"}
                      </span>
                    </div>
                  )}

                  {/* Active drag rectangle */}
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

                  {/* OCR preview detected boxes */}
                  {preview?.bands.flatMap((b, bIdx) =>
                    b.boxes.map((box, idx) => (
                      <div
                        key={`box-${bIdx}-${idx}`}
                        title={`${box.text} (${Math.round(box.confidence * 100)}%)`}
                        style={{
                          left: `${box.x}%`,
                          top: `${box.y}%`,
                          width: `${box.w}%`,
                          height: `${box.h}%`,
                        }}
                        className="absolute border border-emerald-400 bg-emerald-400/15 pointer-events-none"
                      />
                    ))
                  )}
                </div>
              ) : (
                <div className="h-56 flex items-center justify-center text-slate-400">
                  {isLoadingFrame ? "Đang tải khung hình..." : "Chưa có khung hình mẫu"}
                </div>
              )}
            </div>

            <p className="text-[11px] text-secondary">
              Giữ chuột và kéo trên khung hình để khoanh vùng phụ đề. Vẽ vùng mới sẽ tự động thay thế vùng cũ.
            </p>
          </div>

          {/* Right: Single ROI Summary, Preview & Actions */}
          <div className="lg:col-span-6 space-y-3">
            {/* Single ROI coordinates card */}
            <div className="p-3 rounded-xl bg-surface border border-subtle space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-primary">Vùng đọc chữ OCR</span>
                {customBand && (
                  <button
                    type="button"
                    onClick={handleClearBand}
                    className="text-[11px] font-semibold text-red-600 hover:underline"
                  >
                    Xóa vùng vẽ
                  </button>
                )}
              </div>
              {customBand ? (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-2.5 py-1.5 rounded-lg bg-canvas border border-subtle text-[11px] font-mono text-primary">
                  <span>Trái: {customBand.x}%</span>
                  <span>Trên: {customBand.y}%</span>
                  <span>Rộng: {customBand.w}%</span>
                  <span>Cao: {customBand.h}%</span>
                </div>
              ) : (
                <p className="text-[11px] text-secondary">
                  Chưa khoanh vùng riêng — hệ thống dùng vùng đáy mặc định.
                </p>
              )}
            </div>

            {/* Preview Result */}
            <div className="p-3 rounded-xl bg-surface border border-subtle space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-primary">
                  Kết quả đọc thử
                </span>
                <button
                  type="button"
                  disabled={isPreviewing || !ocrAvailable}
                  onClick={() => void handlePreviewOcr()}
                  className={BTN_SECONDARY}
                >
                  {isPreviewing ? "Đang đọc thử..." : "Đọc thử khung hình"}
                </button>
              </div>
              {preview ? (
                <div className="space-y-1">
                  <pre className="p-2 rounded-lg bg-canvas border border-subtle text-xs text-primary whitespace-pre-wrap font-sans min-h-[36px]">
                    {preview.text || "(Không đọc thấy chữ trong vùng đã chọn)"}
                  </pre>
                  {typeof preview.languageScore === "number" && (
                    <p className="text-[11px] text-secondary">
                      Điểm hợp lệ ngôn ngữ:{" "}
                      <span className="font-mono font-semibold text-primary">
                        {Math.round(preview.languageScore * 100)}%
                      </span>
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-[11px] text-secondary">
                  Bấm "Đọc thử khung hình" để kiểm tra chữ OCR đọc được ở giây{" "}
                  {timeSec}.
                </p>
              )}
            </div>

            {/* Collapsible Advanced Tuning Switches */}
            <details className="p-3 rounded-xl bg-surface border border-subtle">
              <summary className="font-semibold text-primary cursor-pointer select-none">
                Tùy chọn lọc chữ nâng cao
              </summary>
              <div className="grid grid-cols-2 gap-2 text-[11px] mt-2.5 pt-2.5 border-t border-subtle">
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={config.boxguard}
                    onChange={(e) =>
                      setConfig((p) => ({ ...p, boxguard: e.target.checked }))
                    }
                    className="w-3.5 h-3.5 accent-indigo-600"
                  />
                  <span>Lọc logo/biển hiệu</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={config.edgetrim}
                    onChange={(e) =>
                      setConfig((p) => ({ ...p, edgetrim: e.target.checked }))
                    }
                    className="w-3.5 h-3.5 accent-indigo-600"
                  />
                  <span>Cắt sát viền chữ</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={config.zhBigram}
                    onChange={(e) =>
                      setConfig((p) => ({ ...p, zhBigram: e.target.checked }))
                    }
                    className="w-3.5 h-3.5 accent-indigo-600"
                  />
                  <span>Kiểm tra tiếng Trung</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={config.recheck}
                    onChange={(e) =>
                      setConfig((p) => ({ ...p, recheck: e.target.checked }))
                    }
                    className="w-3.5 h-3.5 accent-indigo-600"
                  />
                  <span>Đọc lại câu điểm thấp</span>
                </label>
              </div>
            </details>

            {/* Save & Rerun Actions */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={isSaving}
                onClick={() => void handleSave()}
                className={BTN_PRIMARY}
              >
                {isSaving ? "Đang lưu..." : "Lưu vùng OCR"}
              </button>
              {batchId && (
                <button
                  type="button"
                  disabled={isSaving}
                  onClick={() => void handleApplyBatch()}
                  className={BTN_SECONDARY}
                >
                  Áp dụng cả lô
                </button>
              )}
              <button
                type="button"
                disabled={isSaving || isDefault}
                onClick={() => void handleReset()}
                className={BTN_SECONDARY}
              >
                Đặt lại mặc định
              </button>
            </div>

            <div className="pt-2 border-t border-subtle flex flex-wrap items-center gap-2">
              <select
                aria-label="Chế độ tách lại OCR"
                value={rerunMode}
                onChange={(e) =>
                  setRerunMode(e.target.value as "hardsub_ocr" | "hybrid_ocr")
                }
                className={TOOLBAR_CONTROL}
              >
                <option value="hardsub_ocr">Chỉ đọc chữ trên hình</option>
                <option value="hybrid_ocr">Kết hợp OCR + Giọng nói</option>
              </select>
              <button
                type="button"
                disabled={isRerunning || !ocrAvailable}
                onClick={() => void handleRerunOcr()}
                className={BTN_PRIMARY}
              >
                {isRerunning ? "Đang gửi..." : "Tách lại SRT bằng OCR"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
