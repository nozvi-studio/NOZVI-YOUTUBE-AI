import type React from "react";
import { useAuth } from "../../../../contexts/AuthContext.tsx";
import { providerForMarket, VINA_TTS } from "../../../../utils/ttsProvider.ts";
import { useTtsProviderChoice } from "../../../../utils/useTtsProviderChoice.ts";
import { VinaVoicePicker } from "../VinaVoicePicker.tsx";
import { VoiceSampleEditor } from "../VoiceSampleEditor.tsx";
import { MarketClimaxFields } from "./MarketClimaxFields.tsx";
import { rebaseMarketForm } from "./helpers.ts";
import type { MarketsWorkspaceViewModel } from "./types.ts";

export type MarketFormFieldsProps = Pick<
  MarketsWorkspaceViewModel,
  | "setMarkets"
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
> & {
  idPrefix?: string;
  cancelLabel?: string;
  extraActions?: React.ReactNode;
};

export function MarketFormFields({
  setMarkets,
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
  idPrefix = "market",
  cancelLabel = "Hủy",
  extraActions,
}: MarketFormFieldsProps) {
  const { profile } = useAuth();
  const isAdmin = profile?.role === "admin";
  const { choice: ttsChoice } = useTtsProviderChoice();
  const sharedTtsProvider = globalConfig?.ttsProvider || draftTtsProvider;
  const effectiveTtsProvider = !ttsChoice
    ? sharedTtsProvider
    : editingMarket
      ? providerForMarket(ttsChoice, editingMarket.id)
      : ttsChoice.provider;
  const vinaLanguage =
    editingMarket &&
    ttsChoice?.options.some((item) => item.id === VINA_TTS && item.ready)
      ? ttsChoice.vinaLanguages[editingMarket.id]
      : undefined;
  const parsedRate = Number(formState.ttsSpeakingRate);
  const safeRate = Number.isFinite(parsedRate)
    ? Math.max(0.5, Math.min(2.0, parsedRate))
    : 1.0;

  return (
    <div className="space-y-4">
      {formError && (
        <div
          role="alert"
          className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium"
        >
          {formError}
        </div>
      )}

      <form onSubmit={handleSubmitForm} className="space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="space-y-1">
            <label
              htmlFor={`${idPrefix}-code`}
              className="block text-xs font-semibold text-primary"
            >
              Mã thị trường *
            </label>
            <input
              id={`${idPrefix}-code`}
              disabled={!isAdmin}
              type="text"
              required
              maxLength={16}
              value={formState.code}
              onChange={(e) =>
                setFormState((prev) => ({
                  ...prev,
                  code: e.target.value.toUpperCase(),
                }))
              }
              placeholder="VD: VI, US, TH"
              className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-60 disabled:cursor-not-allowed"
            />
          </div>

          <div className="space-y-1 sm:col-span-2">
            <label
              htmlFor={`${idPrefix}-name`}
              className="block text-xs font-semibold text-primary"
            >
              Tên thị trường *
            </label>
            <input
              id={`${idPrefix}-name`}
              disabled={!isAdmin}
              type="text"
              required
              maxLength={100}
              value={formState.name}
              onChange={(e) =>
                setFormState((prev) => ({ ...prev, name: e.target.value }))
              }
              placeholder="VD: Việt Nam, Hoa Kỳ, Thái Lan"
              className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-60 disabled:cursor-not-allowed"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="space-y-1">
            <label
              htmlFor={`${idPrefix}-language`}
              className="block text-xs font-semibold text-primary"
            >
              Ngôn ngữ đích ({"{lang}"}) *
            </label>
            <input
              id={`${idPrefix}-language`}
              disabled={!isAdmin}
              type="text"
              required
              maxLength={64}
              value={formState.targetLanguage}
              onChange={(e) =>
                setFormState((prev) => ({
                  ...prev,
                  targetLanguage: e.target.value,
                }))
              }
              placeholder="VD: Tiếng Việt, Tiếng Anh, Tiếng Thái"
              className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-60 disabled:cursor-not-allowed"
            />
          </div>

          <div className="space-y-1">
            <label
              htmlFor={`${idPrefix}-cps`}
              className="block text-xs font-semibold text-primary"
            >
              Hệ số độ dài {"{K}"} (ký tự/giây) *
            </label>
            <input
              id={`${idPrefix}-cps`}
              type="number"
              min={1}
              max={50}
              step="any"
              required
              value={formState.charsPerSecond}
              onChange={(e) =>
                setFormState((prev) => ({
                  ...prev,
                  charsPerSecond: e.target.value,
                }))
              }
              className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            />
          </div>
        </div>

        {/* Auto-generated budget_table preview */}
        <div className="p-3 rounded-xl bg-surface border border-subtle text-[11px] text-secondary whitespace-pre-line font-mono">
          {formBudgetPreview}
        </div>

        <div className="space-y-1">
          <label
            htmlFor={`${idPrefix}-lang-notes`}
            className="block text-xs font-semibold text-primary"
          >
            Ghi chú riêng theo ngôn ngữ ({"{lang_notes}"})
          </label>
          <textarea
            id={`${idPrefix}-lang-notes`}
            readOnly={!isAdmin}
            rows={4}
            maxLength={4000}
            value={formState.langNotes}
            onChange={(e) =>
              setFormState((prev) => ({
                ...prev,
                langNotes: e.target.value,
              }))
            }
            placeholder="VD: Lưu ý xưng hô đặc thù, từ fan phim Trung của ngôn ngữ đích, quy ước tên nhân vật..."
            className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent resize-y read-only:opacity-60"
          />
        </div>

        {/* Speaking Rate + optional Voice Names (non-OmniVoice) */}
        {effectiveTtsProvider !== "omnivoice" && effectiveTtsProvider !== VINA_TTS && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1">
              <label
                htmlFor={`${idPrefix}-voice-male`}
                className="block text-xs font-semibold text-primary"
              >
                Giọng đọc Nam
              </label>
              <input
                id={`${idPrefix}-voice-male`}
                type="text"
                maxLength={128}
                value={formState.ttsVoiceMale}
                onChange={(e) =>
                  setFormState((prev) => ({
                    ...prev,
                    ttsVoiceMale: e.target.value,
                  }))
                }
                placeholder="VD: Puck"
                className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor={`${idPrefix}-voice-female`}
                className="block text-xs font-semibold text-primary"
              >
                Giọng đọc Nữ
              </label>
              <input
                id={`${idPrefix}-voice-female`}
                type="text"
                maxLength={128}
                value={formState.ttsVoiceFemale}
                onChange={(e) =>
                  setFormState((prev) => ({
                    ...prev,
                    ttsVoiceFemale: e.target.value,
                  }))
                }
                placeholder="VD: Kore"
                className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>
          </div>
        )}

        {/* Speaking Rate & Climax Audio Controls (2 columns) */}
        <div
          className={`grid grid-cols-1 ${
            editingMarket ? "md:grid-cols-2" : "md:max-w-md"
          } gap-4 pt-2 border-t border-subtle`}
        >
          <div className="p-3.5 rounded-xl bg-surface border border-subtle space-y-2 flex flex-col justify-center">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor={`${idPrefix}-tts-rate`}
                className="text-xs font-semibold text-primary"
              >
                Tốc độ đọc
              </label>
              <span className="text-xs font-bold tabular-nums text-primary">
                {safeRate.toFixed(2)}x
              </span>
            </div>
            <input
              id={`${idPrefix}-tts-rate`}
              type="range"
              min={0.5}
              max={2.0}
              step={0.05}
              value={safeRate}
              onChange={(e) =>
                setFormState((prev) => ({
                  ...prev,
                  ttsSpeakingRate: e.target.value,
                }))
              }
              className="w-full accent-accent cursor-pointer"
            />
            <div className="flex items-center justify-between text-[11px] text-muted tabular-nums">
              <span>0.50x</span>
              <span>2.00x</span>
            </div>
          </div>

          {editingMarket && (
            <div className="p-3.5 rounded-xl bg-surface border border-subtle">
              <MarketClimaxFields
                ttsProvider={effectiveTtsProvider}
                formState={formState}
                setFormState={setFormState}
              />
            </div>
          )}
        </div>

        {vinaLanguage && (
          <VinaVoicePicker
            idPrefix={idPrefix}
            language={vinaLanguage}
            voices={{
              male: formState.vinaVoiceMale,
              female: formState.vinaVoiceFemale,
            }}
            onChange={(gender, voiceId) =>
              setFormState((prev) => ({
                ...prev,
                [gender === "male" ? "vinaVoiceMale" : "vinaVoiceFemale"]: voiceId,
              }))
            }
          />
        )}

        {/* OmniVoice Reference Voice Samples */}
        {effectiveTtsProvider === "omnivoice" && (
          <div className="space-y-2 pt-2 border-t border-subtle">
            <p className="text-xs font-semibold text-primary">
              Giọng mẫu Nam / Nữ
            </p>
            {editingMarket ? (
              <VoiceSampleEditor
                market={editingMarket}
                onUpdated={(updated) => {
                  setFormState((prev) =>
                    rebaseMarketForm(prev, editingMarket, updated)
                  );
                  setEditingMarket(updated);
                  setMarkets((prev) =>
                    prev.map((m) => (m.id === updated.id ? updated : m))
                  );
                }}
              />
            ) : (
              <p className="text-xs text-secondary">
                Sau khi tạo thị trường, bạn có thể mở lại để tải lên file
                giọng mẫu Nam và Nữ (3–25 giây).
              </p>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          {/* An existing market is switched by the button in its action row. */}
          {isAdmin && !editingMarket && (
            <label className="inline-flex items-center gap-2 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={formState.isActive}
                onChange={(e) =>
                  setFormState((prev) => ({
                    ...prev,
                    isActive: e.target.checked,
                  }))
                }
                className="w-4 h-4 rounded border-subtle text-accent focus:ring-accent"
              />
              <span className="text-xs font-semibold text-primary">
                Kích hoạt thị trường này để dùng trong TransVoice Pipeline
              </span>
            </label>
          )}

          <button
            type="button"
            onClick={() => setShowFormPromptPreview((prev) => !prev)}
            className="text-xs font-semibold text-accent hover:underline shrink-0 cursor-pointer"
          >
            {showFormPromptPreview
              ? "Ẩn xem trước prompt"
              : "Xem trước prompt hoàn chỉnh"}
          </button>
        </div>

        {showFormPromptPreview && (
          <div className="p-3.5 rounded-xl bg-surface border border-subtle max-h-60 overflow-y-auto">
            <p className="text-[10px] font-bold uppercase tracking-wider text-muted mb-2">
              Prompt hoàn chỉnh sẽ gửi tới {activeModelName}
            </p>
            <pre className="text-xs text-primary whitespace-pre-wrap font-mono leading-relaxed">
              {formPromptPreview}
            </pre>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2.5 pt-3 border-t border-subtle">
          <div className="flex flex-wrap items-center gap-1.5">
            {extraActions}
          </div>

          <div className="flex items-center gap-2.5 ml-auto">
            <button
              type="button"
              onClick={closeModal}
              disabled={isSubmitting}
              className="px-4 py-2 rounded-xl border border-subtle text-xs sm:text-sm font-semibold text-secondary hover:text-primary hover:bg-surface transition-colors disabled:opacity-50 cursor-pointer"
            >
              {cancelLabel}
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-4 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs sm:text-sm font-semibold transition-colors disabled:opacity-50 cursor-pointer"
            >
              {isSubmitting
                ? "Đang lưu..."
                : editingMarket
                  ? "Lưu thay đổi"
                  : "Tạo thị trường"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}

type MarketFormModalProps = MarketFormFieldsProps;

export function MarketFormModal(props: MarketFormModalProps) {
  const { editingMarket, closeModal, isSubmitting } = props;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="market-modal-title"
      onClick={closeModal}
    >
      <div
        className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl bg-surface border border-subtle shadow-2xl p-6 space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3">
          <h3
            id="market-modal-title"
            className="text-base sm:text-lg font-bold text-primary"
          >
            {editingMarket ? "Chỉnh sửa thị trường" : "Thêm thị trường mới"}
          </h3>
          <button
            type="button"
            onClick={closeModal}
            disabled={isSubmitting}
            className="p-1.5 rounded-lg text-secondary hover:text-primary hover:bg-canvas transition-colors"
            aria-label="Đóng"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        <MarketFormFields {...props} />
      </div>
    </div>
  );
}
