import React from "react";
import type { VideoSortMode } from "../../../types/api.ts";
import { appendChannelPreset } from "../utils/scriptUtils.ts";

const QUICK_PRESETS = ["@Fireship", "@veritasium", "@teded", "@3blue1brown"];
const SCAN_LIMIT_PRESETS = [20, 50, 100, 200];
const TOP_LIMIT_PRESETS = [5, 10, 20, 50];

const FILTER_CRITERIA_OPTIONS: Array<{
  value: VideoSortMode;
  label: string;
}> = [
  { value: "velocity", label: "View/giờ" },
  { value: "views", label: "Tổng view" },
  { value: "engagement", label: "Tương tác" },
  { value: "newest", label: "Mới nhất" },
];

function SortOptionIcon({ mode }: { mode: VideoSortMode }) {
  switch (mode) {
    case "velocity":
      return (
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
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
        </svg>
      );
    case "views":
      return (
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
          <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      );
    case "engagement":
      return (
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
          <path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z" />
        </svg>
      );
    case "newest":
      return (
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
          <circle cx="12" cy="12" r="10" />
          <polyline points="12 6 12 12 16 14" />
        </svg>
      );
  }
}

interface HeaderCommandBarProps {
  channelsInput: string;
  onChangeChannelsInput: (val: string) => void;
  scanLimit: number;
  onChangeScanLimit: (val: number) => void;
  topLimit: number;
  onChangeTopLimit: (val: number) => void;
  sortMode: VideoSortMode;
  onChangeSortMode: (mode: VideoSortMode) => void;
  onScan: () => void;
  isScanning: boolean;
  alertMessage: string;
}

