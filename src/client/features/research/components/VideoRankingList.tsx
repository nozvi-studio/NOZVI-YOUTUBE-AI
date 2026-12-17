import React from "react";
import type {
  ChannelScanResult,
  VideoItem,
  VideoSortMode,
} from "../../../types/api.ts";
import { VideoVelocityCard } from "./VideoVelocityCard.tsx";

interface VideoRankingListProps {
  activeChannel: ChannelScanResult | null;
  displayedVideos: VideoItem[];
  topLimit: number;
  excludedCount: number;
  onRemoveVideo: (videoId: string) => void;
  onRestoreExcluded: () => void;
  onDownloadFolderTxt: () => void;
  onCancelDownloadFolder?: () => void;
  isDownloadingFolder: boolean;
  downloadProgressText: string;
  downloadStatusMessage: string;
  isScanning: boolean;
  selectedVideoId: string | null;
  onSelectVideo: (video: VideoItem) => void;
  sortMode: VideoSortMode;
}

function formatCompactNumber(num: number): string {
  const n = Number(num || 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 10_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString("en-US");
}

function getMetricScore(video: VideoItem, sortMode: VideoSortMode): number {
  if (sortMode === "views") return Number(video.viewCount) || 0;
  if (sortMode === "engagement") {
    return (
      Number(video.engagementCount) ||
      (Number(video.likeCount) || 0) + (Number(video.commentCount) || 0)
    );
  }
  if (sortMode === "newest") {
    return 1 / Math.max(0.25, Number(video.elapsedHours) || 1);
  }
  return Number(video.viewVelocity) || 0;
}

export const VideoRankingList: React.FC<VideoRankingListProps> = ({
  activeChannel,
  displayedVideos,
  topLimit,
  excludedCount,
  onRemoveVideo,
  onRestoreExcluded,
  onDownloadFolderTxt,
  onCancelDownloadFolder,
  isDownloadingFolder,
  downloadProgressText,
  downloadStatusMessage,
  isScanning,
  selectedVideoId,
  onSelectVideo,
  sortMode,
}) => {
  const totalLongPool = activeChannel?.videos?.length || 0;
  const effectiveTopCount =
    displayedVideos.length > 0 && displayedVideos.length < topLimit
      ? displayedVideos.length
      : topLimit;

  const cohortStats = React.useMemo(() => {
    if (displayedVideos.length === 0) {
      return {
        avgVelocity: 0,
        totalViews: 0,
        totalEngagement: 0,
        avgEngagementRate: 0,
        maxScore: 0,
      };
    }

    let sumVelocity = 0;
    let totalViews = 0;
    let totalEngagement = 0;
    let maxScore = 0;

    for (const v of displayedVideos) {
      const vel = Number(v.viewVelocity) || 0;
      const views = Number(v.viewCount) || 0;
      const eng =
        Number(v.engagementCount) ||
        (Number(v.likeCount) || 0) + (Number(v.commentCount) || 0);
      sumVelocity += vel;
      totalViews += views;
      totalEngagement += eng;
      const score = getMetricScore(v, sortMode);
      if (score > maxScore) maxScore = score;
    }

    const avgVelocity = Math.round(sumVelocity / displayedVideos.length);
    const avgEngagementRate =
      totalViews > 0
        ? Math.round((totalEngagement / totalViews) * 10000) / 100
        : 0;

    return {
      avgVelocity,
      totalViews,
      totalEngagement,
      avgEngagementRate,
      maxScore,
    };
  }, [displayedVideos, sortMode]);

  return (
    <section
      aria-label="Bảng xếp hạng Top Video"
      className="lg:col-span-6 flex flex-col bg-surface border border-subtle rounded-2xl overflow-hidden shadow-[0_1px_3px_rgba(17,24,39,0.05)]"
    >
      {/* Column Header & Batch Download */}
      <div className="px-4 py-3 border-b border-subtle bg-elevated/40 flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-sm font-bold text-primary">
              {activeChannel
                ? `Top ${effectiveTopCount} — ${activeChannel.channelTitle}`
                : `Top ${topLimit} Video`}
            </h2>
            <span className="text-[11px] font-mono tabular-nums bg-surface text-secondary border border-subtle px-2 py-0.5 rounded-full font-medium">
              {activeChannel?.error
                ? "Lỗi"
                : `${displayedVideos.length} / ${totalLongPool}`}
            </span>
            {excludedCount > 0 && (
              <button
                type="button"
                onClick={onRestoreExcluded}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-accent hover:text-accent-hover bg-selected hover:bg-indigo-100 border border-indigo-200 px-2 py-0.5 rounded-full transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
              >
                <svg
                  className="w-3 h-3"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                  <path d="M3 3v5h5" />
                </svg>
                <span>Khôi phục ({excludedCount})</span>
              </button>
            )}
          </div>

          {/* Batch Download Folder TXT Button + Cancel */}
          {displayedVideos.length > 0 && (
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={onDownloadFolderTxt}
                disabled={isDownloadingFolder || isScanning}
                className="bg-accent hover:bg-accent-hover disabled:opacity-65 disabled:pointer-events-none text-white text-xs font-display font-semibold px-3 py-1.5 rounded-lg shadow-sm shadow-indigo-600/15 transition flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
              >
                {isDownloadingFolder ? (
                  <>
                    <span
                      className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin"
                      aria-hidden="true"
                    />
                    <span>{downloadProgressText || "Đang tải..."}</span>
                  </>
                ) : (
                  <>
                    <svg
                      className="w-3.5 h-3.5 shrink-0"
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
                    <span>Tải ZIP ({displayedVideos.length})</span>
                  </>
                )}
              </button>

              {isDownloadingFolder && onCancelDownloadFolder && (
                <button
                  type="button"
                  onClick={onCancelDownloadFolder}
                  className="bg-surface hover:bg-red-50 text-secondary hover:text-red-700 border border-subtle hover:border-red-200 text-xs font-medium px-2.5 py-1.5 rounded-lg transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
                >
                  Hủy
                </button>
              )}
            </div>
          )}
        </div>

        {/* Bento Cohort KPI Strip */}
        {displayedVideos.length > 0 && !isScanning && (
          <div
            aria-label="Thống kê nhanh nhóm Top Video đang hiển thị"
            className="grid grid-cols-3 gap-2"
          >
            <div className="bg-surface border border-subtle rounded-lg px-2.5 py-1 flex items-center justify-between gap-1">
              <span className="text-[10px] font-medium text-muted uppercase tracking-wider">
                TB View/h
              </span>
              <span className="font-mono text-xs font-bold tabular-nums text-velocity">
                {formatCompactNumber(cohortStats.avgVelocity)}
              </span>
            </div>
            <div className="bg-surface border border-subtle rounded-lg px-2.5 py-1 flex items-center justify-between gap-1">
              <span className="text-[10px] font-medium text-muted uppercase tracking-wider">
                Tổng View
              </span>
              <span className="font-mono text-xs font-bold tabular-nums text-primary">
                {formatCompactNumber(cohortStats.totalViews)}
              </span>
            </div>
            <div className="bg-surface border border-subtle rounded-lg px-2.5 py-1 flex items-center justify-between gap-1">
              <span className="text-[10px] font-medium text-muted uppercase tracking-wider">
                Tương tác
              </span>
              <span className="font-mono text-xs font-bold tabular-nums text-engagement">
                {formatCompactNumber(cohortStats.totalEngagement)} ({cohortStats.avgEngagementRate}%)
              </span>
            </div>
          </div>
        )}

        {downloadStatusMessage && (
          <div
            role="status"
            aria-live="polite"
            className="text-xs font-medium px-3 py-1.5 rounded-lg bg-velocity-subtle text-velocity border border-velocity flex items-center gap-2"
          >
            <svg
              className="w-3.5 h-3.5 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <polyline points="20 6 9 17 4 12" />
            </svg>
            <span>{downloadStatusMessage}</span>
          </div>
        )}
      </div>

      {/* Video List Body */}
      <div className="p-3 sm:p-3.5 max-h-[calc(100vh-235px)] overflow-y-auto flex flex-col gap-2.5">
        {isScanning ? (
          /* Skeleton Shimmer Cards */
          Array.from({ length: 5 }).map((_, idx) => (
            <div
              key={idx}
              className="p-3.5 rounded-xl border border-subtle bg-surface flex flex-col sm:flex-row gap-3.5 animate-pulse"
            >
              <div className="w-full sm:w-40 aspect-video bg-elevated rounded-lg shrink-0" />
              <div className="flex-1 flex flex-col justify-between gap-2.5 w-full py-0.5">
                <div className="h-4 bg-elevated rounded w-11/12" />
                <div className="h-4 bg-elevated rounded w-3/4" />
                <div className="flex gap-2 pt-1">
                  <div className="h-5 bg-velocity-subtle rounded-full w-32" />
                  <div className="h-5 bg-elevated rounded-full w-24" />
                </div>
              </div>
            </div>
          ))
        ) : !activeChannel ? (
          <div className="text-center py-16 px-4 flex flex-col items-center gap-2">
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
                <line x1="18" x2="18" y1="20" y2="10" />
                <line x1="12" x2="12" y1="20" y2="4" />
                <line x1="6" x2="6" y1="20" y2="14" />
              </svg>
            </div>
            <h3 className="font-display text-sm font-semibold text-primary">
              Chưa có dữ liệu
            </h3>
          </div>
        ) : activeChannel.error ? (
          <div
            role="alert"
            className="p-6 text-center bg-red-50 border border-red-200 rounded-xl text-red-900 text-sm flex flex-col items-center gap-1.5"
          >
            <svg
              className="w-5 h-5 text-red-600"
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
            <div className="font-display font-semibold">
              Không thể quét kênh: {activeChannel.inputUrl}
            </div>
            <div className="text-xs text-red-700">{activeChannel.error}</div>
          </div>
        ) : displayedVideos.length === 0 ? (
          <div className="text-center py-16 px-4 text-secondary text-sm flex flex-col items-center gap-2">
            <p>
              {excludedCount > 0
                ? "Bạn đã loại bỏ hết các video dài trong tập đã quét của kênh này."
                : "Không tìm thấy video dài (≥ 60 giây) nào trong tập video mới nhất của kênh này."}
            </p>
            {excludedCount > 0 && (
              <button
                type="button"
                onClick={onRestoreExcluded}
                className="text-xs font-semibold text-accent underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 rounded"
              >
                Khôi phục lại {excludedCount} video đã loại bỏ
              </button>
            )}
          </div>
        ) : (
          displayedVideos.map((video, idx) => {
            const score = getMetricScore(video, sortMode);
            const relativeScorePercent =
              cohortStats.maxScore > 0
                ? Math.round((score / cohortStats.maxScore) * 100)
                : 0;
            return (
              <VideoVelocityCard
                key={video.videoId}
                video={video}
                rank={idx + 1}
                isSelected={selectedVideoId === video.videoId}
                sortMode={sortMode}
                relativeScorePercent={relativeScorePercent}
                onSelect={onSelectVideo}
                onRemove={onRemoveVideo}
              />
            );
          })
        )}
      </div>
    </section>
  );
};
