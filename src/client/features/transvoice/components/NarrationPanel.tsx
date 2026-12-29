import type { Market } from "../../../types/market.ts";
import { MARKET_NOT_GRANTED } from "../../../utils/marketAccess.ts";
import type { DubTask } from "../../../types/transvoice.ts";
import { PaginationBar } from "../../../components/common/PaginationBar.tsx";
import { useNarrationReview } from "../hooks/useNarrationReview.ts";
import { useNarrationCues } from "../hooks/useNarrationCues.ts";
import { CUE_PAGE_SIZE, pending } from "./narration/narrationModel.ts";
import { NarrationHeader } from "./narration/NarrationHeader.tsx";
import { NarrationAlerts } from "./narration/NarrationAlerts.tsx";
import { NarrationSpeakersSummary } from "./narration/NarrationSpeakersSummary.tsx";
import { NarrationCueToolbar } from "./narration/NarrationCueToolbar.tsx";
import { NarrationCueRow } from "./narration/NarrationCueRow.tsx";

interface NarrationPanelProps {
  task: DubTask;
  marketId: string;
  activeMarkets: Market[];
  activeTtsProvider?: string;
  onChangeMarket: (marketId: string) => void;
  onClose: () => void;
  onStateChange?: () => void;
}

export function NarrationPanel({
  task,
  marketId,
  activeMarkets,
  activeTtsProvider,
  onChangeMarket,
  onClose,
  onStateChange,
}: NarrationPanelProps) {
  const {
    path,
    review,
    setReview,
    loadingReview,
    busy,
    setBusy,
    loadingAudioKey,
    error,
    setError,
    cueFilter,
    setCueFilter,
    searchQuery,
    setSearchQuery,
    page,
    setPage,
    dirty,
    setDirty,
    setReload,
    speakersInfo,
    showSpeakersTable,
    setShowSpeakersTable,
    confirmReanalyzeSpeakers,
    setConfirmReanalyzeSpeakers,
    isReanalyzingSpeakers,
    splitAt,
    setSplitAt,
    sound,
    setSound,
    handleCloseClick,
    token,
    handleReanalyzeSpeakers,
    write,
    listen,
  } = useNarrationReview(task, marketId, onClose, onStateChange);

  const {
    lines,
    update,
    updateLine,
    selectedMarket,
    isEffectiveClimax,
    counts,
    handleAutoAssignUnknown,
    filteredEntries,
    safePage,
    paginatedEntries,
    blocked,
    stateBadge,
    filterTabs,
  } = useNarrationCues({
    marketId,
    activeMarkets,
    review,
    setReview,
    setDirty,
    sound,
    setSound,
    cueFilter,
    setCueFilter,
    searchQuery,
    page,
    setPage,
  });

  const locked = selectedMarket !== null && !selectedMarket.canUse;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="tts-review-modal-title"
      className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-5"
      onClick={handleCloseClick}
    >
      <div
        className="w-full max-w-6xl max-h-[90vh] flex flex-col rounded-2xl bg-surface border border-subtle shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <NarrationHeader
          task={task}
          marketId={marketId}
          activeMarkets={activeMarkets}
          activeTtsProvider={activeTtsProvider}
          onChangeMarket={onChangeMarket}
          onStateChange={onStateChange}
          path={path}
          review={review}
          setReview={setReview}
          busy={busy}
          locked={locked}
          setBusy={setBusy}
          setError={setError}
          dirty={dirty}
          setDirty={setDirty}
          setCueFilter={setCueFilter}
          setSearchQuery={setSearchQuery}
          setPage={setPage}
          loadingAudioKey={loadingAudioKey}
          token={token}
          write={write}
          listen={listen}
          handleCloseClick={handleCloseClick}
          handleAutoAssignUnknown={handleAutoAssignUnknown}
          stateBadge={stateBadge}
          selectedMarket={selectedMarket}
          lines={lines}
          counts={counts}
          blocked={blocked}
        />

        {/* Alerts & Persistent Audio Player */}
        {(!marketId ||
          error ||
          review?.message ||
          review?.draft.notice ||
          (review && pending(review)) ||
          sound) && (
          <NarrationAlerts
            task={task}
            marketId={marketId}
            review={review}
            error={error}
            dirty={dirty}
            setDirty={setDirty}
            setReload={setReload}
            sound={sound}
            setSound={setSound}
            selectedMarket={selectedMarket}
          />
        )}

        {/* Speaker Identity & ECAPA Gender Summary Bar */}
        {speakersInfo && (speakersInfo.analyzed || speakersInfo.reanalysisPending) && (
          <NarrationSpeakersSummary
            speakersInfo={speakersInfo}
            busy={busy}
            showSpeakersTable={showSpeakersTable}
            setShowSpeakersTable={setShowSpeakersTable}
            confirmReanalyzeSpeakers={confirmReanalyzeSpeakers}
            setConfirmReanalyzeSpeakers={setConfirmReanalyzeSpeakers}
            isReanalyzingSpeakers={isReanalyzingSpeakers}
            handleReanalyzeSpeakers={handleReanalyzeSpeakers}
          />
        )}

        {/* Cue Filter & Search Toolbar (pinned above scrollable table) */}
        {review && !pending(review) && lines.length > 0 && (
          <NarrationCueToolbar
            filterTabs={filterTabs}
            cueFilter={cueFilter}
            setCueFilter={setCueFilter}
            searchQuery={searchQuery}
            setSearchQuery={setSearchQuery}
            setPage={setPage}
          />
        )}

        {/* Scrollable Modal Body */}
        <div className="flex-1 overflow-y-auto min-h-0">
          {marketId && loadingReview && !review ? (
            <div className="p-10 text-center text-xs text-secondary">
              Đang tải chi tiết SRT và danh sách giọng đọc...
            </div>
          ) : review && pending(review) ? (
            <div
              role="status"
              className="p-10 text-center space-y-2 text-xs text-secondary"
            >
              <p className="text-sm font-semibold text-primary">
                {review.state === "queued"
                  ? "Đang tạo bản đọc TTS…"
                  : "Đang chuẩn bị các đoạn thoại và nhận diện giọng…"}
              </p>
            </div>
          ) : review && lines.length === 0 ? (
            <div className="p-10 text-center space-y-3">
              <p className="text-sm font-semibold text-primary">
                Chưa có bản rà soát lời thoại cho thị trường này
              </p>
              <div>
                <button
                  type="button"
                  disabled={busy || locked}
                  title={locked ? MARKET_NOT_GRANTED : undefined}
                  onClick={() => void write("prepare")}
                  className="px-4 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  Chuẩn bị lời thoại
                </button>
              </div>
            </div>
          ) : review && lines.length > 0 ? (
            <fieldset disabled={busy} className="w-full">
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="sticky top-0 z-10 bg-canvas border-b border-subtle">
                    <tr className="text-[11px] uppercase tracking-wider text-muted">
                      <th className="py-2.5 px-4 font-semibold w-12 text-center">
                        #
                      </th>
                      <th className="py-2.5 px-3 font-semibold w-32">
                        Thời gian
                      </th>
                      <th className="py-2.5 px-3 font-semibold w-1/3">
                        SRT gốc
                      </th>
                      <th className="py-2.5 px-3 font-semibold">
                        Lời đọc &amp; Giọng đọc
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle text-xs">
                    {paginatedEntries.length === 0 ? (
                      <tr>
                        <td
                          colSpan={4}
                          className="py-8 text-center text-secondary"
                        >
                          Không tìm thấy câu thoại phù hợp với bộ lọc hiện tại.
                        </td>
                      </tr>
                    ) : (
                      paginatedEntries.map(({ line: l, index: i }) => (
                        <NarrationCueRow
                          key={`${l.group}-${l.start}-${i}`}
                          l={l}
                          i={i}
                          lines={lines}
                          locked={locked}
                          isEffectiveClimax={isEffectiveClimax}
                          updateLine={updateLine}
                          update={update}
                          loadingAudioKey={loadingAudioKey}
                          listen={listen}
                          splitAt={splitAt}
                          setSplitAt={setSplitAt}
                        />
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </fieldset>
          ) : null}
        </div>

        {/* Sticky Footer Pagination */}
        {review && !pending(review) && lines.length > 0 && (
          <div className="shrink-0 bg-surface">
            <PaginationBar
              page={safePage}
              pageSize={CUE_PAGE_SIZE}
              totalItems={filteredEntries.length}
              itemLabel="câu thoại"
              onPageChange={setPage}
            />
          </div>
        )}
      </div>
    </div>
  );
}
