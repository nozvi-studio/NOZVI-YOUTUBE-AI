import type React from "react";
import type { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  checkTtsHealth,
  MarketHttpError,
  updateMarketGlobalConfig,
} from "../../../services/marketApi.ts";
import type { TranslationProviderId } from "../../../types/market.ts";
import type { MarketsWorkspaceState } from "./useMarketsWorkspaceState.ts";

export function useGlobalConfigActions(
  state: MarketsWorkspaceState,
  getAccessToken: ReturnType<typeof useAuth>["getAccessToken"]
) {
  const {
    setErrorMessage,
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
    setTtsHealth,
    setIsCheckingTts,
    draftPromptTemplate,
    setDraftPromptTemplate,
    setIsSavingGlobalConfig,
    usageDays,
    loadDailyUsage,
  } = state;

  const toggleProviderInChain = (providerId: TranslationProviderId) => {
    setDraftProviderChain((prev) => {
      if (prev.includes(providerId)) {
        if (prev.length <= 1) return prev;
        return prev.filter((id) => id !== providerId);
      }
      return [...prev, providerId];
    });
  };

  const moveProviderInChain = (
    providerId: TranslationProviderId,
    delta: -1 | 1
  ) => {
    setDraftProviderChain((prev) => {
      const idx = prev.indexOf(providerId);
      const nextIdx = idx + delta;
      if (idx < 0 || nextIdx < 0 || nextIdx >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(nextIdx, 0, item);
      return copy;
    });
  };

  const handleSaveGlobalConfig = async (event: React.FormEvent) => {
    event.preventDefault();
    setErrorMessage("");
    setNoticeMessage("");
    setIsSavingGlobalConfig(true);
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const updated = await updateMarketGlobalConfig(token, {
        ttsProvider: draftTtsProvider,
        omnivoiceApiUrl: draftOmnivoiceUrl.trim(),
        ...(draftOmnivoiceKey.trim()
          ? { omnivoiceApiKey: draftOmnivoiceKey.trim() }
          : {}),
        ...(draftGeminiKey.trim()
          ? { geminiApiKey: draftGeminiKey.trim() }
          : {}),
        ...(clearOpenaiKey
          ? { openaiApiKey: "" }
          : draftOpenaiKey.trim()
            ? { openaiApiKey: draftOpenaiKey.trim() }
            : {}),
        translationProviderChain: draftProviderChain,
        geminiTtsModel: draftGeminiModel.trim(),
        translationPromptTemplate: draftPromptTemplate,
      });
      setGlobalConfig(updated);
      setDraftTtsProvider(updated.ttsProvider);
      setDraftOmnivoiceUrl(updated.omnivoiceApiUrl || "");
      setDraftOmnivoiceKey("");
      setDraftGeminiKey("");
      setDraftOpenaiKey("");
      setClearOpenaiKey(false);
      setDraftProviderChain(
        updated.translationProviderChain &&
          updated.translationProviderChain.length > 0
          ? updated.translationProviderChain
          : ["anthropic"]
      );
      setDraftGeminiModel(
        updated.geminiTtsModel || "gemini-2.5-flash-preview-tts"
      );
      setDraftPromptTemplate(updated.translationPromptTemplate);
      setNoticeMessage(
        "Đã lưu cấu hình nhà cung cấp dịch thuật, TTS và prompt dùng chung."
      );
      void loadDailyUsage(usageDays);
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể lưu cấu hình dùng chung.");
      }
    } finally {
      setIsSavingGlobalConfig(false);
    }
  };

  const handleCheckTts = async () => {
    setIsCheckingTts(true);
    setTtsHealth(null);
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const result = await checkTtsHealth(token, {
        ttsProvider: draftTtsProvider,
        omnivoiceApiUrl: draftOmnivoiceUrl.trim(),
        ...(draftOmnivoiceKey.trim()
          ? { omnivoiceApiKey: draftOmnivoiceKey.trim() }
          : {}),
        ...(draftGeminiKey.trim()
          ? { geminiApiKey: draftGeminiKey.trim() }
          : {}),
        geminiTtsModel: draftGeminiModel.trim(),
      });
      setTtsHealth(result);
    } catch (err) {
      setTtsHealth({
        ok: false,
        mode: "remote",
        message:
          err instanceof MarketHttpError
            ? err.detail
            : "Không thể kiểm tra kết nối nhà cung cấp giọng đọc.",
      });
    } finally {
      setIsCheckingTts(false);
    }
  };

  const handleResetDefaultPrompt = () => {
    if (!globalConfig) return;
    setDraftPromptTemplate(globalConfig.defaultTranslationPromptTemplate);
  };

  return {
    toggleProviderInChain,
    moveProviderInChain,
    handleSaveGlobalConfig,
    handleCheckTts,
    handleResetDefaultPrompt,
  };
}