export const HeaderCommandBar: React.FC<HeaderCommandBarProps> = ({
  channelsInput,
  onChangeChannelsInput,
  scanLimit,
  onChangeScanLimit,
  topLimit,
  onChangeTopLimit,
  sortMode,
  onChangeSortMode,
  onScan,
  isScanning,
  alertMessage,
}) => {
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (!isScanning) {
        onScan();
      }
    }
  };

  const handlePresetClick = (preset: string) => {
    onChangeChannelsInput(appendChannelPreset(channelsInput, preset));
  };

  const handleScanLimitInput = (raw: string) => {
    const num = Math.floor(Number(raw));
    if (!Number.isFinite(num)) return;
    onChangeScanLimit(Math.min(200, Math.max(1, num)));
  };

  const handleTopLimitInput = (raw: string) => {
    const num = Math.floor(Number(raw));
    if (!Number.isFinite(num)) return;
    onChangeTopLimit(Math.min(200, Math.max(1, num)));
  };

  return (
    <header className="sticky top-0 z-20 border-b border-subtle bg-surface/95 backdrop-blur-md shadow-[0_1px_2px_rgba(17,24,39,0.04)]">
      <div className="w-[96%] lg:w-[80%] max-w-[1440px] mx-auto px-2 sm:px-4 py-2.5 flex flex-col gap-2">
        {/* Top Row: Brand Identity & .env Status Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div
              className="w-8 h-8 rounded-lg bg-selected border border-indigo-200/80 flex items-center justify-center text-accent shadow-sm"
              aria-hidden="true"
            >
              <svg
                className="w-4 h-4"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
              </svg>
            </div>
            <h1 className="font-display text-base font-bold text-primary tracking-tight leading-tight">
              YouTube Velocity &amp; Script Studio
            </h1>
          </div>


        </div>

        {/* Row 2: Channel Input Deck + Primary Scan CTA */}
        <div className="flex flex-col md:flex-row gap-2.5 items-stretch">
          <div className="flex-1 flex flex-col gap-1">
            <label htmlFor="channelsInput" className="sr-only">
              Danh sách kênh YouTube cần quét
            </label>
            <textarea
              id="channelsInput"
              rows={2}
              value={channelsInput}
              onChange={(e) => onChangeChannelsInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Nhập link kênh hoặc @handle YouTube (mỗi dòng 1 kênh)..."
              className="w-full bg-elevated/60 hover:bg-elevated focus:bg-surface border border-subtle focus:border-focus focus:ring-2 focus:ring-indigo-500/20 rounded-xl px-3 py-1.5 text-sm text-primary placeholder-muted outline-none transition resize-y"
            />

            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted px-0.5">
              {QUICK_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => handlePresetClick(preset)}
                  className="px-2 py-0.5 rounded-full bg-elevated hover:bg-selected hover:text-accent border border-subtle hover:border-indigo-200 text-secondary font-mono transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
                >
                  + {preset}
                </button>
              ))}
              {channelsInput.trim() && (
                <button
                  type="button"
                  onClick={() => onChangeChannelsInput("")}
                  className="px-2 py-0.5 rounded-full text-muted hover:text-red-700 hover:bg-red-50 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
                >
                  Xóa
                </button>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onScan}
            disabled={isScanning}
            title="Phím tắt: Ctrl + Enter"
            className="bg-accent hover:bg-accent-hover active:scale-[0.99] disabled:opacity-60 disabled:pointer-events-none text-white font-display font-semibold px-5 py-2.5 rounded-xl text-sm transition flex items-center justify-center gap-2 whitespace-nowrap shadow-sm shadow-indigo-600/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-indigo-600 md:self-start md:h-[52px]"
          >
            {isScanning ? (
              <>
                <span
                  className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"
                  aria-hidden="true"
                />
                <span>Đang quét...</span>
              </>
            ) : (
              <>
                <svg
                  className="w-4 h-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <circle cx="11" cy="11" r="8" />
                  <path d="m21 21-4.3-4.3" />
                </svg>
                <span>Quét kênh</span>
              </>
            )}
          </button>
        </div>

        {/* Row 3: Bento Filter Workbench (Scan Scope, Top Limit & Ranking Criteria) */}
        <div className="flex flex-wrap items-center justify-between gap-2 bg-elevated/60 border border-subtle rounded-xl px-3 py-1.5 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            {/* Scan Limit Control */}
            <div className="flex items-center gap-1.5">
              <label htmlFor="scanLimitInput" className="font-medium text-secondary whitespace-nowrap">
                Quét:
              </label>
              <input
                id="scanLimitInput"
                type="number"
                min={1}
                max={200}
                value={scanLimit}
                onChange={(e) => handleScanLimitInput(e.target.value)}
                className="w-12 bg-surface border border-subtle focus:border-focus focus:ring-1 focus:ring-indigo-500/30 rounded-md px-1.5 py-0.5 font-mono text-xs font-semibold text-primary text-center tabular-nums outline-none"
              />
              <div
                role="group"
                aria-label="Mức chọn nhanh số video quét"
                className="hidden sm:inline-flex items-center rounded-md bg-surface border border-subtle p-0.5"
              >
                {SCAN_LIMIT_PRESETS.map((n) => {
                  const active = scanLimit === n;
                  return (
                    <button
                      key={n}
                      type="button"
                      aria-pressed={active}
                      onClick={() => onChangeScanLimit(n)}
                      className={`px-1.5 py-0.5 rounded text-[11px] font-mono tabular-nums transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                        active
                          ? "bg-accent text-white font-semibold"
                          : "text-secondary hover:text-primary"
                      }`}
                    >
                      {n}
                    </button>
                  );
                })}
              </div>
            </div>

            <span className="hidden sm:inline text-subtle select-none" aria-hidden="true">|</span>

            {/* Top Limit Control */}
            <div className="flex items-center gap-1.5">
              <label htmlFor="topLimitInput" className="font-medium text-secondary whitespace-nowrap">
                Top:
              </label>
              <input
                id="topLimitInput"
                type="number"
                min={1}
                max={200}
                value={topLimit}
                onChange={(e) => handleTopLimitInput(e.target.value)}
                className="w-12 bg-surface border border-subtle focus:border-focus focus:ring-1 focus:ring-indigo-500/30 rounded-md px-1.5 py-0.5 font-mono text-xs font-semibold text-primary text-center tabular-nums outline-none"
              />
              <div
                role="group"
                aria-label="Mức chọn nhanh số video lọc ra"
                className="hidden sm:inline-flex items-center rounded-md bg-surface border border-subtle p-0.5"
              >
                {TOP_LIMIT_PRESETS.map((n) => {
                  const active = topLimit === n;
                  return (
                    <button
                      key={n}
                      type="button"
                      aria-pressed={active}
                      onClick={() => onChangeTopLimit(n)}
                      className={`px-1.5 py-0.5 rounded text-[11px] font-mono tabular-nums transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                        active
                          ? "bg-accent text-white font-semibold"
                          : "text-secondary hover:text-primary"
                      }`}
                    >
                      {n}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Segmented Filter Criteria Selector */}
          <div
            role="group"
            aria-label="Tiêu chí lọc và xếp hạng video"
            className="inline-flex flex-wrap rounded-lg bg-surface p-0.5 border border-subtle shadow-[0_1px_2px_rgba(17,24,39,0.03)]"
          >
            {FILTER_CRITERIA_OPTIONS.map((opt) => {
              const active = sortMode === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onChangeSortMode(opt.value)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 text-[11px] rounded-md font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                    active
                      ? "bg-selected text-accent border border-indigo-200/80 font-semibold shadow-sm"
                      : "text-secondary hover:text-primary border border-transparent"
                  }`}
                >
                  <SortOptionIcon mode={opt.value} />
                  <span>{opt.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Global Error / Alert Banner (Vector SVG, zero emojis) */}
        {alertMessage && (
          <div
            role="alert"
            className="rounded-xl px-4 py-2.5 text-xs font-medium border bg-red-50 border-red-200 text-red-800 flex items-center gap-2.5"
          >
            <svg
              className="w-4 h-4 text-red-600 shrink-0"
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
            <span>{alertMessage}</span>
          </div>
        )}
      </div>
    </header>
  );
};
