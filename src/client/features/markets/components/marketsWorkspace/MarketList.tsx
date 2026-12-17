import { formatCharsPerSecond } from "../../../../utils/translationPrompt.ts";
import {
  DEFAULT_LIST_PAGE_SIZE,
  PaginationBar,
} from "../../../../components/common/PaginationBar.tsx";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketListProps = Pick<MarketsWorkspaceViewModel, "markets" | "isLoading" | "setCurrentPage" | "setPreviewMarket" | "setDeletingMarket" | "togglingId" | "filteredMarkets" | "safePage" | "paginatedMarkets" | "openCreateModal" | "openEditModal" | "handleToggleActive" | "handleUseInTransVoice" | "sharedProviderLabel">;

export function MarketList({
  markets,
  isLoading,
  setCurrentPage,
  setPreviewMarket,
  setDeletingMarket,
  togglingId,
  filteredMarkets,
  safePage,
  paginatedMarkets,
  openCreateModal,
  openEditModal,
  handleToggleActive,
  handleUseInTransVoice,
  sharedProviderLabel,
}: MarketListProps) {
  return isLoading ? (
    <div className="bg-surface border border-subtle rounded-2xl p-8 text-center text-xs sm:text-sm text-secondary shadow-card">
      Đang tải danh sách thị trường...
    </div>
  ) : filteredMarkets.length === 0 ? (
    <div className="bg-surface border border-subtle rounded-2xl p-10 text-center space-y-3 shadow-card">
      <h3 className="text-sm sm:text-base font-bold text-primary">
        {markets.length === 0
          ? "Chưa có thị trường nào"
          : "Không tìm thấy thị trường phù hợp"}
      </h3>
      {markets.length === 0 && (
        <button
          type="button"
          onClick={openCreateModal}
          className="px-4 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs sm:text-sm font-semibold transition-colors"
        >
          Tạo thị trường đầu tiên
        </button>
      )}
    </div>
  ) : (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {paginatedMarkets.map((market) => (
          <article
            key={market.id}
            className="bg-surface border border-subtle rounded-2xl p-5 shadow-card flex flex-col justify-between gap-4"
          >
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-accent/10 text-accent text-xs font-bold tracking-wide">
                      {market.code}
                    </span>
                    <h3 className="text-sm sm:text-base font-bold text-primary truncate">
                      {market.name}
                    </h3>
                  </div>
                  <p className="text-xs text-secondary mt-1">
                    Ngôn ngữ đích:{" "}
                    <span className="font-semibold text-primary">
                      {market.targetLanguage}
                    </span>
                  </p>
                </div>

                <span
                  className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold shrink-0 ${
                    market.isActive
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : "bg-slate-100 text-slate-600 border border-slate-200"
                  }`}
                >
                  {market.isActive ? "Đang dùng" : "Tạm tắt"}
                </span>
              </div>

              {/* Translation & Voices config */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                <div className="p-2.5 rounded-xl bg-canvas border border-subtle space-y-1">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                    Dịch lồng tiếng
                  </p>
                  <p className="font-semibold text-primary">
                    Ngân sách: {formatCharsPerSecond(market.charsPerSecond)}{" "}
                    ký tự/giây
                  </p>
                  <p className="text-secondary line-clamp-2">
                    {market.langNotes || "Chưa có ghi chú ngôn ngữ riêng."}
                  </p>
                </div>

                <div className="p-2.5 rounded-xl bg-canvas border border-subtle space-y-1">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                    Giọng đọc ({sharedProviderLabel})
                  </p>
                  <p className="text-secondary truncate">
                    Nam:{" "}
                    <span className="font-semibold text-primary">
                      {market.ttsVoiceMale || "Chưa cấu hình"}
                    </span>
                  </p>
                  <p className="text-secondary truncate">
                    Nữ:{" "}
                    <span className="font-semibold text-primary">
                      {market.ttsVoiceFemale || "Chưa cấu hình"}
                    </span>
                  </p>
                  <p className="text-[11px] text-muted">
                    Tốc độ: {market.ttsSpeakingRate.toFixed(2)}x
                  </p>
                </div>
              </div>
            </div>

            {/* Actions */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-subtle">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPreviewMarket(market)}
                  className="px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors"
                >
                  Xem prompt
                </button>
                <button
                  type="button"
                  onClick={() => handleUseInTransVoice(market, 2)}
                  className="px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors"
                >
                  Qua Dịch thuật
                </button>
                <button
                  type="button"
                  onClick={() => handleUseInTransVoice(market, 3)}
                  className="px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors"
                >
                  Qua TTS
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => openEditModal(market)}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-secondary hover:text-primary hover:bg-canvas transition-colors"
                >
                  Sửa
                </button>
                <button
                  type="button"
                  disabled={togglingId === market.id}
                  onClick={() => void handleToggleActive(market)}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-secondary hover:text-primary hover:bg-canvas transition-colors disabled:opacity-50"
                >
                  {market.isActive ? "Tạm tắt" : "Kích hoạt"}
                </button>
                <button
                  type="button"
                  onClick={() => setDeletingMarket(market)}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-red-600 hover:bg-red-50 transition-colors"
                >
                  Xóa
                </button>
              </div>
            </div>
          </article>
        ))}
      </div>

      <PaginationBar
        page={safePage}
        totalItems={filteredMarkets.length}
        pageSize={DEFAULT_LIST_PAGE_SIZE}
        itemLabel="thị trường"
        onPageChange={setCurrentPage}
      />
    </div>
  );
}
