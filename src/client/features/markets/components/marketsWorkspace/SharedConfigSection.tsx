import { TTS_PROVIDER_OPTIONS } from "../../../../utils/translationPrompt.ts";
import { GeminiTtsConnectionFields } from "./GeminiTtsConnectionFields.tsx";
import { OmnivoiceConnectionFields } from "./OmnivoiceConnectionFields.tsx";
import { TranslationProviderChain } from "./TranslationProviderChain.tsx";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type SharedConfigSectionProps = Pick<MarketsWorkspaceViewModel, "globalConfig" | "draftTtsProvider" | "setDraftTtsProvider" | "draftOmnivoiceUrl" | "setDraftOmnivoiceUrl" | "draftOmnivoiceKey" | "setDraftOmnivoiceKey" | "draftGeminiKey" | "setDraftGeminiKey" | "draftOpenaiKey" | "setDraftOpenaiKey" | "clearOpenaiKey" | "setClearOpenaiKey" | "draftProviderChain" | "draftGeminiModel" | "setDraftGeminiModel" | "ttsHealth" | "setTtsHealth" | "isCheckingTts" | "draftPromptTemplate" | "setDraftPromptTemplate" | "isSharedConfigOpen" | "setIsSharedConfigOpen" | "isSavingGlobalConfig" | "isGlobalConfigDirty" | "toggleProviderInChain" | "moveProviderInChain" | "handleSaveGlobalConfig" | "handleCheckTts" | "handleResetDefaultPrompt" | "activeModelName">;

export function SharedConfigSection({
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
  isGlobalConfigDirty,
  toggleProviderInChain,
  moveProviderInChain,
  handleSaveGlobalConfig,
  handleCheckTts,
  handleResetDefaultPrompt,
  activeModelName,
}: SharedConfigSectionProps) {
  return (
    <section className="bg-surface border border-subtle rounded-2xl p-4 sm:p-5 shadow-card space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <h3 className="text-sm sm:text-base font-bold text-primary">
          Cấu hình dùng chung cho tất cả thị trường
        </h3>
        <button
          type="button"
          onClick={() => setIsSharedConfigOpen((prev) => !prev)}
          className="px-3.5 py-2 rounded-xl border border-subtle bg-canvas hover:bg-surface text-xs font-semibold text-primary transition-colors self-start sm:self-auto shrink-0"
        >
          {isSharedConfigOpen
            ? "Thu gọn cấu hình chung"
            : "Chỉnh sửa nhà cung cấp & Prompt chung"}
        </button>
      </div>

      {isSharedConfigOpen && (
        <form
          onSubmit={handleSaveGlobalConfig}
          className="space-y-4 pt-3 border-t border-subtle"
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1">
              <label
                htmlFor="shared-tts-provider"
                className="block text-xs font-semibold text-primary"
              >
                Nhà cung cấp TTS dùng chung
              </label>
              <select
                id="shared-tts-provider"
                value={draftTtsProvider}
                onChange={(e) => {
                  setDraftTtsProvider(e.target.value);
                  setTtsHealth(null);
                }}
                className="w-full px-3 py-2 rounded-xl bg-canvas border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
              >
                {TTS_PROVIDER_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1">
              <span className="block text-xs font-semibold text-primary">
                Model dịch thuật đang cấu hình
              </span>
              <div className="px-3 py-2 rounded-xl bg-canvas border border-subtle text-xs sm:text-sm font-mono font-semibold text-primary">
                {activeModelName}
              </div>
            </div>
          </div>

          {draftTtsProvider === "gemini_tts" && (
            <GeminiTtsConnectionFields
              globalConfig={globalConfig}
              draftGeminiKey={draftGeminiKey}
              setDraftGeminiKey={setDraftGeminiKey}
              draftGeminiModel={draftGeminiModel}
              setDraftGeminiModel={setDraftGeminiModel}
              ttsHealth={ttsHealth}
              isCheckingTts={isCheckingTts}
              handleCheckTts={handleCheckTts}
            />
          )}

          {draftTtsProvider === "omnivoice" && (
            <OmnivoiceConnectionFields
              globalConfig={globalConfig}
              draftOmnivoiceUrl={draftOmnivoiceUrl}
              setDraftOmnivoiceUrl={setDraftOmnivoiceUrl}
              draftOmnivoiceKey={draftOmnivoiceKey}
              setDraftOmnivoiceKey={setDraftOmnivoiceKey}
              ttsHealth={ttsHealth}
              isCheckingTts={isCheckingTts}
              handleCheckTts={handleCheckTts}
            />
          )}

          {/* Multi-Provider Translation Fallback Chain */}
          <TranslationProviderChain
            globalConfig={globalConfig}
            draftTtsProvider={draftTtsProvider}
            draftGeminiKey={draftGeminiKey}
            setDraftGeminiKey={setDraftGeminiKey}
            draftOpenaiKey={draftOpenaiKey}
            setDraftOpenaiKey={setDraftOpenaiKey}
            clearOpenaiKey={clearOpenaiKey}
            setClearOpenaiKey={setClearOpenaiKey}
            draftProviderChain={draftProviderChain}
            toggleProviderInChain={toggleProviderInChain}
            moveProviderInChain={moveProviderInChain}
            activeModelName={activeModelName}
          />

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="shared-translation-prompt"
                className="block text-xs font-semibold text-primary"
              >
                Prompt dịch lồng tiếng dùng chung
              </label>
              <button
                type="button"
                onClick={handleResetDefaultPrompt}
                className="text-xs font-semibold text-accent hover:underline"
              >
                Khôi phục prompt mặc định
              </button>
            </div>
            <textarea
              id="shared-translation-prompt"
              rows={12}
              value={draftPromptTemplate}
              onChange={(e) => setDraftPromptTemplate(e.target.value)}
              className="w-full px-3 py-2.5 rounded-xl bg-canvas border border-subtle text-xs font-mono leading-relaxed text-primary focus:outline-none focus:ring-2 focus:ring-accent resize-y"
            />
          </div>

          <div className="flex items-center justify-end gap-2">
            <button
              type="submit"
              disabled={isSavingGlobalConfig || !isGlobalConfigDirty}
              className="px-4 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs sm:text-sm font-semibold transition-colors disabled:opacity-50"
            >
              {isSavingGlobalConfig ? "Đang lưu..." : "Lưu cấu hình chung"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
