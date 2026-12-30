import { useEffect, useMemo, useRef, useState } from "react";
import { fetchTaskSrtScore } from "../../../services/transVoiceApi.ts";
import type {
  AvailableTranslationItem,
  SrtCompareCue,
  SrtScoreCue,
  SrtScoreFlag,
  SrtSourceEngine,
  TaskSrtCompareResponse,
  TaskSrtScoreResponse,
} from "../../../types/transvoice.ts";
import { formatCharsPerSecond } from "../../../utils/translationPrompt.ts";
import { OcrRoiEditorPanel } from "./OcrRoiEditorPanel.tsx";
import {
  BADGE_ACCENT,
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BADGE_ROSE,
} from "../../../components/ui/uiTokens.ts";
import { getSrtSourceEngineBadge } from "./VideoListShared.tsx";

const SRT_FLAG_LABELS: Record<SrtScoreFlag, string> = {
  low_ocr_confidence: "Độ tin cậy OCR thấp",
  unstable_text: "Chữ không ổn định",
  unusual_characters: "Ký tự hiếm",
  low_asr_confidence: "Giọng nói kém rõ",
  maybe_no_speech: "Có thể không có lời",
  timing_suspect: "Mốc giờ nghi ngờ",
  empty: "Câu rỗng",
  rechecked: "Đã đọc lại",
  edited: "Đã sửa",
};

export type SrtCompareViewMode = "single" | "parallel";

interface SrtCompareModalProps {
  taskId?: string | null;
  batchId?: string | null;
  fileName?: string | null;
  videoDurationSec?: number | null;
  getAccessToken?: () => Promise<string | null>;
  onRerunOcrStarted?: () => void;
  onDownloadOriginal?: () => void;
  /** Leave out for files without speakers: the menu item is hidden. */
  onDownloadLabeled?: () => void;
  isOpen: boolean;
  data: TaskSrtCompareResponse | null;
  isLoading: boolean;
  errorMessage: string;
  isTranslatingAction?: boolean;
  viewMode?: SrtCompareViewMode;
  onChangeViewMode?: (mode: SrtCompareViewMode) => void;
  onClose: () => void;
  onRefresh: () => void;
  onSelectMarketTab: (marketCode: string) => void;
  onTranslateNow: () => void;
  onDownloadTranslated: (marketCode?: string | null) => void;
  srtSourceEngine?: SrtSourceEngine | null;
  initialTab?: "subtitles" | "ocr";
}

function getTranslateBadge(status: string | undefined, pct: number) {
  if (status === "completed") {
    return { label: "Đã dịch xong", cls: BADGE_EMERALD };
  }
  if (status === "translating") {
    return { label: `Đang dịch ${pct}%`, cls: BADGE_ACCENT };
  }
  if (status === "queued") {
    return { label: "Chờ dịch", cls: BADGE_AMBER };
  }
  if (status === "waiting_names") {
    return { label: "Chờ bảng nhân vật", cls: BADGE_AMBER };
  }
  if (status === "failed") {
    return { label: "Lỗi dịch", cls: BADGE_ROSE };
  }
  return { label: "Chưa dịch", cls: BADGE_NEUTRAL };
}

function getMarketStatusDot(item: AvailableTranslationItem): {
  dotClass: string;
  suffix: string;
} {
  const status = item.translateStatus ?? (item.hasTranslatedSrt ? "completed" : "idle");
  if (item.hasTranslatedSrt || status === "completed") {
    return { dotClass: "bg-emerald-500", suffix: "" };
  }
  if (status === "translating") {
    return {
      dotClass: "bg-accent",
      suffix: ` · ${item.translateProgressPct ?? 0}%`,
    };
  }
  if (status === "queued") {
    return { dotClass: "bg-amber-500", suffix: " · Chờ" };
  }
  if (status === "waiting_names") {
    return { dotClass: "bg-amber-500", suffix: " · Chờ bảng" };
  }
  if (status === "failed") {
    return { dotClass: "bg-rose-500", suffix: " · Lỗi" };
  }
  return { dotClass: "bg-slate-400", suffix: " · Chưa dịch" };
}

