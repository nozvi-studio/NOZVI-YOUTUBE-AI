import React from "react";
import type { VideoItem, VideoSortMode } from "../../../types/api.ts";

interface VideoVelocityCardProps {
  video: VideoItem;
  rank: number;
  isSelected: boolean;
  sortMode: VideoSortMode;
  relativeScorePercent?: number;
  onSelect: (video: VideoItem) => void;
  onRemove?: (videoId: string) => void;
}

function formatNumber(num: number): string {
  return Number(num || 0).toLocaleString("en-US");
}

export const VideoVelocityCard: React.FC<VideoVelocityCardProps> = ({
  video,
  rank,
  isSelected,
  sortMode,
  relativeScorePercent = 0,
  onSelect,
  onRemove,
}) => {
  const likeCount = video.likeCount ?? 0;
  const commentCount = video.commentCount ?? 0;
  const engagementCount = video.engagementCount ?? likeCount + commentCount;
  const engagementRate =
    video.engagementRate ??
    (video.viewCount > 0
      ? Math.round((engagementCount / video.viewCount) * 10000) / 100
      : 0);

  const safePercent = Math.min(100, Math.max(4, Math.round(relativeScorePercent || 0)));

  const barColorClass =
    sortMode === "velocity"
      ? "bg-emerald-600"
      : sortMode === "engagement"
      ? "bg-amber-600"
      : "bg-accent";

  return (
    <article
      onClick={() => onSelect(video)}
      className={`group relative p-3.5 rounded-xl border transition cursor-pointer flex flex-col sm:flex-row gap-3.5 items-start text-left ${
        isSelected
          ? "bg-selected border-focus ring-1 ring-indigo-500/30 shadow-sm"
          : "bg-surface border-subtle hover:border-strong hover:bg-elevated/55"
      }`}
    >
      {/* 16:9 Thumbnail with Rank & Duration Badges */}
      <div className="relative shrink-0 w-full sm:w-40 aspect-video bg-elevated rounded-lg overflow-hidden border border-subtle">
        {video.thumbnailUrl ? (
          <img
            src={video.thumbnailUrl}
            alt={video.title}
            width={320}
            height={180}
            className="w-full h-full object-cover group-hover:scale-[1.02] transition-transform duration-200"
            loading="lazy"
          />
        ) : null}
        <span
          className={`absolute top-1.5 left-1.5 text-[11px] font-mono font-bold tabular-nums px-2 py-0.5 rounded-md shadow-sm ${
            rank <= 3
              ? "bg-accent text-white"
              : "bg-gray-900/55 backdrop-blur-md text-white/95 border border-white/20"
          }`}
        >
          #{rank}
        </span>
        <span className="absolute bottom-1.5 right-1.5 bg-gray-900/85 text-white text-[11px] font-mono tabular-nums px-1.5 py-0.5 rounded">
          {video.durationLabel}
        </span>
      </div>

      {/* Video Metadata, Velocity & Engagement Metrics */}
      <div className="flex-1 min-w-0 flex flex-col justify-between gap-2 w-full">
        <div className="flex items-start justify-between gap-2">
          <h3 className="font-display text-[15px] font-semibold text-primary line-clamp-2 leading-snug group-hover:text-accent transition-colors">
            <button
              type="button"
              aria-pressed={isSelected}
              onClick={(e) => {
                e.stopPropagation();
                onSelect(video);
              }}
              className="text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 rounded-sm"
            >
              {video.title}
            </button>
          </h3>
          {onRemove && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onRemove(video.videoId);
              }}
              title="Loại bỏ video này khỏi danh sách Top"
              aria-label={`Loại bỏ video ${video.title}`}
              className="shrink-0 p-1 rounded-md text-muted hover:text-red-700 hover:bg-red-50 border border-transparent hover:border-red-200 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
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
                <path d="M18 6 6 18" />
                <path d="m6 6 12 12" />
              </svg>
            </button>
          )}
        </div>

        {/* Row 1: Velocity, Views & Elapsed Time */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span
            title={`Tốc độ: ${formatNumber(video.viewVelocity)} views/giờ`}
            className={`inline-flex items-center gap-1 font-mono font-semibold tabular-nums px-2 py-0.5 rounded-full border ${
              sortMode === "velocity"
                ? "bg-velocity-subtle text-velocity border-velocity-border ring-1 ring-emerald-500/20"
                : "bg-velocity-subtle/80 text-velocity border-velocity-border"
            }`}
          >
            <svg
              className="w-3 h-3 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
            </svg>
            {formatNumber(video.viewVelocity)}/h
          </span>

          <span
            className={`inline-flex items-center gap-1 font-mono tabular-nums px-2 py-0.5 rounded-md border ${
              sortMode === "views"
                ? "bg-selected text-accent border-indigo-200 font-semibold"
                : "bg-surface text-secondary border-subtle"
            }`}
          >
            <svg
              className="w-3 h-3 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
              <circle cx="12" cy="12" r="3" />
            </svg>
            {formatNumber(video.viewCount)}
          </span>

          <span
            title={`Đăng cách đây ${video.elapsedHours} giờ`}
            className={`inline-flex items-center gap-1 font-mono tabular-nums text-[11px] px-1.5 py-0.5 rounded ${
              sortMode === "newest"
                ? "bg-selected text-accent font-semibold border border-indigo-200"
                : "text-muted"
            }`}
          >
            <svg
              className="w-3 h-3 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="10" />
              <polyline points="12 6 12 12 16 14" />
            </svg>
            {video.elapsedHours}h
          </span>
        </div>

        {/* Row 2: Likes, Comments, Engagement & YouTube Link */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono tabular-nums text-secondary">
            <span
              title={`${formatNumber(likeCount)} lượt thích`}
              className="inline-flex items-center gap-1 bg-elevated/80 px-2 py-0.5 rounded-md border border-subtle"
            >
              <svg
                className="w-3 h-3 text-secondary shrink-0"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M7 10v12" />
                <path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" />
              </svg>
              {formatNumber(likeCount)}
            </span>

            <span
              title={`${formatNumber(commentCount)} bình luận`}
              className="inline-flex items-center gap-1 bg-elevated/80 px-2 py-0.5 rounded-md border border-subtle"
            >
              <svg
                className="w-3 h-3 text-secondary shrink-0"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
              {formatNumber(commentCount)}
            </span>

            <span
              title={`Tổng tương tác: ${formatNumber(engagementCount)} (${engagementRate}%)`}
              className={`inline-flex items-center gap-1 bg-engagement-subtle text-engagement border border-engagement-border px-2 py-0.5 rounded-md ${
                sortMode === "engagement"
                  ? "font-semibold ring-1 ring-amber-500/25"
                  : "font-medium"
              }`}
            >
              <svg
                className="w-3 h-3 shrink-0"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z" />
              </svg>
              {engagementRate}%
            </span>
          </div>

          <a
            href={video.videoUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            aria-label={`Mở video ${video.title} trên YouTube`}
            className="inline-flex items-center gap-0.5 text-[11px] font-medium text-secondary hover:text-accent transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 rounded"
          >
            <span>YouTube</span>
            <svg
              className="w-3 h-3 shrink-0"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M7 7h10v10" />
              <path d="M7 17 17 7" />
            </svg>
          </a>
        </div>

        {/* Proportional Relative Score Micro-Bar */}
        {relativeScorePercent > 0 && (
          <div
            className="w-full h-1 bg-elevated rounded-full overflow-hidden"
            aria-hidden="true"
            title={`Đạt ${safePercent}% so với video dẫn đầu`}
          >
            <div
              className={`h-full rounded-full transition-all duration-300 ${barColorClass}`}
              style={{ width: `${safePercent}%` }}
            />
          </div>
        )}
      </div>
    </article>
  );
};
