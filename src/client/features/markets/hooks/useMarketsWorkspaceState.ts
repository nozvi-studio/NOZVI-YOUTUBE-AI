import { useCallback, useEffect, useMemo, useState } from "react";
import type { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  getDailyApiUsage,
  getMarketGlobalConfig,
  listMarkets,
  MarketHttpError,
} from "../../../services/marketApi.ts";
import type {
  DailyApiUsageResponse,
  Market,
  MarketGlobalConfig,
  TranslationProviderId,
  TtsHealthResponse,
} from "../../../types/market.ts";
import { DEFAULT_LIST_PAGE_SIZE } from "../../../components/common/PaginationBar.tsx";
import {
  EMPTY_FORM,
  type MarketFormState,
} from "../components/marketsWorkspace/helpers.ts";

export function useMarketsWorkspaceState(
  getAccessToken: ReturnType<typeof useAuth>["getAccessToken"]
) {
  // Markets list state
  const [markets, setMarkets] = useState<Market[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");
  const [noticeMessage, setNoticeMessage] = useState("");

  // Shared config state (1 TTS provider + 1 shared dubbing prompt)
  const [globalConfig, setGlobalConfig] = useState<MarketGlobalConfig | null>(
    null
  );
  const [draftTtsProvider, setDraftTtsProvider] = useState("omnivoice");
  const [draftOmnivoiceUrl, setDraftOmnivoiceUrl] = useState("");
  const [draftOmnivoiceKey, setDraftOmnivoiceKey] = useState("");
  const [draftGeminiKey, setDraftGeminiKey] = useState("");
  const [draftOpenaiKey, setDraftOpenaiKey] = useState("");
  const [clearOpenaiKey, setClearOpenaiKey] = useState(false);
  const [draftProviderChain, setDraftProviderChain] = useState<
    TranslationProviderId[]
  >(["anthropic"]);
  const [draftGeminiModel, setDraftGeminiModel] = useState(
    "gemini-2.5-flash-preview-tts"
  );
  const [ttsHealth, setTtsHealth] = useState<TtsHealthResponse | null>(null);
  const [isCheckingTts, setIsCheckingTts] = useState(false);
  const [draftPromptTemplate, setDraftPromptTemplate] = useState("");
  const [isSharedConfigOpen, setIsSharedConfigOpen] = useState(false);
  const [isSavingGlobalConfig, setIsSavingGlobalConfig] = useState(false);

  // Daily API cost state
  const [dailyUsage, setDailyUsage] = useState<DailyApiUsageResponse | null>(
    null
  );
  const [usageDays, setUsageDays] = useState<number>(7);
  const [isLoadingUsage, setIsLoadingUsage] = useState(false);
  const [isUsageTableOpen, setIsUsageTableOpen] = useState(false);

  // Filters & pagination
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<
    "all" | "active" | "inactive"
  >("all");
  const [currentPage, setCurrentPage] = useState(1);

  // Create / Edit modal state
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingMarket, setEditingMarket] = useState<Market | null>(null);
  const [formState, setFormState] = useState<MarketFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showFormPromptPreview, setShowFormPromptPreview] = useState(false);

  // Prompt preview modal for a market card
  const [previewMarket, setPreviewMarket] = useState<Market | null>(null);

  // Delete confirmation & toggle loading state
  const [deletingMarket, setDeletingMarket] = useState<Market | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [togglingId, setTogglingId] = useState<string | null>(null);

  const loadMarketsAndConfig = useCallback(async () => {
    setIsLoading(true);
    setErrorMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const [marketRows, configData] = await Promise.all([
        listMarkets(token),
        getMarketGlobalConfig(token),
      ]);
      setMarkets(marketRows);
      setGlobalConfig(configData);
      setDraftTtsProvider(configData.ttsProvider);
      setDraftOmnivoiceUrl(configData.omnivoiceApiUrl || "");
      setDraftOmnivoiceKey("");
      setDraftGeminiKey("");
      setDraftOpenaiKey("");
      setClearOpenaiKey(false);
      setDraftProviderChain(
        configData.translationProviderChain &&
          configData.translationProviderChain.length > 0
          ? configData.translationProviderChain
          : ["anthropic"]
      );
      setDraftGeminiModel(
        configData.geminiTtsModel || "gemini-2.5-flash-preview-tts"
      );
      setDraftPromptTemplate(configData.translationPromptTemplate);
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể tải dữ liệu thị trường.");
      }
    } finally {
      setIsLoading(false);
    }
  }, [getAccessToken]);

  const loadDailyUsage = useCallback(
    async (daysToFetch: number) => {
      setIsLoadingUsage(true);
      try {
        const token = await getAccessToken();
        if (!token) return;
        const usageData = await getDailyApiUsage(token, daysToFetch);
        setDailyUsage(usageData);
      } catch {
        // Non-blocking: keep previous usage snapshot if transient error occurs
      } finally {
        setIsLoadingUsage(false);
      }
    },
    [getAccessToken]
  );

  useEffect(() => {
    void loadMarketsAndConfig();
  }, [loadMarketsAndConfig]);

  useEffect(() => {
    void loadDailyUsage(usageDays);
  }, [loadDailyUsage, usageDays]);

  const filteredMarkets = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return markets.filter((item) => {
      if (statusFilter === "active" && !item.isActive) return false;
      if (statusFilter === "inactive" && item.isActive) return false;
      if (!query) return true;
      return (
        item.code.toLowerCase().includes(query) ||
        item.name.toLowerCase().includes(query) ||
        item.targetLanguage.toLowerCase().includes(query) ||
        item.ttsVoiceMale.toLowerCase().includes(query) ||
        item.ttsVoiceFemale.toLowerCase().includes(query)
      );
    });
  }, [markets, searchQuery, statusFilter]);

  const totalPages = Math.max(
    1,
    Math.ceil(filteredMarkets.length / DEFAULT_LIST_PAGE_SIZE)
  );
  const safePage = Math.min(currentPage, totalPages);

  useEffect(() => {
    setCurrentPage(1);
  }, [searchQuery, statusFilter]);

  useEffect(() => {
    if (currentPage > totalPages) {
      setCurrentPage(totalPages);
    }
  }, [currentPage, totalPages]);

  const paginatedMarkets = useMemo(() => {
    const startIndex = (safePage - 1) * DEFAULT_LIST_PAGE_SIZE;
    return filteredMarkets.slice(
      startIndex,
      startIndex + DEFAULT_LIST_PAGE_SIZE
    );
  }, [filteredMarkets, safePage]);

  const activeCount = useMemo(
    () => markets.filter((m) => m.isActive).length,
    [markets]
  );

  const isGlobalConfigDirty = useMemo(() => {
    if (!globalConfig) return false;
    const savedChain =
      globalConfig.translationProviderChain &&
      globalConfig.translationProviderChain.length > 0
        ? globalConfig.translationProviderChain
        : (["anthropic"] as TranslationProviderId[]);
    const chainChanged =
      draftProviderChain.length !== savedChain.length ||
      draftProviderChain.some((id, idx) => id !== savedChain[idx]);
    return (
      draftTtsProvider !== globalConfig.ttsProvider ||
      draftOmnivoiceUrl.trim() !== (globalConfig.omnivoiceApiUrl || "").trim() ||
      draftOmnivoiceKey.trim().length > 0 ||
      draftGeminiKey.trim().length > 0 ||
      draftOpenaiKey.trim().length > 0 ||
      clearOpenaiKey ||
      chainChanged ||
      draftGeminiModel.trim() !==
        (globalConfig.geminiTtsModel || "gemini-2.5-flash-preview-tts").trim() ||
      draftPromptTemplate.trim() !==
        globalConfig.translationPromptTemplate.trim()
    );
  }, [
    globalConfig,
    draftTtsProvider,
    draftOmnivoiceUrl,
    draftOmnivoiceKey,
    draftGeminiKey,
    draftOpenaiKey,
    clearOpenaiKey,
    draftProviderChain,
    draftGeminiModel,
    draftPromptTemplate,
  ]);

  return {
    markets,
    setMarkets,
    isLoading,
    setIsLoading,
    errorMessage,
    setErrorMessage,
    noticeMessage,
    setNoticeMessage,
    globalConfig,
    setGlobalConfig,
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
    setDraftProviderChain,
    draftGeminiModel,
    setDraftGeminiModel,
    ttsHealth,
    setTtsHealth,
    isCheckingTts,
    setIsCheckingTts,
    draftPromptTemplate,
    setDraftPromptTemplate,
    isSharedConfigOpen,
    setIsSharedConfigOpen,
    isSavingGlobalConfig,
    setIsSavingGlobalConfig,
    dailyUsage,
    setDailyUsage,
    usageDays,
    setUsageDays,
    isLoadingUsage,
    setIsLoadingUsage,
    isUsageTableOpen,
    setIsUsageTableOpen,
    searchQuery,
    setSearchQuery,
    statusFilter,
    setStatusFilter,
    currentPage,
    setCurrentPage,
    isModalOpen,
    setIsModalOpen,
    editingMarket,
    setEditingMarket,
    formState,
    setFormState,
    formError,
    setFormError,
    isSubmitting,
    setIsSubmitting,
    showFormPromptPreview,
    setShowFormPromptPreview,
    previewMarket,
    setPreviewMarket,
    deletingMarket,
    setDeletingMarket,
    isDeleting,
    setIsDeleting,
    togglingId,
    setTogglingId,
    loadMarketsAndConfig,
    loadDailyUsage,
    filteredMarkets,
    totalPages,
    safePage,
    paginatedMarkets,
    activeCount,
    isGlobalConfigDirty,
  };
}

export type MarketsWorkspaceState = ReturnType<typeof useMarketsWorkspaceState>;
