import React from "react";
import {
  ApiHttpError,
  requestAuthorizedJson,
} from "../../../../services/httpClient.ts";
import type { Market } from "../../../../types/market.ts";
import type { DubTask } from "../../../../types/transvoice.ts";
import { MARKET_NOT_GRANTED, selectableMarkets } from "../../../../utils/marketAccess.ts";
import { getTaskMarketIds } from "../../../../utils/transvoiceLabels.ts";
import {
  getReviewStateBadge,
  pending,
  type CueFilterId,
  type Line,
  type Review,
} from "./narrationModel.ts";

interface NarrationHeaderProps {
  task: DubTask;
  marketId: string;
  activeMarkets: Market[];
  activeTtsProvider?: string;
  onChangeMarket: (marketId: string) => void;
  onStateChange?: () => void;
  path: string;
  review: Review | undefined;
  setReview: React.Dispatch<React.SetStateAction<Review | undefined>>;
  busy: boolean;
  /** The market was not granted: everything can be read and heard, nothing changed. */
  locked: boolean;
  setBusy: React.Dispatch<React.SetStateAction<boolean>>;
  setError: React.Dispatch<React.SetStateAction<string>>;
  dirty: boolean;
  setDirty: React.Dispatch<React.SetStateAction<boolean>>;
  setCueFilter: React.Dispatch<React.SetStateAction<CueFilterId>>;
  setSearchQuery: React.Dispatch<React.SetStateAction<string>>;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  loadingAudioKey: string | null;
  token: () => Promise<string>;
  write: (action: "prepare" | "save" | "generate") => Promise<void>;
  listen: (
    line?: { start: number; end: number },
    audioKey?: string
  ) => Promise<void>;
  handleCloseClick: () => void;
  handleAutoAssignUnknown: () => void;
  stateBadge: ReturnType<typeof getReviewStateBadge> | null;
  selectedMarket: Market | null;
  lines: Line[];
  counts: { unknownCount: number };
  blocked: boolean;
}

