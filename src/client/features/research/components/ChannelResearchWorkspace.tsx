import React from "react";
import type {
  ChannelScanResult,
  ScriptDisplayMode,
  ScriptFontSize,
  ScriptSearchMode,
  TranscriptResponse,
  VideoItem,
  VideoSortMode,
} from "../../../types/api.ts";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  buildAuthorizedHeaders,
  SESSION_EXPIRED_MESSAGE,
} from "../../../services/authLifecycle.ts";
import { parseChannelsInput, selectTopVideos } from "../utils/scriptUtils.ts";
import {
  buildChannelExportArchive,
  formatDateYYYYMMDD,
} from "../utils/zipUtils.ts";
import { HeaderCommandBar } from "./HeaderCommandBar.tsx";
import { ChannelTabsBar } from "./ChannelTabsBar.tsx";
import { VideoRankingList } from "./VideoRankingList.tsx";
import { ScriptReaderPanel } from "./ScriptReaderPanel.tsx";

const STORAGE_KEYS = {
  CHANNELS: "yt_velocity_channels",
  FONT_SIZE: "yt_velocity_font_size",
  SCAN_LIMIT: "yt_velocity_scan_limit",
  TOP_LIMIT: "yt_velocity_top_limit",
};

export function ChannelResearchWorkspace() {
  const { getAccessToken, handleAuthError } = useAuth();

  const [channelsInput, setChannelsInput] = React.useState<string>(() => {
    try {
      return localStorage.getItem(STORAGE_KEYS.CHANNELS) || "";
    } catch {
      return "";
    }
  });
  const [scanLimit, setScanLimit] = React.useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem(STORAGE_KEYS.SCAN_LIMIT));
      if (Number.isFinite(saved) && saved >= 1 && saved <= 200) return saved;
    } catch {
      // ignore
    }
    return 50;
  });
  const [topLimit, setTopLimit] = React.useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem(STORAGE_KEYS.TOP_LIMIT));
      if (Number.isFinite(saved) && saved >= 1 && saved <= 200) return saved;
    } catch {
      // ignore
    }
    return 10;
  });

  const [isScanning, setIsScanning] = React.useState(false);
  const [alertMessage, setAlertMessage] = React.useState("");

  const [results, setResults] = React.useState<ChannelScanResult[]>([]);
  const [activeChannelIndex, setActiveChannelIndex] = React.useState(0);
  const [sortMode, setSortMode] = React.useState<VideoSortMode>("velocity");
  const [excludedByChannel, setExcludedByChannel] = React.useState<
    Record<string, string[]>
  >({});

  const [isDownloadingFolder, setIsDownloadingFolder] = React.useState(false);
  const [downloadProgressText, setDownloadProgressText] = React.useState("");
  const [downloadStatusMessage, setDownloadStatusMessage] = React.useState("");

  const [selectedVideo, setSelectedVideo] = React.useState<VideoItem | null>(null);
  const [currentTranscript, setCurrentTranscript] =
    React.useState<TranscriptResponse | null>(null);
  const [isLoadingTranscript, setIsLoadingTranscript] = React.useState(false);
  const [transcriptError, setTranscriptError] = React.useState<string | null>(null);

  const [displayMode, setDisplayMode] = React.useState<ScriptDisplayMode>("plain");
  const [searchQuery, setSearchQuery] = React.useState("");
  const [searchMode, setSearchMode] = React.useState<ScriptSearchMode>("highlight");
  const [fontSize, setFontSize] = React.useState<ScriptFontSize>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEYS.FONT_SIZE);
      if (saved === "sm" || saved === "base" || saved === "lg") return saved;
    } catch {
      // ignore storage errors
    }
    return "base";
  });

  const transcriptCacheRef = React.useRef<Map<string, TranscriptResponse>>(
    new Map()
  );
  const downloadAbortRef = React.useRef<AbortController | null>(null);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);
  const scriptSectionRef = React.useRef<HTMLDivElement | null>(null);

  // Global keyboard shortcut: "/" focuses the Script Search input
  React.useEffect(() => {
    const handleGlobalKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
      const activeTag = document.activeElement?.tagName.toLowerCase();
      if (activeTag === "input" || activeTag === "textarea" || activeTag === "select") return;
      e.preventDefault();
      searchInputRef.current?.focus();
    };
    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => window.removeEventListener("keydown", handleGlobalKeyDown);
  }, []);

  const handleChangeFontSize = (nextSize: ScriptFontSize) => {
    setFontSize(nextSize);
    try {
      localStorage.setItem(STORAGE_KEYS.FONT_SIZE, nextSize);
    } catch {
      // ignore
    }
  };

  const handleChangeScanLimit = (val: number) => {
    const clamped = Math.min(200, Math.max(1, Math.floor(val || 50)));
    setScanLimit(clamped);
    try {
      localStorage.setItem(STORAGE_KEYS.SCAN_LIMIT, String(clamped));
    } catch {
      // ignore
    }
  };

  const handleChangeTopLimit = (val: number) => {
    const clamped = Math.min(200, Math.max(1, Math.floor(val || 10)));
    setTopLimit(clamped);
    try {
      localStorage.setItem(STORAGE_KEYS.TOP_LIMIT, String(clamped));
    } catch {
      // ignore
    }
  };

  const handleScanChannels = async () => {
    setAlertMessage("");
    setDownloadStatusMessage("");
    const parsedChannels = parseChannelsInput(channelsInput);

    try {
      localStorage.setItem(STORAGE_KEYS.CHANNELS, channelsInput);
    } catch {
      // ignore
    }

    if (parsedChannels.length === 0) {
      setAlertMessage("Vui lòng nhập ít nhất 1 đường link kênh hoặc @handle YouTube.");
      return;
    }

    setIsScanning(true);
    try {
      const token = await getAccessToken();
      if (!token) {
        await handleAuthError(401, SESSION_EXPIRED_MESSAGE);
        return;
      }

      const resp = await fetch("/api/v1/research/scan", {
        method: "POST",
        headers: buildAuthorizedHeaders(token, {
          "Content-Type": "application/json",
        }),
        body: JSON.stringify({ channels: parsedChannels, scanLimit }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        if (resp.status === 401 || resp.status === 403) {
          await handleAuthError(resp.status, data?.detail);
        }
        throw new Error(data.detail || `Lỗi HTTP ${resp.status}`);
      }
      setResults(Array.isArray(data.results) ? data.results : []);
      setExcludedByChannel({});
      setActiveChannelIndex(0);
    } catch (err) {
      setAlertMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setIsScanning(false);
    }
  };

  const handleSelectVideo = async (video: VideoItem) => {
    setSelectedVideo(video);
    setTranscriptError(null);

    if (window.innerWidth < 1024) {
      scriptSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    const cached = transcriptCacheRef.current.get(video.videoId);
    if (cached) {
      setCurrentTranscript(cached);
      setIsLoadingTranscript(false);
      return;
    }

    setCurrentTranscript(null);
    setIsLoadingTranscript(true);

    try {
      const token = await getAccessToken();
      if (!token) {
        await handleAuthError(401, SESSION_EXPIRED_MESSAGE);
        return;
      }

      const langParam = video.defaultLanguage
        ? `?lang=${encodeURIComponent(video.defaultLanguage)}`
        : "";
      const resp = await fetch(
        `/api/v1/research/transcript/${encodeURIComponent(video.videoId)}${langParam}`,
        {
          headers: buildAuthorizedHeaders(token),
        }
      );
      const data = await resp.json();
      if (!resp.ok) {
        if (resp.status === 401 || resp.status === 403) {
          await handleAuthError(resp.status, data?.detail);
        }
        throw new Error(data.detail || `Lỗi HTTP ${resp.status}`);
      }
      transcriptCacheRef.current.set(video.videoId, data);
      setSelectedVideo((latest) => {
        if (latest?.videoId === video.videoId) {
          setCurrentTranscript(data);
        }
        return latest;
      });
    } catch (err) {
      setSelectedVideo((latest) => {
        if (latest?.videoId === video.videoId) {
          setTranscriptError(err instanceof Error ? err.message : String(err));
        }
        return latest;
      });
    } finally {
      setIsLoadingTranscript(false);
    }
  };

  const activeChannel = results[activeChannelIndex] || null;
  const activeChannelKey = activeChannel
    ? activeChannel.channelId || activeChannel.inputUrl
    : "";
  const activeExcludedIds = React.useMemo(
    () => (activeChannelKey ? excludedByChannel[activeChannelKey] || [] : []),
    [activeChannelKey, excludedByChannel]
  );

  const displayedVideos = React.useMemo(() => {
    if (!activeChannel || !Array.isArray(activeChannel.videos)) return [];
    return selectTopVideos(activeChannel.videos, {
      sortMode,
      topLimit,
      excludedVideoIds: activeExcludedIds,
    });
  }, [activeChannel, sortMode, topLimit, activeExcludedIds]);

  const handleRemoveVideo = (videoId: string) => {
    if (!activeChannelKey) return;
    setDownloadStatusMessage("");
    setExcludedByChannel((prev) => {
      const current = prev[activeChannelKey] || [];
      if (current.includes(videoId)) return prev;
      return {
        ...prev,
        [activeChannelKey]: [...current, videoId],
      };
    });
  };

  const handleRestoreExcluded = () => {
    if (!activeChannelKey) return;
    setDownloadStatusMessage("");
    setExcludedByChannel((prev) => ({
      ...prev,
      [activeChannelKey]: [],
    }));
  };

  const handleCancelDownloadFolder = () => {
    downloadAbortRef.current?.abort();
  };

  const handleDownloadFolderTxt = async () => {
    if (!activeChannel || displayedVideos.length === 0 || isDownloadingFolder) {
      return;
    }

    const abortController = new AbortController();
    downloadAbortRef.current = abortController;

    setIsDownloadingFolder(true);
    setDownloadStatusMessage("");
    setAlertMessage("");

    const exportedItems: Array<{ title: string; plainText: string }> = [];
    let failedCount = 0;

    try {
      const token = await getAccessToken();
      if (!token) {
        await handleAuthError(401, SESSION_EXPIRED_MESSAGE);
        return;
      }

      for (let i = 0; i < displayedVideos.length; i++) {
        if (abortController.signal.aborted) {
          setDownloadStatusMessage("Đã hủy tiến trình tải Folder TXT.");
          return;
        }

        const video = displayedVideos[i];
        setDownloadProgressText(
          `Đang trích xuất (${i + 1}/${displayedVideos.length})...`
        );

        let transcript = transcriptCacheRef.current.get(video.videoId) || null;
        if (!transcript) {
          try {
            const langParam = video.defaultLanguage
              ? `?lang=${encodeURIComponent(video.defaultLanguage)}`
              : "";
            const resp = await fetch(
              `/api/v1/research/transcript/${encodeURIComponent(video.videoId)}${langParam}`,
              {
                signal: abortController.signal,
                headers: buildAuthorizedHeaders(token),
              }
            );
            const data = await resp.json();
            if (resp.status === 401 || resp.status === 403) {
              await handleAuthError(resp.status, data?.detail);
              return;
            }
            if (resp.ok && data) {
              transcript = data as TranscriptResponse;
              transcriptCacheRef.current.set(video.videoId, transcript);
            } else {
              failedCount++;
            }
          } catch (err) {
            if (abortController.signal.aborted || (err instanceof Error && err.name === "AbortError")) {
              setDownloadStatusMessage("Đã hủy tiến trình tải Folder TXT.");
              return;
            }
            failedCount++;
          }
        }

        if (transcript) {
          const rawPlain =
            transcript.plainText ||
            (transcript.segments || []).map((s) => s.text).join(" ");
          if (rawPlain.trim()) {
            exportedItems.push({
              title: video.title,
              plainText: rawPlain,
            });
          } else {
            failedCount++;
          }
        }
      }

      if (exportedItems.length === 0) {
        setAlertMessage(
          "Không trích xuất được kịch bản nào từ danh sách Top video hiện tại."
        );
        return;
      }

      const dateStr = formatDateYYYYMMDD(new Date());
      const archive = buildChannelExportArchive(
        activeChannel.channelTitle || "Channel",
        dateStr,
        exportedItems
      );

      const blob = new Blob([archive.zipBytes as unknown as BlobPart], {
        type: "application/zip",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = archive.zipFileName;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(url), 2000);

      setDownloadStatusMessage(
        failedCount > 0
          ? `Đã tải ${archive.zipFileName} (${exportedItems.length}/${displayedVideos.length} file TXT • ${failedCount} video không có phụ đề)`
          : `Đã tải xong ${archive.zipFileName} (${exportedItems.length} file TXT)`
      );
    } finally {
      downloadAbortRef.current = null;
      setIsDownloadingFolder(false);
      setDownloadProgressText("");
    }
  };

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary">
      <a
        href="#main-workspace"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-accent focus:text-white focus:px-4 focus:py-2 focus:rounded-lg focus:text-xs focus:font-semibold focus:shadow-md"
      >
        Chuyển tới vùng làm việc chính
      </a>
      <HeaderCommandBar
        channelsInput={channelsInput}
        onChangeChannelsInput={setChannelsInput}
        scanLimit={scanLimit}
        onChangeScanLimit={handleChangeScanLimit}
        topLimit={topLimit}
        onChangeTopLimit={handleChangeTopLimit}
        sortMode={sortMode}
        onChangeSortMode={setSortMode}
        onScan={handleScanChannels}
        isScanning={isScanning}
        alertMessage={alertMessage}
      />

      <ChannelTabsBar
        channels={results}
        activeIndex={activeChannelIndex}
        topLimit={topLimit}
        excludedByChannel={excludedByChannel}
        onSelectChannel={(idx) => {
          setActiveChannelIndex(idx);
          setDownloadStatusMessage("");
        }}
      />

      <main
        id="main-workspace"
        className="flex-1 w-[96%] lg:w-[80%] max-w-[1440px] mx-auto px-2 sm:px-4 py-4 grid grid-cols-1 lg:grid-cols-12 gap-5 items-start"
      >
        <VideoRankingList
          activeChannel={activeChannel}
          displayedVideos={displayedVideos}
          topLimit={topLimit}
          excludedCount={activeExcludedIds.length}
          onRemoveVideo={handleRemoveVideo}
          onRestoreExcluded={handleRestoreExcluded}
          onDownloadFolderTxt={handleDownloadFolderTxt}
          onCancelDownloadFolder={handleCancelDownloadFolder}
          isDownloadingFolder={isDownloadingFolder}
          downloadProgressText={downloadProgressText}
          downloadStatusMessage={downloadStatusMessage}
          isScanning={isScanning}
          selectedVideoId={selectedVideo?.videoId || null}
          onSelectVideo={handleSelectVideo}
          sortMode={sortMode}
        />

        <div ref={scriptSectionRef} className="lg:col-span-6 w-full">
          <ScriptReaderPanel
            activeChannelTitle={activeChannel?.channelTitle}
            selectedVideo={selectedVideo}
            transcript={currentTranscript}
            isLoadingTranscript={isLoadingTranscript}
            transcriptError={transcriptError}
            displayMode={displayMode}
            onChangeDisplayMode={setDisplayMode}
            searchQuery={searchQuery}
            onChangeSearchQuery={setSearchQuery}
            searchMode={searchMode}
            onChangeSearchMode={setSearchMode}
            fontSize={fontSize}
            onChangeFontSize={handleChangeFontSize}
            searchInputRef={searchInputRef}
          />
        </div>
      </main>
    </div>
  );
}
