import React, { useEffect, useMemo } from "react";
import type { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  createMarket,
  deleteMarket,
  listMarkets,
  MarketHttpError,
  updateMarket,
} from "../../../services/marketApi.ts";
import type { Market } from "../../../types/market.ts";
import {
  buildBudgetTable,
  renderMarketTranslationPrompt,
} from "../../../utils/translationPrompt.ts";
import { setDefaultMarketId } from "../../../utils/userSettings.ts";
import {
  changedMarketFields,
  EMPTY_FORM,
  formToPayload,
  marketToForm,
} from "../components/marketsWorkspace/helpers.ts";
import type { MarketsWorkspaceState } from "./useMarketsWorkspaceState.ts";

export function useMarketFormActions(
  state: MarketsWorkspaceState,
  auth: Pick<
    ReturnType<typeof useAuth>,
    "getAccessToken" | "setActiveWorkspace" | "setActivePipelineStep"
  >
) {
  const { getAccessToken, setActiveWorkspace, setActivePipelineStep } = auth;
  const {
    setMarkets,
    setErrorMessage,
    setNoticeMessage,
    globalConfig,
    draftPromptTemplate,
    setIsModalOpen,
    editingMarket,
    setEditingMarket,
    formState,
    setFormState,
    setFormError,
    isSubmitting,
    setIsSubmitting,
    setShowFormPromptPreview,
    deletingMarket,
    setDeletingMarket,
    setIsDeleting,
    setTogglingId,
  } = state;

  // Several markets can share one code, and with it this machine's voice settings,
  // so a change to one of them can change the others too.
  const reloadMarkets = async (isCurrent: () => boolean = () => true) => {
    try {
      const token = await getAccessToken();
      if (!token) return;
      const rows = await listMarkets(token);
      if (isCurrent()) setMarkets(rows);
    } catch {
      // Non-blocking: the list keeps its previous values.
    }
  };

  useEffect(() => {
    if (!editingMarket) return;
    let current = true;
    void reloadMarkets(() => current);
    return () => {
      current = false;
    };
    // Runs when a market is opened and after each voice change in the open form.
  }, [editingMarket]);

  const openCreateModal = () => {
    setEditingMarket(null);
    setFormState(EMPTY_FORM);
    setFormError("");
    setShowFormPromptPreview(false);
    setIsModalOpen(true);
  };

  const openEditModal = (market: Market) => {
    if (editingMarket?.id === market.id) {
      if (isSubmitting) return;
      setEditingMarket(null);
      setFormError("");
      setShowFormPromptPreview(false);
      return;
    }
    setIsModalOpen(false);
    setEditingMarket(market);
    setFormState(marketToForm(market));
    setFormError("");
    setShowFormPromptPreview(false);
  };

  const closeModal = () => {
    if (isSubmitting) return;
    setIsModalOpen(false);
    setEditingMarket(null);
    setFormError("");
  };

  const parsedFormCps = useMemo(() => {
    const num = Number(formState.charsPerSecond);
    return Number.isFinite(num) && num > 0 ? num : 15;
  }, [formState.charsPerSecond]);

  const formBudgetPreview = useMemo(
    () => buildBudgetTable(parsedFormCps),
    [parsedFormCps]
  );

  const formPromptPreview = useMemo(() => {
    const template =
      draftPromptTemplate ||
      globalConfig?.translationPromptTemplate ||
      globalConfig?.defaultTranslationPromptTemplate ||
      "";
    return renderMarketTranslationPrompt(template, {
      targetLanguage: formState.targetLanguage.trim() || "{lang}",
      charsPerSecond: parsedFormCps,
      langNotes: formState.langNotes,
    });
  }, [
    draftPromptTemplate,
    globalConfig,
    formState.targetLanguage,
    parsedFormCps,
    formState.langNotes,
  ]);

  const handleSubmitForm = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormError("");

    const code = formState.code.trim().toUpperCase();
    const name = formState.name.trim();
    const targetLanguage = formState.targetLanguage.trim();
    const charsPerSecond = Number(formState.charsPerSecond);
    const ttsSpeakingRate = Number(formState.ttsSpeakingRate);

    if (!code) {
      setFormError("Vui lòng nhập mã thị trường (ví dụ: VI, EN, TH).");
      return;
    }
    if (!/^[A-Z0-9_-]{2,16}$/.test(code)) {
      setFormError(
        "Mã thị trường chỉ gồm 2 đến 16 ký tự chữ in hoa, số, dấu gạch ngang hoặc gạch dưới."
      );
      return;
    }
    if (!name) {
      setFormError("Vui lòng nhập tên thị trường.");
      return;
    }
    if (!targetLanguage) {
      setFormError("Vui lòng nhập ngôn ngữ đích.");
      return;
    }
    if (
      !Number.isFinite(charsPerSecond) ||
      charsPerSecond <= 0 ||
      charsPerSecond > 50
    ) {
      setFormError("Hệ số ký tự/giây ({K}) phải nằm trong khoảng 1 đến 50.");
      return;
    }
    if (
      !Number.isFinite(ttsSpeakingRate) ||
      ttsSpeakingRate < 0.5 ||
      ttsSpeakingRate > 2.0
    ) {
      setFormError("Tốc độ đọc phải nằm trong khoảng 0.5 đến 2.0.");
      return;
    }

    setIsSubmitting(true);
    try {
      const token = await getAccessToken();
      if (!token) {
        setFormError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }

      if (editingMarket) {
        const updated = await updateMarket(
          token,
          editingMarket.id,
          changedMarketFields(formState, editingMarket)
        );
        setMarkets((prev) =>
          prev.map((item) => (item.id === updated.id ? updated : item))
        );
        setNoticeMessage(`Đã cập nhật thị trường "${updated.name}".`);
      } else {
        const created = await createMarket(token, formToPayload(formState));
        setMarkets((prev) => [created, ...prev]);
        setNoticeMessage(`Đã tạo thị trường "${created.name}".`);
      }
      setIsModalOpen(false);
      setEditingMarket(null);
      void reloadMarkets();
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setFormError(err.detail);
      } else {
        setFormError("Không thể lưu cấu hình thị trường. Vui lòng thử lại.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleToggleActive = async (market: Market) => {
    setTogglingId(market.id);
    setErrorMessage("");
    setNoticeMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const updated = await updateMarket(token, market.id, {
        isActive: !market.isActive,
      });
      setMarkets((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      setNoticeMessage(
        updated.isActive
          ? `Đã kích hoạt thị trường "${updated.name}".`
          : `Đã tạm tắt thị trường "${updated.name}".`
      );
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể cập nhật trạng thái thị trường.");
      }
    } finally {
      setTogglingId(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingMarket) return;
    setIsDeleting(true);
    setErrorMessage("");
    setNoticeMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      await deleteMarket(token, deletingMarket.id);
      setMarkets((prev) =>
        prev.filter((item) => item.id !== deletingMarket.id)
      );
      setNoticeMessage(`Đã xóa thị trường "${deletingMarket.name}".`);
      setDeletingMarket(null);
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể xóa thị trường.");
      }
    } finally {
      setIsDeleting(false);
    }
  };

  const handleUseInTransVoice = (market: Market, targetStep: 2 | 3) => {
    setDefaultMarketId(market.id);
    setActiveWorkspace("transvoice");
    setActivePipelineStep(targetStep);
  };

  return {
    openCreateModal,
    openEditModal,
    closeModal,
    parsedFormCps,
    formBudgetPreview,
    formPromptPreview,
    handleSubmitForm,
    handleToggleActive,
    handleConfirmDelete,
    handleUseInTransVoice,
  };
}