export function NarrationHeader({
  task,
  marketId,
  activeMarkets,
  activeTtsProvider,
  onChangeMarket,
  onStateChange,
  path,
  review,
  setReview,
  busy,
  locked,
  setBusy,
  setError,
  dirty,
  setDirty,
  setCueFilter,
  setSearchQuery,
  setPage,
  loadingAudioKey,
  token,
  write,
  listen,
  handleCloseClick,
  handleAutoAssignUnknown,
  stateBadge,
  selectedMarket,
  lines,
  counts,
  blocked,
}: NarrationHeaderProps) {
  const editDisabled = busy || locked;
  const editTitle = locked ? MARKET_NOT_GRANTED : undefined;

  return (
    <header className="px-5 py-4 border-b border-subtle bg-canvas/60 flex flex-wrap items-center justify-between gap-3 shrink-0">
      <div className="min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <h3
            id="tts-review-modal-title"
            className="text-sm sm:text-base font-bold text-primary truncate max-w-md"
          >
            Duyệt SRT &amp; Giọng đọc — {task.fileName}
          </h3>
          {stateBadge && (
            <span
              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold border ${stateBadge.cls}`}
            >
              {stateBadge.label}
            </span>
          )}
          {dirty && (
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
              Chưa lưu
            </span>
          )}
        </div>
        {selectedMarket && (
          <p className="text-[11px] text-secondary mt-0.5">
            Thị trường: [{selectedMarket.code}] {selectedMarket.name} ·{" "}
            {selectedMarket.targetLanguage} · Tốc độ{" "}
            {selectedMarket.ttsSpeakingRate.toFixed(2)}x
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 shrink-0">
        {activeMarkets.length > 0 && (
          <select
            aria-label="Chọn thị trường cho video đang xem"
            value={marketId}
            onChange={(e) => {
              if (
                dirty &&
                !window.confirm(
                  "Đổi thị trường sẽ bỏ thay đổi chưa lưu. Tiếp tục?"
                )
              ) {
                return;
              }
              setDirty(false);
              setCueFilter("all");
              setSearchQuery("");
              setPage(1);
              onChangeMarket(e.target.value);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-surface border border-subtle text-xs text-primary focus:border-accent focus:outline-none"
          >
            <option value="">Chọn thị trường...</option>
            {selectableMarkets(activeMarkets, [marketId, ...getTaskMarketIds(task)]).map((m) => (
              <option key={m.id} value={m.id}>
                [{m.code}] {m.name}
              </option>
            ))}
          </select>
        )}

        {review &&
          pending(review) &&
          review.state !== "preparing" && (() => {
            const isProviderMismatch = Boolean(
              review.draft.provider &&
                activeTtsProvider &&
                review.draft.provider !== activeTtsProvider
            );
            return (
              <button
                type="button"
                title={editTitle}
                disabled={editDisabled}
                onClick={() => {
                  void (async () => {
                    setBusy(true);
                    setError("");
                    try {
                      const next = await requestAuthorizedJson<Review>(
                        `${path}/generate?force=true`,
                        await token(),
                        { method: "POST" },
                        "Không thể tiếp tục tạo giọng đọc."
                      );
                      setReview(next);
                      onStateChange?.();
                    } catch (e) {
                      setError(
                        e instanceof ApiHttpError
                          ? e.detail
                          : e instanceof Error
                          ? e.message
                          : "Không thể tiếp tục tạo giọng đọc."
                      );
                    } finally {
                      setBusy(false);
                    }
                  })();
                }}
                className={
                  isProviderMismatch
                    ? "px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50"
                    : "px-3 py-1.5 rounded-lg bg-surface hover:bg-canvas border border-subtle text-xs font-semibold text-primary transition-colors disabled:opacity-50"
                }
              >
                {isProviderMismatch
                  ? "Tạo lại giọng đọc"
                  : "Tiếp tục giọng đọc"}
              </button>
            );
          })()}

        {review && !pending(review) && (
          <>
            <button
              type="button"
              title={editTitle}
              disabled={editDisabled}
              onClick={() => void write("prepare")}
              className="px-3 py-1.5 rounded-lg bg-surface hover:bg-canvas border border-subtle text-xs font-semibold text-primary transition-colors disabled:opacity-50"
            >
              {lines.length ? "Phân tích lại" : "Chuẩn bị lời thoại"}
            </button>
            {lines.length > 0 && (() => {
              const hasProviderMismatch = Boolean(
                review.draft.provider &&
                  activeTtsProvider &&
                  review.draft.provider !== activeTtsProvider
              );
              return (
              <>
                {counts.unknownCount > 0 && (
                  <button
                    type="button"
                    title={editTitle}
                    disabled={editDisabled}
                    onClick={handleAutoAssignUnknown}
                    className="px-3 py-1.5 rounded-lg bg-selected hover:bg-indigo-100 border border-indigo-200 text-xs font-semibold text-accent transition-colors disabled:opacity-50"
                  >
                    Tự động gán nam/nữ ({counts.unknownCount})
                  </button>
                )}
                <button
                  type="button"
                  title={editTitle}
                  disabled={editDisabled || !dirty}
                  onClick={() => void write("save")}
                  className="px-3 py-1.5 rounded-lg bg-surface hover:bg-canvas border border-subtle text-xs font-semibold text-primary transition-colors disabled:opacity-50"
                >
                  Lưu chỉnh sửa
                </button>
                <button
                  type="button"
                  title={editTitle}
                  disabled={editDisabled || (blocked && review.state !== "failed")}
                  onClick={() => {
                    if (
                      (review.state === "failed" ||
                        review.state === "ready" ||
                        hasProviderMismatch) &&
                      !dirty
                    ) {
                      const force =
                        hasProviderMismatch || review.state === "ready";
                      void (async () => {
                        setBusy(true);
                        setError("");
                        try {
                          const next = await requestAuthorizedJson<Review>(
                            `${path}/generate${force ? "?force=true" : ""}`,
                            await token(),
                            { method: "POST" },
                            "Không thể tạo lại giọng đọc."
                          );
                          setReview(next);
                          onStateChange?.();
                        } catch (e) {
                          setError(
                            e instanceof ApiHttpError
                              ? e.detail
                              : e instanceof Error
                              ? e.message
                              : "Không thể tạo lại giọng đọc."
                          );
                        } finally {
                          setBusy(false);
                        }
                      })();
                    } else {
                      void write("generate");
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  {hasProviderMismatch || review.state === "ready"
                    ? "Tạo lại giọng đọc"
                    : review.state === "failed" &&
                      review.draft.progress &&
                      review.draft.progress.completed > 0
                    ? `Tiếp tục giọng đọc (${review.draft.progress.completed}/${review.draft.progress.total})`
                    : review.state === "failed"
                    ? "Thử lại giọng đọc"
                    : "Tạo giọng đọc"}
                </button>
                {review.state === "ready" && !dirty && (
                  <button
                    type="button"
                    disabled={loadingAudioKey === "final"}
                    onClick={() => void listen(undefined, "final")}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors disabled:opacity-50"
                  >
                    {loadingAudioKey === "final"
                      ? "Đang tải MP3..."
                      : "Nghe & tải MP3"}
                  </button>
                )}
              </>
              );
            })()}
          </>
        )}

        <button
          type="button"
          onClick={handleCloseClick}
          className="px-3 py-1.5 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-secondary hover:text-primary transition-colors"
        >
          Đóng
        </button>
      </div>
    </header>
  );
}
