import React from "react";
import type {
  ScriptDisplayMode,
  ScriptFontSize,
  ScriptSearchMode,
  TranscriptResponse,
  VideoItem,
} from "../../../types/api.ts";
import {
  buildFormattedScriptText,
  buildYouTubeTimestampUrl,
  computeScriptStats,
  splitTextByHighlight,
} from "../utils/scriptUtils.ts";
import {
  buildScriptTxtContent,
  formatDateYYYYMMDD,
  sanitizeFileSegment,
} from "../utils/zipUtils.ts";

interface ScriptReaderPanelProps {
  activeChannelTitle?: string;
  selectedVideo: VideoItem | null;
  transcript: TranscriptResponse | null;
  isLoadingTranscript: boolean;
  transcriptError: string | null;
  displayMode: ScriptDisplayMode;
  onChangeDisplayMode: (mode: ScriptDisplayMode) => void;
  searchQuery: string;
  onChangeSearchQuery: (q: string) => void;
  searchMode: ScriptSearchMode;
  onChangeSearchMode: (mode: ScriptSearchMode) => void;
  fontSize: ScriptFontSize;
  onChangeFontSize: (size: ScriptFontSize) => void;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
}

const FONT_SIZE_CLASSES: Record<ScriptFontSize, string> = {
  sm: "text-sm leading-relaxed",
  base: "text-[16px] leading-[1.78]",
  lg: "text-[18px] leading-[1.82]",
};

function HighlightedText({
  text,
  query,
}: {
  text: string;
  query: string;
}) {
  const parts = React.useMemo(() => splitTextByHighlight(text, query), [text, query]);
  return (
    <>
      {parts.map((part, i) =>
        part.match ? (
          <mark
            key={i}
            className="bg-highlight text-primary font-medium px-0.5 rounded"
          >
            {part.text}
          </mark>
        ) : (
          <React.Fragment key={i}>{part.text}</React.Fragment>
        )
      )}
    </>
  );
}