function renderOriginalCueContent(
  cue: SrtCompareCue,
  speakerCount: number | null | undefined,
  scoreCue?: SrtScoreCue | null,
  lowThreshold = 60
) {
  const roleIds = cue.speakers?.length
    ? cue.speakers
    : cue.speaker
      ? [cue.speaker]
      : [];
  const roleLabel = roleIds
    .map((n) => (n === 1 ? "Giọng nam" : "Giọng nữ"))
    .join(" / ");
  const showRoleHeader = speakerCount != null || Boolean(roleLabel);
  const extraWarnings = (cue.warnings ?? []).filter(
    (w) =>
      w !== "Cần nghe lại để chọn giọng đọc" &&
      !(roleIds.length > 0 && w === "Chưa xác định rõ người nói")
  );
  const scoreVal = scoreCue?.score ?? null;
  const flagLabels = (scoreCue?.flags ?? []).map(
    (f) => SRT_FLAG_LABELS[f] ?? f
  );
  return (
    <>
      {(showRoleHeader || scoreVal !== null) && (
        <div className="flex flex-wrap items-center gap-1.5 mb-0.5">
          {showRoleHeader && (
            <span
              className={`text-xs font-semibold ${
                roleLabel ? "text-primary" : "text-amber-800"
              }`}
            >
              {roleLabel || "Cần nghe lại"}
            </span>
          )}
          {scoreVal !== null && (
            <span
              className={`px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold border ${
                scoreVal >= 80
                  ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                  : scoreVal >= lowThreshold
                    ? "bg-amber-50 border-amber-200 text-amber-800"
                    : "bg-rose-50 border-rose-200 text-rose-800"
              }`}
              title={flagLabels.length > 0 ? flagLabels.join(" · ") : undefined}
            >
              {scoreVal} điểm
            </span>
          )}
          {flagLabels.map((lbl, idx) => (
            <span
              key={idx}
              className="px-1.5 py-0.5 rounded bg-canvas border border-subtle text-[10px] text-secondary"
            >
              {lbl}
            </span>
          ))}
        </div>
      )}
      {cue.originalText}
      {extraWarnings.length > 0 && (
        <p className="text-xs text-amber-800 mt-0.5">
          {extraWarnings.join(" · ")}
        </p>
      )}
    </>
  );
}

