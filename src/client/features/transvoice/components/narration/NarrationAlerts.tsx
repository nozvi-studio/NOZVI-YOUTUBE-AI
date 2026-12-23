import React from "react";
import type { DubTask } from "../../../../types/transvoice.ts";
import type { Market } from "../../../../types/market.ts";
import { pending, type Review } from "./narrationModel.ts";

export type NarrationSound = {
  url: string;
  final: boolean;
  label: string;
};

interface NarrationAlertsProps {
  task: DubTask;
  marketId: string;
  review: Review | undefined;
  error: string;
  dirty: boolean;
  setDirty: React.Dispatch<React.SetStateAction<boolean>>;
  setReload: React.Dispatch<React.SetStateAction<number>>;
  sound: NarrationSound | undefined;
  setSound: React.Dispatch<React.SetStateAction<NarrationSound | undefined>>;
  selectedMarket: Market | null;
}

export function NarrationAlerts({
  task,
  marketId,
  review,
  error,
  dirty,
  setDirty,
  setReload,
  sound,
  setSound,
  selectedMarket,
}: NarrationAlertsProps) {
  return (
    <div className="px-5 py-3 border-b border-subtle bg-surface space-y-2.5 shrink-0">
      {review && pending(review) && (
        <div className="p-3 rounded-xl bg-blue-50 border border-blue-200 space-y-1.5">
          <div className="flex items-center justify-between gap-2 text-xs font-semibold text-blue-900">
            <span>
              {review.draft.progress?.stage === "encoding"
                ? "Đang ghép file âm thanh MP3..."
                : review.state === "preparing"
                ? "Đang chuẩn bị danh sách câu thoại..."
                : review.state === "running"
                ? "Đang tổng hợp giọng đọc..."
                : "Đang chờ máy xử lý..."}
            </span>
            <span className="font-mono">
              {review.draft.progress && review.draft.progress.total > 0
                ? `${review.draft.progress.completed}/${review.draft.progress.total} câu (${review.draft.progress.percent}%)`
                : `${review.draft.progress?.percent ?? 0}%`}
            </span>
          </div>
          <div className="w-full h-2 rounded-full bg-blue-100 overflow-hidden">
            <div
              className="h-full rounded-full bg-accent transition-all duration-300"
              style={{
                width: `${Math.max(
                  review.state === "running" ? 3 : 2,
                  Math.min(100, review.draft.progress?.percent ?? 0)
                )}%`,
              }}
            />
          </div>
        </div>
      )}

      {!marketId && (
        <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900">
          Hãy chọn thị trường lồng tiếng ở góc trên để tải lời thoại và cấu hình giọng đọc.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex flex-wrap items-center justify-between gap-2"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => {
              if (
                !dirty ||
                window.confirm("Bỏ các thay đổi chưa lưu để tải lại?")
              ) {
                setDirty(false);
                setReload((n) => n + 1);
              }
            }}
            className="px-2.5 py-1 rounded-lg bg-surface border border-rose-200 text-rose-700 font-semibold hover:bg-rose-100/50"
          >
            Tải lại
          </button>
        </div>
      )}

      {review?.message && (
        <div
          role="alert"
          className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700"
        >
          {review.message}
        </div>
      )}

      {review?.draft.notice && (
        <div
          role="status"
          className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900"
        >
          {review.draft.notice}
        </div>
      )}

      {sound && (
        <div className="p-2.5 rounded-xl bg-canvas border border-subtle flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 flex-wrap flex-1 min-w-[240px]">
            <span className="text-xs font-semibold text-primary whitespace-nowrap">
              {sound.label}
            </span>
            <audio
              key={sound.url}
              src={sound.url}
              controls
              autoPlay
              className="h-9 max-w-md flex-1"
            />
          </div>
          <div className="flex items-center gap-2">
            {sound.final && (
              <a
                href={sound.url}
                download={`${task.fileName.replace(/\.[^/.]+$/, "")}-${selectedMarket?.code || "tts"}.mp3`}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors"
              >
                Tải bản đọc MP3
              </a>
            )}
            <button
              type="button"
              onClick={() => setSound(undefined)}
              className="px-2.5 py-1.5 rounded-lg border border-subtle bg-surface text-xs text-secondary hover:text-primary"
            >
              Đóng trình phát
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