export const ScriptReaderPanel: React.FC<ScriptReaderPanelProps> = ({
  activeChannelTitle,
  selectedVideo,
  transcript,
  isLoadingTranscript,
  transcriptError,
  displayMode,
  onChangeDisplayMode,
  searchQuery,
  onChangeSearchQuery,
  searchMode,
  onChangeSearchMode,
  fontSize,
  onChangeFontSize,
  searchInputRef,
}) => {
  const [copyStatus, setCopyStatus] = React.useState<"idle" | "copied" | "error">("idle");

  const stats = React.useMemo(() => computeScriptStats(transcript), [transcript]);

  const cleanQuery = searchQuery.trim().toLowerCase();

  const matchingSegmentsCount = React.useMemo(() => {
    if (!transcript || !cleanQuery) return 0;
    return (transcript.segments || []).filter((s) =>
      s.text.toLowerCase().includes(cleanQuery)
    ).length;
  }, [transcript, cleanQuery]);

  const visibleSegments = React.useMemo(() => {
    if (!transcript) return [];
    const segs = transcript.segments || [];
    if (!cleanQuery || searchMode === "highlight") {
      return segs;
    }
    return segs.filter((s) => s.text.toLowerCase().includes(cleanQuery));
  }, [transcript, cleanQuery, searchMode]);

  const formattedCopyText = React.useMemo(
    () =>
      buildFormattedScriptText(
        transcript,
        displayMode,
        searchQuery,
        searchMode
      ),
    [transcript, displayMode, searchQuery, searchMode]
  );

  const handleCopy = async () => {
    if (!formattedCopyText) return;
    try {
      await navigator.clipboard.writeText(formattedCopyText);
      setCopyStatus("copied");
      setTimeout(() => setCopyStatus("idle"), 1800);
    } catch {
      setCopyStatus("error");
      setTimeout(() => setCopyStatus("idle"), 1800);
    }
  };

  const handleDownloadSingleTxt = () => {
    if (!transcript || !selectedVideo) return;
    const rawPlain =
      transcript.plainText ||
      (transcript.segments || []).map((s) => s.text).join(" ");
    if (!rawPlain.trim()) return;

    const safeChannel = sanitizeFileSegment(activeChannelTitle || "Channel", 50);
    const safeDate = formatDateYYYYMMDD(new Date());
    const safeTitle = sanitizeFileSegment(selectedVideo.title || "Video", 80);
    const fileName = `${safeChannel}_${safeDate}_${safeTitle}.txt`;
    const content = buildScriptTxtContent(selectedVideo.title, rawPlain);

    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  };

  const cycleFontSize = (direction: "down" | "up") => {
    const order: ScriptFontSize[] = ["sm", "base", "lg"];
    const idx = order.indexOf(fontSize);
    if (direction === "down" && idx > 0) {
      onChangeFontSize(order[idx - 1]);
    } else if (direction === "up" && idx < order.length - 1) {
      onChangeFontSize(order[idx + 1]);
    }
  };

  const isWhisperSource = transcript?.source === "groq-whisper";

  return (
    <section
      aria-label="Trình đọc Script và Phụ đề gốc"
      className="lg:col-span-6 flex flex-col bg-surface border border-subtle rounded-2xl overflow-hidden shadow-[0_1px_3px_rgba(17,24,39,0.05)] lg:sticky lg:top-[172px]"
    >
      {/* Editorial Reader Header */}
      <div className="px-4 py-3 border-b border-subtle bg-elevated/40 flex flex-col gap-2.5">
        <div className="flex items-center justify-between gap-2.5">
          <div className="min-w-0 flex-1 flex items-center gap-2">
            <h2
              className="font-display text-sm font-bold text-primary truncate"
              title={selectedVideo?.title || "Chưa chọn video"}
            >
              {selectedVideo ? selectedVideo.title : "Chưa chọn video"}
            </h2>
            {transcript && (
              <span
                className={`shrink-0 text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                  isWhisperSource
                    ? "bg-ai-subtle text-ai border-ai"
                    : "bg-selected text-accent border-indigo-200"
                }`}
              >
                {transcript.language} •{" "}
                {isWhisperSource
                  ? "Whisper AI"
                  : transcript.isGenerated
                  ? "Auto CC"
                  : "CC"}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={handleDownloadSingleTxt}
              disabled={!transcript}
              title="Tải file .txt lẻ của video này"
              className="bg-surface hover:bg-elevated disabled:opacity-40 disabled:pointer-events-none text-secondary hover:text-primary text-xs font-medium px-2.5 py-1.5 rounded-lg border border-subtle hover:border-strong shadow-sm transition flex items-center gap-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
            >
              <svg
                className="w-3.5 h-3.5"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" x2="12" y1="15" y2="3" />
              </svg>
              <span>.TXT</span>
            </button>

            <button
              type="button"
              onClick={handleCopy}
              disabled={!transcript || !formattedCopyText}
              className="bg-surface hover:bg-elevated disabled:opacity-40 disabled:pointer-events-none text-primary text-xs font-semibold px-3 py-1.5 rounded-lg border border-subtle hover:border-strong shadow-sm transition flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
            >
              <svg
                className="w-3.5 h-3.5 text-accent"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                {copyStatus === "copied" ? (
                  <polyline points="20 6 9 17 4 12" />
                ) : (
                  <>
                    <rect width="14" height="14" x="8" y="8" rx="2" ry="2" />
                    <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
                  </>
                )}
              </svg>
              <span>
                {copyStatus === "copied"
                  ? "Đã Copy!"
                  : copyStatus === "error"
                  ? "Lỗi Copy"
                  : "Copy Script"}
              </span>
            </button>
          </div>
        </div>

        {/* Reader Toolbar: Display Mode, Font Size & Search */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
          <div className="flex flex-wrap items-center gap-2">
            {/* Plain vs Timestamp Mode */}
            <div
              role="group"
              aria-label="Chế độ hiển thị kịch bản"
              className="inline-flex rounded-lg bg-elevated p-0.5 border border-subtle"
            >
              <button
                type="button"
                aria-pressed={displayMode === "plain"}
                onClick={() => onChangeDisplayMode("plain")}
                className={`px-2.5 py-1 text-xs rounded-md font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  displayMode === "plain"
                    ? "bg-accent text-white shadow-sm"
                    : "text-secondary hover:text-primary"
                }`}
              >
                Liền mạch
              </button>
              <button
                type="button"
                aria-pressed={displayMode === "timestamp"}
                onClick={() => onChangeDisplayMode("timestamp")}
                className={`px-2.5 py-1 text-xs rounded-md font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  displayMode === "timestamp"
                    ? "bg-accent text-white shadow-sm"
                    : "text-secondary hover:text-primary"
                }`}
              >
                Mốc [mm:ss]
              </button>
            </div>

            {/* Editorial Font Size Controls (A- / A+) */}
            <div
              role="group"
              aria-label="Cỡ chữ đọc Script"
              className="inline-flex items-center rounded-lg bg-elevated p-0.5 border border-subtle"
            >
              <button
                type="button"
                onClick={() => cycleFontSize("down")}
                disabled={fontSize === "sm"}
                title="Giảm cỡ chữ"
                className="px-2 py-1 text-xs font-serif font-semibold text-secondary hover:text-primary disabled:opacity-40 rounded"
              >
                A-
              </button>
              <span className="text-[10px] font-mono text-muted px-1 select-none">|</span>
              <button
                type="button"
                onClick={() => cycleFontSize("up")}
                disabled={fontSize === "lg"}
                title="Tăng cỡ chữ"
                className="px-2 py-1 text-xs font-serif font-semibold text-secondary hover:text-primary disabled:opacity-40 rounded"
              >
                A+
              </button>
            </div>
          </div>

          {/* Search Input + Highlight/Filter Toggle */}
          <div className="flex items-center gap-1.5 flex-1 sm:flex-initial justify-end">
            <div className="relative flex-1 sm:w-52">
              <input
                ref={searchInputRef}
                type="search"
                value={searchQuery}
                onChange={(e) => onChangeSearchQuery(e.target.value)}
                placeholder="Tìm từ khóa (/)..."
                aria-label="Tìm từ khóa trong Script"
                className="w-full bg-surface border border-subtle focus:border-focus focus:ring-2 focus:ring-indigo-500/20 rounded-lg pl-2.5 pr-14 py-1 text-xs text-primary placeholder-muted outline-none transition"
              />
              {cleanQuery && transcript && (
                <span className="absolute right-2 top-1/2 -translate-y-1/2 text-[10px] font-mono tabular-nums bg-elevated text-secondary px-1.5 py-0.5 rounded">
                  {matchingSegmentsCount} câu
                </span>
              )}
            </div>

            {cleanQuery && (
              <button
                type="button"
                onClick={() =>
                  onChangeSearchMode(
                    searchMode === "highlight" ? "filter" : "highlight"
                  )
                }
                title="Chuyển đổi giữa Tô sáng toàn bài và Chỉ lọc câu khớp"
                className={`px-2 py-1 text-[11px] rounded-lg border font-medium transition whitespace-nowrap ${
                  searchMode === "filter"
                    ? "bg-selected text-accent border-indigo-300"
                    : "bg-surface text-secondary border-subtle hover:bg-elevated"
                }`}
              >
                {searchMode === "filter" ? "Đang lọc câu" : "Tô sáng"}
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Main Script Reading Canvas */}
      <article
        className={`p-4 sm:p-5 max-h-[calc(100vh-275px)] min-h-[340px] overflow-y-auto text-primary select-text ${FONT_SIZE_CLASSES[fontSize]}`}
      >
        {isLoadingTranscript ? (
          <div className="py-14 flex flex-col items-center justify-center gap-3 text-center">
            <div className="w-8 h-8 border-2 border-indigo-200 border-t-indigo-600 rounded-full animate-spin" />
            <p className="font-display text-sm font-semibold text-primary">
              Đang trích xuất kịch bản...
            </p>
            <div className="w-full max-w-md space-y-2 pt-1 animate-pulse">
              <div className="h-3.5 bg-elevated rounded w-full" />
              <div className="h-3.5 bg-elevated rounded w-11/12" />
              <div className="h-3.5 bg-elevated rounded w-4/5" />
            </div>
          </div>
        ) : transcriptError ? (
          <div
            role="alert"
            className="p-5 bg-amber-50 border border-amber-200 rounded-xl text-amber-900 text-sm flex items-start gap-3"
          >
            <svg
              className="w-5 h-5 text-amber-600 shrink-0 mt-0.5"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
              <path d="M12 9v4" />
              <path d="M12 17h.01" />
            </svg>
            <div>
              <div className="font-display font-semibold mb-1">
                Không lấy được Script cho video này
              </div>
              <div className="text-xs text-amber-800 leading-relaxed">
                {transcriptError}
              </div>
            </div>
          </div>
        ) : !transcript ? (
          <div className="text-center py-20 px-4 flex flex-col items-center gap-2 text-muted">
            <div className="w-10 h-10 rounded-xl bg-elevated border border-subtle flex items-center justify-center text-secondary">
              <svg
                className="w-5 h-5"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.75"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" />
                <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />
              </svg>
            </div>
            <h3 className="font-display text-sm font-semibold text-primary">
              Chọn một video
            </h3>
          </div>
        ) : !formattedCopyText ? (
          <div className="text-center py-16 text-muted text-sm">
            Không có câu nào khớp với từ khóa{" "}
            <strong className="text-primary">"{searchQuery}"</strong>.
          </div>
        ) : displayMode === "plain" ? (
          <div className="prose max-w-[72ch] whitespace-pre-wrap break-words">
            <HighlightedText text={formattedCopyText} query={searchQuery} />
          </div>
        ) : visibleSegments.length > 0 ? (
          <div className="flex flex-col gap-2">
            {visibleSegments.map((seg, idx) => (
              <div
                key={`${seg.timestamp}-${idx}`}
                className="group flex items-baseline gap-3 py-1 px-2 -mx-2 rounded-lg hover:bg-elevated/70 transition"
              >
                <a
                  href={buildYouTubeTimestampUrl(transcript.videoId, seg.start)}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Mở video YouTube tại mốc thời gian này"
                  className="font-mono text-xs font-medium tabular-nums text-accent bg-selected hover:bg-indigo-100 border border-indigo-200/80 px-2 py-0.5 rounded shrink-0 transition"
                >
                  [{seg.timestamp}]
                </a>
                <span className="flex-1">
                  <HighlightedText text={seg.text} query={searchQuery} />
                </span>
              </div>
            ))}
          </div>
        ) : (
          <div className="whitespace-pre-wrap break-words">
            <HighlightedText text={formattedCopyText} query={searchQuery} />
          </div>
        )}
      </article>

      {/* Editorial Footer Metadata Bar */}
      {transcript && (
        <footer className="px-4 py-2 border-t border-subtle bg-elevated/40 flex items-center gap-3 text-xs text-secondary font-mono tabular-nums">
          <span>{stats.wordCount.toLocaleString("en-US")} từ</span>
          <span>•</span>
          <span>{stats.segmentCount.toLocaleString("en-US")} câu</span>
          <span>•</span>
          <span>~{stats.readingMinutes} phút đọc</span>
        </footer>
      )}
    </section>
  );
};
