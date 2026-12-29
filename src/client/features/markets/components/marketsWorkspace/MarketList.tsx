import { formatCharsPerSecond } from "../../../../utils/translationPrompt.ts";
import {
  DEFAULT_LIST_PAGE_SIZE,
  PaginationBar,
} from "../../../../components/common/PaginationBar.tsx";
import { useAuth } from "../../../../contexts/AuthContext.tsx";
import { MARKET_NOT_GRANTED } from "../../../../utils/marketAccess.ts";
import { MarketFormFields } from "./MarketFormModal.tsx";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketListProps = Pick<
  MarketsWorkspaceViewModel,
  | "markets"
  | "setMarkets"
  | "isLoading"
  | "setCurrentPage"
  | "setPreviewMarket"
  | "setDeletingMarket"
  | "togglingId"
  | "filteredMarkets"
  | "safePage"
  | "paginatedMarkets"
  | "openCreateModal"
  | "openEditModal"
  | "handleToggleActive"
  | "handleUseInTransVoice"
  | "globalConfig"
  | "draftTtsProvider"
  | "editingMarket"
  | "setEditingMarket"
  | "formState"
  | "setFormState"
  | "formError"
  | "isSubmitting"
  | "showFormPromptPreview"
  | "setShowFormPromptPreview"
  | "closeModal"
  | "formBudgetPreview"
  | "formPromptPreview"
  | "handleSubmitForm"
  | "activeModelName"
>;

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`w-4 h-4 text-muted shrink-0 transition-transform duration-150 ${
        open ? "rotate-180 text-primary" : ""
      }`}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M5 7.5L10 12.5L15 7.5"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function MarketList({
  markets,
  setMarkets,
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
  globalConfig,
  draftTtsProvider,
  editingMarket,
  setEditingMarket,
  formState,
  setFormState,
  formError,
  isSubmitting,
  showFormPromptPreview,
  setShowFormPromptPreview,
  closeModal,
  formBudgetPreview,
  formPromptPreview,
  handleSubmitForm,
  activeModelName,
}: MarketListProps) {
  const { profile } = useAuth();
  const isAdmin = profile?.role === "admin";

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
      {isAdmin && markets.length === 0 && (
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
      <div className="bg-surface border border-subtle rounded-2xl shadow-card divide-y divide-subtle overflow-hidden">
        {paginatedMarkets.map((market) => {
          const isOpen = editingMarket?.id === market.id;
          return (
            <div key={market.id}>
              <button
                type="button"
                onClick={() => openEditModal(market)}
                disabled={!market.canUse}
                title={market.canUse ? undefined : MARKET_NOT_GRANTED}
                aria-expanded={isOpen}
                className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left enabled:hover:bg-canvas/60 transition-colors enabled:cursor-pointer disabled:cursor-not-allowed"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-accent/10 text-accent text-xs font-bold tracking-wide">
                      {market.code}
                    </span>
                    <span className="text-sm font-bold text-primary truncate">
                      {market.name}
                    </span>
                    <span
                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold shrink-0 ${
                        market.isActive
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                          : "bg-elevated text-secondary border border-subtle"
                      }`}
                    >
                      {market.isActive ? "Đang dùng" : "Tạm tắt"}
                    </span>
                  </div>
                  <p className="text-xs text-secondary truncate">
                    {market.targetLanguage}
                    {" · "}
                    {formatCharsPerSecond(market.charsPerSecond)} ký tự/giây
                    {" · "}
                    {market.ttsSpeakingRate.toFixed(2)}x
                  </p>
                </div>

                {market.canUse && <ChevronIcon open={isOpen} />}
              </button>

              {isOpen && (
                <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
                  <MarketFormFields
                    idPrefix={`market-${market.id}`}
                    cancelLabel="Đóng"
                    setMarkets={setMarkets}
                    globalConfig={globalConfig}
                    draftTtsProvider={draftTtsProvider}
                    editingMarket={editingMarket}
                    setEditingMarket={setEditingMarket}
                    formState={formState}
                    setFormState={setFormState}
                    formError={formError}
                    isSubmitting={isSubmitting}
                    showFormPromptPreview={showFormPromptPreview}
                    setShowFormPromptPreview={setShowFormPromptPreview}
                    closeModal={closeModal}
                    formBudgetPreview={formBudgetPreview}
                    formPromptPreview={formPromptPreview}
                    handleSubmitForm={handleSubmitForm}
                    activeModelName={activeModelName}
                    extraActions={
                      <>
                        <button
                          type="button"
                          onClick={() => setPreviewMarket(market)}
                          className="px-2.5 py-1.5 rounded-lg bg-surface hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors cursor-pointer"
                        >
                          Xem prompt
                        </button>
                        <button
                          type="button"
                          onClick={() => handleUseInTransVoice(market, 2)}
                          className="px-2.5 py-1.5 rounded-lg bg-surface hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors cursor-pointer"
                        >
                          Qua Dịch thuật
                        </button>
                        <button
                          type="button"
                          onClick={() => handleUseInTransVoice(market, 3)}
                          className="px-2.5 py-1.5 rounded-lg bg-surface hover:bg-subtle/60 border border-subtle text-[11px] font-semibold text-primary transition-colors cursor-pointer"
                        >
                          Qua TTS
                        </button>
                        {isAdmin && (
                          <button
                            type="button"
                            disabled={togglingId === market.id}
                            onClick={() => void handleToggleActive(market)}
                            className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-secondary hover:text-primary hover:bg-surface transition-colors disabled:opacity-50 cursor-pointer"
                          >
                            {market.isActive ? "Tạm tắt" : "Kích hoạt"}
                          </button>
                        )}
                        {isAdmin && (
                          <button
                            type="button"
                            onClick={() => setDeletingMarket(market)}
                            className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-red-600 hover:bg-red-50 transition-colors cursor-pointer"
                          >
                            Xóa
                          </button>
                        )}
                      </>
                    }
                  />
                </div>
              )}
            </div>
          );
        })}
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
