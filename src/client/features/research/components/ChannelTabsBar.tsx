import React from "react";
import type { ChannelScanResult } from "../../../types/api.ts";

interface ChannelTabsBarProps {
  channels: ChannelScanResult[];
  activeIndex: number;
  topLimit: number;
  excludedByChannel: Record<string, string[]>;
  onSelectChannel: (idx: number) => void;
}

export const ChannelTabsBar: React.FC<ChannelTabsBarProps> = ({
  channels,
  activeIndex,
  topLimit,
  excludedByChannel,
  onSelectChannel,
}) => {
  if (channels.length === 0) {
    return null;
  }

  return (
    <nav
      aria-label="Danh sách các kênh đã quét"
      className="border-b border-subtle bg-surface/70"
    >
      <div
        role="tablist"
        className="w-[96%] lg:w-[80%] max-w-[1440px] mx-auto px-2 sm:px-4 flex items-center gap-2 overflow-x-auto py-2"
      >
        {channels.map((channel, idx) => {
          const isActive = idx === activeIndex;
          const hasError = Boolean(channel.error);
          const channelKey = channel.channelId || channel.inputUrl;
          const excludedSet = new Set(excludedByChannel[channelKey] || []);
          const availableCount = (channel.videos || []).filter(
            (v) => !excludedSet.has(v.videoId)
          ).length;
          const shownCount = Math.min(topLimit, availableCount);

          return (
            <button
              key={`${channel.inputUrl}-${idx}`}
              role="tab"
              aria-selected={isActive}
              type="button"
              onClick={() => onSelectChannel(idx)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition flex items-center gap-2 whitespace-nowrap border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                isActive
                  ? "bg-accent text-white border-indigo-600 shadow-sm"
                  : hasError
                  ? "bg-red-50 text-red-800 border-red-200 hover:bg-red-100/70"
                  : "bg-surface text-secondary border-subtle hover:border-strong hover:bg-elevated"
              }`}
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
                {hasError ? (
                  <>
                    <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
                    <path d="M12 9v4" />
                    <path d="M12 17h.01" />
                  </>
                ) : (
                  <>
                    <rect width="20" height="15" x="2" y="7" rx="2" ry="2" />
                    <polyline points="17 2 12 7 7 2" />
                  </>
                )}
              </svg>
              <span className="font-display font-semibold">{channel.channelTitle}</span>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-mono tabular-nums ${
                  isActive
                    ? "bg-white/20 text-white"
                    : hasError
                    ? "bg-red-200/70 text-red-900"
                    : "bg-elevated text-secondary"
                }`}
              >
                {hasError ? "Lỗi" : `Top ${shownCount}/${channel.videos.length}`}
              </span>
            </button>
          );
        })}
      </div>
    </nav>
  );
};