export function SrtCompareModal({
  taskId,
  batchId,
  fileName,
  videoDurationSec,
  getAccessToken,
  onRerunOcrStarted,
  isOpen,
  data,
  isLoading,
  errorMessage,
  isTranslatingAction = false,
  viewMode = "single",
  onChangeViewMode,
  onClose,
  onRefresh,
  onSelectMarketTab,
  onTranslateNow,
  onDownloadTranslated,
  onDownloadOriginal,
  onDownloadLabeled,
  srtSourceEngine,
  initialTab = "subtitles",
}: SrtCompareModalProps) {
  const engineBadge = getSrtSourceEngineBadge(srtSourceEngine);
  const [activeTab, setActiveTab] = useState<"subtitles" | "ocr">(initialTab);
  const [filterMode, setFilterMode] = useState<
    "all" | "over_budget" | "low_score"
  >("all");
  const [searchText, setSearchText] = useState("");
  const [showDownloadMenu, setShowDownloadMenu] = useState(false);
  const downloadMenuRef = useRef<HTMLDivElement | null>(null);
  const [srtScoreData, setSrtScoreData] = useState<TaskSrtScoreResponse | null>(
    null
  );
  const [selectedParallelCodes, setSelectedParallelCodes] = useState<string[]>(
    []
  );

  const effectiveTaskId = taskId || data?.taskId || null;
  const canOpenOcrTab = Boolean(effectiveTaskId && getAccessToken);

  useEffect(() => {
    if (!isOpen || !effectiveTaskId || !getAccessToken) {
      setSrtScoreData(null);
      setActiveTab("subtitles");
      setShowDownloadMenu(false);
      return;
    }
    setActiveTab(initialTab === "ocr" ? "ocr" : "subtitles");
    let active = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const score = await fetchTaskSrtScore(token, effectiveTaskId, false);
        if (active) setSrtScoreData(score);
      } catch {
        if (active) setSrtScoreData(null);
      }
    })();
    return () => {
      active = false;
    };
  }, [isOpen, effectiveTaskId, getAccessToken, initialTab]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (showDownloadMenu) {
        setShowDownloadMenu(false);
        return;
      }
      onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, showDownloadMenu, onClose]);

  useEffect(() => {
    if (!showDownloadMenu) return;
    const handleOutsideClick = (e: MouseEvent) => {
      if (
        downloadMenuRef.current &&
        !downloadMenuRef.current.contains(e.target as Node)
      ) {
        setShowDownloadMenu(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [showDownloadMenu]);

  const scoreCueByIndex = useMemo(() => {
    const map = new Map<number, SrtScoreCue>();
    for (const c of srtScoreData?.cues ?? []) {
      map.set(c.index, c);
    }
    return map;
  }, [srtScoreData]);

  const lowScoreThreshold = srtScoreData?.summary?.threshold ?? 60;
  const lowScoreCount = useMemo(() => {
    if (!srtScoreData?.available) return 0;
    return (data?.cues ?? []).filter((c) => {
      const sc = scoreCueByIndex.get(c.index);
      return sc?.score != null && sc.score < lowScoreThreshold;
    }).length;
  }, [srtScoreData, data, scoreCueByIndex, lowScoreThreshold]);

  const availableMarkets = useMemo(
    () => data?.availableTranslations ?? [],
    [data]
  );

  const hasTranslationContext = Boolean(
    data?.hasTranslatedSrt ||
      availableMarkets.length > 0 ||
      data?.marketName ||
      data?.translateStatus === "queued" ||
      data?.translateStatus === "translating" ||
      data?.translateStatus === "waiting_names" ||
      data?.translateStatus === "failed"
  );

  const canParallelCompare = availableMarkets.length > 1;
  const effectiveViewMode: SrtCompareViewMode =
    canParallelCompare && viewMode === "parallel" ? "parallel" : "single";

  useEffect(() => {
    if (!availableMarkets.length) {
      setSelectedParallelCodes([]);
      return;
    }
    const validCodes = availableMarkets.map((m) => m.marketCode.toUpperCase());
    setSelectedParallelCodes((prev) => {
      const kept = prev.filter((code) => validCodes.includes(code));
      if (kept.length > 0) return kept;
      const translatedCodes = availableMarkets
        .filter((m) => m.hasTranslatedSrt !== false)
        .map((m) => m.marketCode.toUpperCase());
      return translatedCodes.length > 0 ? translatedCodes : validCodes;
    });
  }, [availableMarkets]);

  const visibleParallelMarkets = useMemo(() => {
    if (!canParallelCompare) return [];
    const chosen = availableMarkets.filter((m) =>
      selectedParallelCodes.includes(m.marketCode.toUpperCase())
    );
    return chosen.length > 0 ? chosen : availableMarkets;
  }, [availableMarkets, canParallelCompare, selectedParallelCodes]);

  const toggleParallelCode = (code: string) => {
    const upper = code.toUpperCase();
    setSelectedParallelCodes((prev) => {
      if (prev.includes(upper)) {
        if (prev.length <= 1) return prev;
        return prev.filter((item) => item !== upper);
      }
      return [...prev, upper];
    });
  };

  const overBudgetCount = useMemo(() => {
    const cues = data?.cues || [];
    if (effectiveViewMode === "parallel") {
      return cues.filter((c) =>
        visibleParallelMarkets.some((m) =>
          Boolean(c.translationsByMarket?.[m.marketCode.toUpperCase()]?.overBudget)
        )
      ).length;
    }
    return cues.filter((c) => c.overBudget).length;
  }, [data, effectiveViewMode, visibleParallelMarkets]);

  const translatedCount = useMemo(
    () => (data?.cues || []).filter((c) => Boolean(c.translatedText)).length,
    [data]
  );

  const filteredCues = useMemo(() => {
    const cues = data?.cues || [];
    const q = searchText.trim().toLowerCase();
    return cues.filter((cue) => {
      if (filterMode === "over_budget") {
        const isOver =
          effectiveViewMode === "parallel"
            ? visibleParallelMarkets.some((m) =>
                Boolean(
                  cue.translationsByMarket?.[m.marketCode.toUpperCase()]
                    ?.overBudget
                )
              )
            : cue.overBudget;
        if (!isOver) return false;
      }
      if (filterMode === "low_score") {
        const sc = scoreCueByIndex.get(cue.index);
        if (sc?.score == null || sc.score >= lowScoreThreshold) {
          return false;
        }
      }
      if (!q) return true;
      if (
        cue.originalText.toLowerCase().includes(q) ||
        String(cue.index).includes(q)
      ) {
        return true;
      }
      if (effectiveViewMode === "parallel") {
        return visibleParallelMarkets.some((m) => {
          const text =
            cue.translationsByMarket?.[m.marketCode.toUpperCase()]
              ?.translatedText || "";
          return text.toLowerCase().includes(q);
        });
      }
      return cue.translatedText.toLowerCase().includes(q);
    });
  }, [
    data,
    filterMode,
    searchText,
    effectiveViewMode,
    visibleParallelMarkets,
    scoreCueByIndex,
    lowScoreThreshold,
  ]);

  if (!isOpen) return null;

  const badge = getTranslateBadge(
    data?.translateStatus,
    data?.translateProgressPct ?? 0
  );
  const canTranslate =
    Boolean(data?.hasOriginalSrt) &&
    data?.translateStatus !== "queued" &&
    data?.translateStatus !== "translating" &&
    data?.translateStatus !== "waiting_names" &&
    !isTranslatingAction;

  const hasDownloadOptions = Boolean(
    (data?.hasOriginalSrt && onDownloadOriginal) ||
      (data?.hasOriginalSrt && onDownloadLabeled) ||
      (effectiveViewMode === "single" && data?.hasTranslatedSrt)
  );

  const displayFileName = data?.fileName || fileName || "...";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 bg-slate-900/55 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="srt-compare-modal-title"
      onClick={onClose}
    >
      <div
        className={`w-full ${
          activeTab === "subtitles" && effectiveViewMode === "parallel"
            ? "max-w-[96vw]"
            : "max-w-6xl"
        } max-h-[92vh] flex flex-col rounded-2xl bg-surface border border-subtle shadow-2xl overflow-hidden transition-[max-width] duration-200`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header Row 1: Title + Primary Actions */}
        <header className="px-5 pt-4 pb-3 border-b border-subtle bg-canvas/60 space-y-2.5">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h3
                  id="srt-compare-modal-title"
                  className="text-sm sm:text-base font-bold text-primary truncate max-w-full"
                  title={displayFileName}
                >
                  {hasTranslationContext ? "Đối chiếu phụ đề" : "Chi tiết phụ đề"}{" "}
                  — {displayFileName}
                </h3>
                {hasTranslationContext && (
                  <span className={badge.cls}>{badge.label}</span>
                )}
                {engineBadge && (
                  <span
                    className={engineBadge.className}
                    title={engineBadge.title}
                  >
                    {engineBadge.label}
                  </span>
                )}
              </div>

              {(hasTranslationContext || data?.translationModel) && (
                <p className="text-xs text-secondary mt-1 truncate">
                  {effectiveViewMode === "parallel"
                    ? `So sánh song song ${visibleParallelMarkets.length}/${availableMarkets.length} thị trường`
                    : data?.marketName
                      ? `[${data.marketCode}] ${data.marketName} (${data.targetLanguage}) · Ngân sách ${formatCharsPerSecond(data.charsPerSecond)} ký tự/giây`
                      : "Chưa gán thị trường mục tiêu"}
                  {data?.translationModel ? ` · ${data.translationModel}` : ""}
                </p>
              )}

              {engineBadge?.isFallback && (
                <p
                  role="status"
                  className="mt-1.5 text-[11px] text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1"
                >
                  {engineBadge.title}
                </p>
              )}
            </div>

            {/* Compact right-side action bar */}
            <div className="flex items-center gap-1.5 shrink-0">
              {data?.hasOriginalSrt && (
                <button
                  type="button"
                  onClick={onTranslateNow}
                  disabled={!canTranslate}
                  className="h-8 px-3 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50 cursor-pointer"
                >
                  {isTranslatingAction ||
                  data?.translateStatus === "queued" ||
                  data?.translateStatus === "translating"
                    ? "Đang dịch..."
                    : data?.hasTranslatedSrt
                      ? "Dịch lại"
                      : "Dịch ngay"}
                </button>
              )}

              {hasDownloadOptions && (
                <div className="relative" ref={downloadMenuRef}>
                  <button
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded={showDownloadMenu}
                    onClick={() => setShowDownloadMenu((prev) => !prev)}
                    className="h-8 px-3 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary inline-flex items-center gap-1.5 transition-colors cursor-pointer"
                  >
                    <span>Tải xuống</span>
                    <span className="text-[10px] text-secondary" aria-hidden="true">
                      ▼
                    </span>
                  </button>
                  {showDownloadMenu && (
                    <div
                      role="menu"
                      aria-label="Tùy chọn tải phụ đề"
                      className="absolute right-0 mt-1.5 w-56 rounded-xl bg-surface border border-subtle shadow-xl py-1 z-40"
                    >
                      {data?.hasOriginalSrt && onDownloadOriginal && (
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setShowDownloadMenu(false);
                            onDownloadOriginal();
                          }}
                          className="w-full text-left px-3.5 py-2 text-xs font-medium text-primary hover:bg-canvas transition-colors cursor-pointer"
                        >
                          Phụ đề SRT gốc
                        </button>
                      )}
                      {data?.hasOriginalSrt && onDownloadLabeled && (
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setShowDownloadMenu(false);
                            onDownloadLabeled();
                          }}
                          className="w-full text-left px-3.5 py-2 text-xs font-medium text-primary hover:bg-canvas transition-colors cursor-pointer"
                        >
                          SRT có nhãn người nói
                        </button>
                      )}
                      {effectiveViewMode === "single" &&
                        data?.hasTranslatedSrt && (
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              setShowDownloadMenu(false);
                              onDownloadTranslated(data.marketCode);
                            }}
                            className="w-full text-left px-3.5 py-2 text-xs font-medium text-primary hover:bg-canvas transition-colors cursor-pointer"
                          >
                            SRT đã dịch
                            {data.marketCode ? ` (${data.marketCode})` : ""}
                          </button>
                        )}
                    </div>
                  )}
                </div>
              )}

              <button
                type="button"
                onClick={onRefresh}
                disabled={isLoading}
                className="h-8 px-2.5 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-secondary hover:text-primary transition-colors disabled:opacity-50 cursor-pointer"
              >
                Làm mới
              </button>

              <button
                type="button"
                onClick={onClose}
                aria-label="Đóng"
                title="Đóng (Esc)"
                className="h-8 w-8 rounded-lg border border-subtle bg-surface hover:bg-canvas text-sm font-bold text-secondary hover:text-primary inline-flex items-center justify-center transition-colors cursor-pointer"
              >
                ×
              </button>
            </div>
          </div>

          {/* Header Row 2: Modal View Tabs (Subtitles vs OCR ROI) */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div
              role="tablist"
              aria-label="Chế độ xem chi tiết video"
              className="inline-flex items-center gap-1 rounded-xl bg-surface border border-subtle p-1"
            >
              <button
                id="srt-modal-tab-subtitles"
                type="button"
                role="tab"
                aria-selected={activeTab === "subtitles"}
                aria-controls="srt-modal-panel-subtitles"
                onClick={() => setActiveTab("subtitles")}
                className={`h-7 px-3 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
                  activeTab === "subtitles"
                    ? "bg-accent text-white shadow-xs"
                    : "text-secondary hover:text-primary hover:bg-canvas"
                }`}
              >
                Nội dung phụ đề
                {data?.cues?.length ? ` (${data.cues.length})` : ""}
              </button>
              {canOpenOcrTab && (
                <button
                  id="srt-modal-tab-ocr"
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "ocr"}
                  aria-controls="srt-modal-panel-ocr"
                  onClick={() => setActiveTab("ocr")}
                  className={`h-7 px-3 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
                    activeTab === "ocr"
                      ? "bg-accent text-white shadow-xs"
                      : "text-secondary hover:text-primary hover:bg-canvas"
                  }`}
                >
                  Chọn vùng OCR
                </button>
              )}
            </div>

            {activeTab === "subtitles" &&
              canParallelCompare &&
              onChangeViewMode && (
                <div
                  className="inline-flex items-center rounded-lg border border-subtle bg-surface p-0.5 shrink-0"
                  role="group"
                  aria-label="Chế độ đối chiếu thị trường"
                >
                  <button
                    type="button"
                    disabled={isLoading}
                    onClick={() => onChangeViewMode("single")}
                    className={`h-7 px-2.5 rounded-md text-xs font-semibold transition-colors cursor-pointer ${
                      effectiveViewMode === "single"
                        ? "bg-accent text-white shadow-xs"
                        : "text-secondary hover:text-primary"
                    }`}
                  >
                    Từng thị trường
                  </button>
                  <button
                    type="button"
                    disabled={isLoading}
                    onClick={() => onChangeViewMode("parallel")}
                    className={`h-7 px-2.5 rounded-md text-xs font-semibold transition-colors cursor-pointer ${
                      effectiveViewMode === "parallel"
                        ? "bg-accent text-white shadow-xs"
                        : "text-secondary hover:text-primary"
                    }`}
                  >
                    So sánh song song
                  </button>
                </div>
              )}
          </div>
        </header>

        {/* Tab 2: OCR ROI Editor (scrollable independently inside modal body) */}
        {activeTab === "ocr" && canOpenOcrTab && effectiveTaskId && getAccessToken ? (
          <div
            id="srt-modal-panel-ocr"
            role="tabpanel"
            aria-labelledby="srt-modal-tab-ocr"
            className="flex-1 min-h-0 overflow-y-auto"
          >
            <OcrRoiEditorPanel
              taskId={effectiveTaskId}
              batchId={batchId}
              fileName={displayFileName}
              videoDurationSec={videoDurationSec}
              getAccessToken={getAccessToken}
              onRerunStarted={() => {
                onRerunOcrStarted?.();
                onClose();
              }}
              onClose={() => setActiveTab("subtitles")}
            />
          </div>
        ) : (
          <div
            id="srt-modal-panel-subtitles"
            role="tabpanel"
            aria-labelledby="srt-modal-tab-subtitles"
            className="flex-1 min-h-0 flex flex-col overflow-hidden"
          >
            {/* Market Bar */}
            {data && availableMarkets.length > 0 && (
              <div className="px-5 py-2 border-b border-subtle bg-canvas/40 flex flex-wrap items-center gap-1.5 text-xs">
                <span className="text-[11px] font-semibold text-muted mr-1">
                  {effectiveViewMode === "parallel"
                    ? `Cột thị trường (${visibleParallelMarkets.length}/${availableMarkets.length}):`
                    : `Thị trường (${availableMarkets.length}):`}
                </span>
                {availableMarkets.map((item) => {
                  const codeUpper = item.marketCode.toUpperCase();
                  const { dotClass, suffix } = getMarketStatusDot(item);

                  if (effectiveViewMode === "parallel") {
                    const isChecked = selectedParallelCodes.includes(codeUpper);
                    return (
                      <button
                        key={codeUpper}
                        type="button"
                        disabled={isLoading}
                        onClick={() => toggleParallelCode(codeUpper)}
                        className={`h-7 px-2.5 rounded-lg font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer ${
                          isChecked
                            ? "bg-selected text-accent border border-indigo-200"
                            : "bg-surface text-secondary border border-subtle hover:text-primary hover:bg-canvas"
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotClass}`}
                          aria-hidden="true"
                        />
                        <span>
                          [{item.marketCode}] {item.marketName}
                          {suffix}
                        </span>
                      </button>
                    );
                  }

                  const isActive =
                    (data.marketCode || "").toUpperCase() === codeUpper;
                  return (
                    <button
                      key={codeUpper}
                      type="button"
                      disabled={isLoading}
                      onClick={() => onSelectMarketTab(item.marketCode)}
                      className={`h-7 px-2.5 rounded-lg font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer ${
                        isActive
                          ? "bg-accent text-white shadow-xs"
                          : "bg-surface text-secondary border border-subtle hover:text-primary hover:bg-canvas"
                      }`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                          isActive ? "bg-white" : dotClass
                        }`}
                        aria-hidden="true"
                      />
                      <span>
                        [{item.marketCode}] {item.marketName}
                        {suffix}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Error banner */}
            {(errorMessage || data?.translateErrorMessage) && (
              <div
                role="alert"
                className="mx-5 mt-3 p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium"
              >
                {errorMessage || data?.translateErrorMessage}
              </div>
            )}

            {/* Filter & Search Toolbar */}
            {data && data.cues.length > 0 && (
              <div className="px-5 py-2.5 border-b border-subtle bg-surface flex flex-wrap items-center justify-between gap-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setFilterMode("all")}
                    className={`h-7 px-2.5 rounded-lg font-semibold transition-colors cursor-pointer ${
                      filterMode === "all"
                        ? "bg-accent text-white"
                        : "bg-canvas text-secondary border border-subtle hover:text-primary"
                    }`}
                  >
                    Tất cả ({data.cues.length})
                  </button>
                  {hasTranslationContext && (
                    <button
                      type="button"
                      onClick={() => setFilterMode("over_budget")}
                      className={`h-7 px-2.5 rounded-lg font-semibold transition-colors cursor-pointer ${
                        filterMode === "over_budget"
                          ? "bg-amber-600 text-white"
                          : "bg-canvas text-secondary border border-subtle hover:text-primary"
                      }`}
                    >
                      Vượt ngân sách ({overBudgetCount})
                    </button>
                  )}
                  {srtScoreData?.available && (
                    <>
                      <button
                        type="button"
                        onClick={() => setFilterMode("low_score")}
                        className={`h-7 px-2.5 rounded-lg font-semibold transition-colors cursor-pointer ${
                          filterMode === "low_score"
                            ? "bg-rose-600 text-white"
                            : "bg-canvas text-secondary border border-subtle hover:text-primary"
                        }`}
                      >
                        Độ tin cậy thấp ({lowScoreCount})
                      </button>
                      {srtScoreData.summary && (
                        <span
                          className={
                            srtScoreData.summary.score >= 80
                              ? BADGE_EMERALD
                              : srtScoreData.summary.score >= lowScoreThreshold
                                ? BADGE_AMBER
                                : BADGE_ROSE
                          }
                        >
                          Điểm SRT: {srtScoreData.summary.score}/100
                        </span>
                      )}
                    </>
                  )}
                  {data.speakerCount != null && (
                    <span className="text-muted">
                      {data.speakerCount} loại giọng đọc
                    </span>
                  )}
                  {hasTranslationContext && effectiveViewMode === "single" && (
                    <span className="text-muted">
                      Đã dịch: {translatedCount}/{data.cues.length}
                    </span>
                  )}
                </div>

                <input
                  type="search"
                  value={searchText}
                  onChange={(e) => setSearchText(e.target.value)}
                  placeholder={
                    hasTranslationContext
                      ? "Tìm trong SRT gốc hoặc bản dịch..."
                      : "Tìm trong nội dung phụ đề..."
                  }
                  className="w-full sm:w-64 h-8 px-3 rounded-lg bg-canvas border border-subtle text-xs text-primary placeholder:text-muted focus:border-accent focus:outline-none"
                />
              </div>
            )}

            {/* Scrollable Table Body */}
            <div className="flex-1 min-h-0 overflow-auto">
              {isLoading ? (
                <div className="p-10 text-center text-xs sm:text-sm text-secondary">
                  Đang tải dữ liệu phụ đề SRT...
                </div>
              ) : !data ? (
                <div className="p-10 text-center text-xs sm:text-sm text-secondary">
                  Không có dữ liệu hiển thị.
                </div>
              ) : !data.hasOriginalSrt ? (
                <div className="p-10 text-center">
                  <p className="text-sm font-bold text-primary">
                    Video này chưa có file SRT gốc
                  </p>
                </div>
              ) : effectiveViewMode === "parallel" ? (
                <table className="w-full text-left border-collapse table-fixed text-xs">
                  <colgroup>
                    <col className="w-28" />
                    <col className="w-72" />
                    {visibleParallelMarkets.map((m) => (
                      <col key={m.marketCode} className="w-72" />
                    ))}
                  </colgroup>
                  <thead className="text-[11px] uppercase tracking-wider text-muted">
                    <tr>
                      <th
                        scope="col"
                        className="sticky left-0 top-0 z-30 bg-canvas border-b border-subtle py-2.5 px-3 font-semibold"
                      >
                        # / Thời gian
                      </th>
                      <th
                        scope="col"
                        className="sticky left-28 top-0 z-30 bg-canvas border-b border-r border-subtle py-2.5 px-3 font-semibold shadow-[2px_0_6px_-2px_rgba(0,0,0,0.08)]"
                      >
                        SRT gốc
                      </th>
                      {visibleParallelMarkets.map((m) => {
                        const { dotClass } = getMarketStatusDot(m);
                        return (
                          <th
                            key={m.marketCode}
                            scope="col"
                            className="sticky top-0 z-10 bg-canvas border-b border-subtle py-2.5 px-3 font-semibold"
                          >
                            <div className="flex items-center justify-between gap-2 normal-case tracking-normal">
                              <div className="min-w-0 flex items-center gap-1.5">
                                <span
                                  className={`w-2 h-2 rounded-full shrink-0 ${dotClass}`}
                                  aria-hidden="true"
                                />
                                <span
                                  className="font-bold text-primary truncate"
                                  title={`[${m.marketCode}] ${m.marketName} (${m.targetLanguage})`}
                                >
                                  [{m.marketCode}] {m.marketName}
                                </span>
                              </div>
                              {m.hasTranslatedSrt !== false && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    onDownloadTranslated(m.marketCode)
                                  }
                                  className="shrink-0 px-2 py-0.5 rounded border border-subtle bg-surface hover:bg-elevated text-[10px] font-semibold text-primary transition-colors cursor-pointer"
                                >
                                  Tải SRT
                                </button>
                              )}
                            </div>
                          </th>
                        );
                      })}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle align-top">
                    {filteredCues.length === 0 ? (
                      <tr>
                        <td
                          colSpan={2 + visibleParallelMarkets.length}
                          className="py-8 text-center text-secondary"
                        >
                          Không có dòng phụ đề nào khớp bộ lọc.
                        </td>
                      </tr>
                    ) : (
                      filteredCues.map((cue) => (
                        <tr
                          key={cue.index}
                          className="hover:bg-canvas/40 transition-colors"
                        >
                          <td className="sticky left-0 z-20 bg-surface py-2.5 px-3 font-mono text-[11px] text-secondary whitespace-nowrap">
                            <div className="font-bold text-primary">
                              #{cue.index}
                            </div>
                            <div>{cue.start}</div>
                            <div className="text-muted">{cue.end}</div>
                            <div className="text-[10px] font-semibold text-primary mt-0.5">
                              {cue.durationSec.toFixed(2)}s
                            </div>
                          </td>
                          <td className="sticky left-28 z-20 bg-surface py-2.5 px-3 text-primary whitespace-pre-wrap break-words leading-relaxed border-r border-subtle shadow-[2px_0_6px_-2px_rgba(0,0,0,0.06)]">
                            {renderOriginalCueContent(
                              cue,
                              data.speakerCount,
                              scoreCueByIndex.get(cue.index),
                              lowScoreThreshold
                            )}
                          </td>
                          {visibleParallelMarkets.map((m) => {
                            const codeUpper = m.marketCode.toUpperCase();
                            const cell = cue.translationsByMarket?.[codeUpper];
                            const status = m.translateStatus ?? "idle";
                            return (
                              <td
                                key={codeUpper}
                                className={`py-2.5 px-3 whitespace-pre-wrap break-words leading-relaxed ${
                                  cell?.overBudget ? "bg-amber-50/70" : ""
                                }`}
                              >
                                {cell?.translatedText ? (
                                  <div className="space-y-1.5">
                                    <p className="text-primary">
                                      {cell.translatedText}
                                    </p>
                                    <span
                                      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold ${
                                        cell.overBudget
                                          ? "bg-amber-100 text-amber-900 border border-amber-300"
                                          : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                      }`}
                                    >
                                      {cell.translatedCharCount}/{cell.maxChars}
                                    </span>
                                  </div>
                                ) : status === "translating" ? (
                                  <span className="text-accent italic">
                                    Đang dịch ({m.translateProgressPct ?? 0}%)...
                                  </span>
                                ) : status === "queued" ? (
                                  <span className="text-amber-700 italic">
                                    Chờ dịch
                                  </span>
                                ) : status === "failed" ? (
                                  <span className="text-rose-700 italic">
                                    Lỗi dịch
                                  </span>
                                ) : (
                                  <span className="text-muted italic">
                                    Chưa dịch
                                  </span>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              ) : !hasTranslationContext ? (
                /* Clean 3-column view when video has no translation yet */
                <table className="w-full text-left border-collapse text-xs">
                  <thead className="sticky top-0 z-10 bg-canvas border-b border-subtle text-[11px] uppercase tracking-wider text-muted">
                    <tr>
                      <th
                        scope="col"
                        className="w-14 py-2.5 px-3 font-semibold text-center"
                      >
                        #
                      </th>
                      <th scope="col" className="w-36 py-2.5 px-3 font-semibold">
                        Thời gian
                      </th>
                      <th scope="col" className="py-2.5 px-3 font-semibold">
                        Nội dung phụ đề gốc
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle align-top">
                    {filteredCues.length === 0 ? (
                      <tr>
                        <td
                          colSpan={3}
                          className="py-8 text-center text-secondary"
                        >
                          Không có dòng phụ đề nào khớp bộ lọc.
                        </td>
                      </tr>
                    ) : (
                      filteredCues.map((cue) => (
                        <tr
                          key={cue.index}
                          className="hover:bg-canvas/50 transition-colors"
                        >
                          <td className="py-2.5 px-3 text-center font-mono text-muted">
                            {cue.index}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-secondary whitespace-nowrap">
                            <div>{cue.start}</div>
                            <div className="text-muted">{cue.end}</div>
                            <div className="text-[10px] font-semibold text-primary mt-0.5">
                              {cue.durationSec.toFixed(2)}s
                            </div>
                          </td>
                          <td className="py-2.5 px-3 text-primary whitespace-pre-wrap break-words leading-relaxed">
                            {renderOriginalCueContent(
                              cue,
                              data.speakerCount,
                              scoreCueByIndex.get(cue.index),
                              lowScoreThreshold
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              ) : (
                /* Balanced 5-column comparison view for translated / market-assigned tasks */
                <table className="w-full text-left border-collapse text-xs">
                  <thead className="sticky top-0 z-10 bg-canvas border-b border-subtle text-[11px] uppercase tracking-wider text-muted">
                    <tr>
                      <th
                        scope="col"
                        className="w-12 py-2.5 px-3 font-semibold text-center"
                      >
                        #
                      </th>
                      <th scope="col" className="w-36 py-2.5 px-3 font-semibold">
                        Thời gian
                      </th>
                      <th scope="col" className="w-[42%] py-2.5 px-3 font-semibold">
                        SRT gốc
                      </th>
                      <th scope="col" className="w-[42%] py-2.5 px-3 font-semibold">
                        SRT sau dịch{" "}
                        {data.targetLanguage ? `(${data.targetLanguage})` : ""}
                      </th>
                      <th
                        scope="col"
                        className="w-28 py-2.5 px-3 font-semibold text-right"
                      >
                        Ngân sách
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle align-top">
                    {filteredCues.length === 0 ? (
                      <tr>
                        <td
                          colSpan={5}
                          className="py-8 text-center text-secondary"
                        >
                          Không có dòng phụ đề nào khớp bộ lọc.
                        </td>
                      </tr>
                    ) : (
                      filteredCues.map((cue) => (
                        <tr
                          key={cue.index}
                          className={
                            cue.overBudget
                              ? "bg-amber-50/60 hover:bg-amber-50"
                              : "hover:bg-canvas/50"
                          }
                        >
                          <td className="py-2.5 px-3 text-center font-mono text-muted">
                            {cue.index}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-secondary whitespace-nowrap">
                            <div>{cue.start}</div>
                            <div className="text-muted">{cue.end}</div>
                            <div className="text-[10px] font-semibold text-primary mt-0.5">
                              {cue.durationSec.toFixed(2)}s
                            </div>
                          </td>
                          <td className="py-2.5 px-3 text-primary whitespace-pre-wrap break-words leading-relaxed">
                            {renderOriginalCueContent(
                              cue,
                              data.speakerCount,
                              scoreCueByIndex.get(cue.index),
                              lowScoreThreshold
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-primary whitespace-pre-wrap break-words leading-relaxed">
                            {cue.translatedText ? (
                              cue.translatedText
                            ) : (
                              <span className="text-muted italic">
                                Chưa dịch
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono whitespace-nowrap">
                            {cue.translatedText ? (
                              <span
                                className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold ${
                                  cue.overBudget
                                    ? "bg-amber-100 text-amber-900 border border-amber-300"
                                    : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                }`}
                              >
                                {cue.translatedCharCount}/{cue.maxChars}
                              </span>
                            ) : (
                              <span className="text-muted">
                                tối đa {cue.maxChars}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
