import { useAuth } from "../../../contexts/AuthContext.tsx";
import { GlossaryManagerPanel } from "./GlossaryManagerPanel.tsx";
import { ConfirmModal } from "../../../components/common/ConfirmModal.tsx";
import { useMarketsWorkspaceState } from "../hooks/useMarketsWorkspaceState.ts";
import { useGlobalConfigActions } from "../hooks/useGlobalConfigActions.ts";
import { useMarketFormActions } from "../hooks/useMarketFormActions.ts";
import { deriveTtsCostSummary } from "./marketsWorkspace/helpers.ts";
import { UsageCostSection } from "./marketsWorkspace/UsageCostSection.tsx";
import { SharedConfigSection } from "./marketsWorkspace/SharedConfigSection.tsx";
import { MarketFilterBar } from "./marketsWorkspace/MarketFilterBar.tsx";
import { MarketList } from "./marketsWorkspace/MarketList.tsx";
import { MarketFormModal } from "./marketsWorkspace/MarketFormModal.tsx";
import { MarketPromptPreviewModal } from "./marketsWorkspace/MarketPromptPreviewModal.tsx";

export function MarketsWorkspace() {
  const { getAccessToken, setActiveWorkspace, setActivePipelineStep } =
    useAuth();

  const marketsState = useMarketsWorkspaceState(getAccessToken);
  const {
    markets,
    setMarkets,
    isLoading,
    errorMessage,
    noticeMessage,
    setNoticeMessage,
    globalConfig,
    draftTtsProvider,
    setDraftTtsProvider,
    draftOmnivoiceUrl,
    setDraftOmnivoiceUrl,
    draftOmnivoiceKey,
    setDraftOmnivoiceKey,
    draftGeminiKey,
    setDraftGeminiKey,
    draftOpenaiKey,
    setDraftOpenaiKey,
    clearOpenaiKey,
    setClearOpenaiKey,
    draftProviderChain,
    draftGeminiModel,
    setDraftGeminiModel,
    ttsHealth,
    setTtsHealth,
    isCheckingTts,
    draftPromptTemplate,
    setDraftPromptTemplate,
    isSharedConfigOpen,
    setIsSharedConfigOpen,
    isSavingGlobalConfig,
    dailyUsage,
    usageDays,
    setUsageDays,
    isLoadingUsage,
    isUsageTableOpen,
    setIsUsageTableOpen,
    searchQuery,
    setSearchQuery,
    statusFilter,
    setStatusFilter,
    setCurrentPage,
    isModalOpen,
    editingMarket,
    setEditingMarket,
    formState,
    setFormState,
    formError,
    isSubmitting,
    showFormPromptPreview,
    setShowFormPromptPreview,
    previewMarket,
    setPreviewMarket,
    deletingMarket,
    setDeletingMarket,
    isDeleting,
    togglingId,
    loadMarketsAndConfig,
    loadDailyUsage,
    filteredMarkets,
    safePage,
    paginatedMarkets,
    activeCount,
    isGlobalConfigDirty,
  } = marketsState;

  const {
    toggleProviderInChain,
    moveProviderInChain,
    handleSaveGlobalConfig,
    handleCheckTts,
    handleResetDefaultPrompt,
  } = useGlobalConfigActions(marketsState, getAccessToken);

  const {
    openCreateModal,
    openEditModal,
    closeModal,
    formBudgetPreview,
    formPromptPreview,
    handleSubmitForm,
    handleToggleActive,
    handleConfirmDelete,
    handleUseInTransVoice,
  } = useMarketFormActions(marketsState, {
    getAccessToken,
    setActiveWorkspace,
    setActivePipelineStep,
  });

  const {
    activeModelName,
    sharedProviderLabel,
    isEffectiveTtsPaid,
    effectiveTtsModel,
    effectiveTtsInputCost,
    effectiveTtsOutputCost,
  } = deriveTtsCostSummary({
    dailyUsage,
    globalConfig,
    draftTtsProvider,
    draftGeminiModel,
  });

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary px-4 sm:px-5 py-4 space-y-4 w-full">
      {/* Header */}
      <header className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-subtle pb-3">
        <h2 className="text-lg sm:text-xl font-bold text-primary tracking-tight">
          Thị trường
        </h2>

        <button
          type="button"
          onClick={openCreateModal}
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs sm:text-sm font-semibold shadow-xs transition-all self-start sm:self-auto"
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          Thêm thị trường
        </button>
      </header>

      {/* Notices */}
      {noticeMessage && (
        <div
          role="status"
          className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs sm:text-sm font-medium flex items-center justify-between gap-3"
        >
          <span>{noticeMessage}</span>
          <button
            type="button"
            onClick={() => setNoticeMessage("")}
            className="text-xs font-semibold text-emerald-900 hover:underline shrink-0"
          >
            Đóng
          </button>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs sm:text-sm font-medium flex items-center justify-between gap-3"
        >
          <span>{errorMessage}</span>
          <button
            type="button"
            onClick={() => void loadMarketsAndConfig()}
            className="text-xs font-semibold text-red-900 hover:underline shrink-0"
          >
            Thử lại
          </button>
        </div>
      )}

      {/* Daily API Cost & Active Translation Model Card */}
      <UsageCostSection
        globalConfig={globalConfig}
        dailyUsage={dailyUsage}
        usageDays={usageDays}
        setUsageDays={setUsageDays}
        isLoadingUsage={isLoadingUsage}
        isUsageTableOpen={isUsageTableOpen}
        setIsUsageTableOpen={setIsUsageTableOpen}
        loadDailyUsage={loadDailyUsage}
        activeModelName={activeModelName}
        sharedProviderLabel={sharedProviderLabel}
        isEffectiveTtsPaid={isEffectiveTtsPaid}
        effectiveTtsModel={effectiveTtsModel}
        effectiveTtsInputCost={effectiveTtsInputCost}
        effectiveTtsOutputCost={effectiveTtsOutputCost}
      />

      {/* Shared Configuration Panel (1 TTS Provider + 1 Shared Dubbing Prompt) */}
      <SharedConfigSection
        globalConfig={globalConfig}
        draftTtsProvider={draftTtsProvider}
        setDraftTtsProvider={setDraftTtsProvider}
        draftOmnivoiceUrl={draftOmnivoiceUrl}
        setDraftOmnivoiceUrl={setDraftOmnivoiceUrl}
        draftOmnivoiceKey={draftOmnivoiceKey}
        setDraftOmnivoiceKey={setDraftOmnivoiceKey}
        draftGeminiKey={draftGeminiKey}
        setDraftGeminiKey={setDraftGeminiKey}
        draftOpenaiKey={draftOpenaiKey}
        setDraftOpenaiKey={setDraftOpenaiKey}
        clearOpenaiKey={clearOpenaiKey}
        setClearOpenaiKey={setClearOpenaiKey}
        draftProviderChain={draftProviderChain}
        draftGeminiModel={draftGeminiModel}
        setDraftGeminiModel={setDraftGeminiModel}
        ttsHealth={ttsHealth}
        setTtsHealth={setTtsHealth}
        isCheckingTts={isCheckingTts}
        draftPromptTemplate={draftPromptTemplate}
        setDraftPromptTemplate={setDraftPromptTemplate}
        isSharedConfigOpen={isSharedConfigOpen}
        setIsSharedConfigOpen={setIsSharedConfigOpen}
        isSavingGlobalConfig={isSavingGlobalConfig}
        isGlobalConfigDirty={isGlobalConfigDirty}
        toggleProviderInChain={toggleProviderInChain}
        moveProviderInChain={moveProviderInChain}
        handleSaveGlobalConfig={handleSaveGlobalConfig}
        handleCheckTts={handleCheckTts}
        handleResetDefaultPrompt={handleResetDefaultPrompt}
        activeModelName={activeModelName}
      />

      <GlossaryManagerPanel
        getAccessToken={getAccessToken}
        markets={markets}
      />

      {/* Filters & Stats */}
      <MarketFilterBar
        markets={markets}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        statusFilter={statusFilter}
        setStatusFilter={setStatusFilter}
        activeCount={activeCount}
      />

      {/* Market List */}
      <MarketList
        markets={markets}
        setMarkets={setMarkets}
        isLoading={isLoading}
        setCurrentPage={setCurrentPage}
        setPreviewMarket={setPreviewMarket}
        setDeletingMarket={setDeletingMarket}
        togglingId={togglingId}
        filteredMarkets={filteredMarkets}
        safePage={safePage}
        paginatedMarkets={paginatedMarkets}
        openCreateModal={openCreateModal}
        openEditModal={openEditModal}
        handleToggleActive={handleToggleActive}
        handleUseInTransVoice={handleUseInTransVoice}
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
      />

      {/* Create / Edit Modal */}
      {isModalOpen && (
        <MarketFormModal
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
        />
      )}

      {/* Prompt Preview Modal for Market Card */}
      {previewMarket && (
        <MarketPromptPreviewModal
          globalConfig={globalConfig}
          previewMarket={previewMarket}
          setPreviewMarket={setPreviewMarket}
          activeModelName={activeModelName}
        />
      )}

      {/* Delete Confirmation */}
      <ConfirmModal
        isOpen={Boolean(deletingMarket)}
        title="Xóa thị trường?"
        description={
          deletingMarket
            ? `Bạn có chắc muốn xóa thị trường "${deletingMarket.name}" (${deletingMarket.code})? Hành động này không thể hoàn tác.`
            : ""
        }
        confirmLabel={isDeleting ? "Đang xóa..." : "Xóa thị trường"}
        cancelLabel="Hủy"
        isDangerous
        onCancel={() => {
          if (!isDeleting) setDeletingMarket(null);
        }}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
