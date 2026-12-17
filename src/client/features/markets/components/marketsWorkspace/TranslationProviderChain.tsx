import type { TranslationProviderId } from "../../../../types/market.ts";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type TranslationProviderChainProps = Pick<MarketsWorkspaceViewModel, "globalConfig" | "draftTtsProvider" | "draftGeminiKey" | "setDraftGeminiKey" | "draftOpenaiKey" | "setDraftOpenaiKey" | "clearOpenaiKey" | "setClearOpenaiKey" | "draftProviderChain" | "toggleProviderInChain" | "moveProviderInChain" | "activeModelName">;

export function TranslationProviderChain({
  globalConfig,
  draftTtsProvider,
  draftGeminiKey,
  setDraftGeminiKey,
  draftOpenaiKey,
  setDraftOpenaiKey,
  clearOpenaiKey,
  setClearOpenaiKey,
  draftProviderChain,
  toggleProviderInChain,
  moveProviderInChain,
  activeModelName,
}: TranslationProviderChainProps) {
  return (
    <div className="p-3.5 rounded-xl bg-canvas border border-subtle space-y-3">
      <div className="space-y-0.5">
        <p className="text-xs font-semibold text-primary">
          Chuỗi nhà cung cấp dịch thuật &amp; dự phòng tự động
        </p>
        <p className="text-[11px] text-secondary">
          Hệ thống gọi theo thứ tự ưu tiên từ trên xuống. Nếu nhà cung
          cấp chính lỗi hoặc quá giới hạn, tự động chuyển sang nhà cung
          cấp dự phòng kế tiếp.
        </p>
      </div>

      <div className="space-y-2">
        {(() => {
          const catalog = globalConfig?.translationProviders ?? [
            {
              id: "anthropic" as TranslationProviderId,
              label: "Anthropic Claude",
              model: activeModelName,
              configured: true,
            },
            {
              id: "openai" as TranslationProviderId,
              label: "OpenAI",
              model: "gpt-5.6",
              configured: Boolean(globalConfig?.hasOpenaiApiKey),
            },
            {
              id: "gemini" as TranslationProviderId,
              label: "Google Gemini",
              model: "gemini-2.5-flash",
              configured: Boolean(globalConfig?.hasGeminiApiKey),
            },
          ];
          const ordered = [
            ...draftProviderChain
              .map((id) => catalog.find((p) => p.id === id))
              .filter((p): p is NonNullable<typeof p> => Boolean(p)),
            ...catalog.filter((p) => !draftProviderChain.includes(p.id)),
          ];
          return ordered.map((provider) => {
            const chainIdx = draftProviderChain.indexOf(provider.id);
            const isEnabled = chainIdx >= 0;
            const isConfigured =
              provider.id === "openai"
                ? !clearOpenaiKey &&
                  (provider.configured ||
                    draftOpenaiKey.trim().length > 0)
                : provider.id === "gemini"
                  ? provider.configured ||
                    draftGeminiKey.trim().length > 0
                  : provider.configured;
            return (
              <div
                key={provider.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl bg-surface border border-subtle text-xs"
              >
                <label className="inline-flex items-center gap-2.5 cursor-pointer select-none min-w-0">
                  <input
                    type="checkbox"
                    checked={isEnabled}
                    disabled={
                      isEnabled && draftProviderChain.length <= 1
                    }
                    onChange={() => toggleProviderInChain(provider.id)}
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span className="font-semibold text-primary">
                    {isEnabled ? `${chainIdx + 1}. ` : ""}
                    {provider.label}
                  </span>
                  <span className="font-mono text-[11px] text-secondary truncate">
                    ({provider.model})
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                      isConfigured
                        ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                        : "bg-amber-50 border-amber-200 text-amber-800"
                    }`}
                  >
                    {isConfigured ? "Đã cấu hình" : "Chưa có khóa"}
                  </span>
                </label>

                {isEnabled && (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={chainIdx === 0}
                      onClick={() =>
                        moveProviderInChain(provider.id, -1)
                      }
                      className="px-2 py-1 rounded-lg border border-subtle bg-canvas hover:bg-surface text-[11px] font-semibold text-secondary hover:text-primary disabled:opacity-40"
                    >
                      Lên
                    </button>
                    <button
                      type="button"
                      disabled={
                        chainIdx === draftProviderChain.length - 1
                      }
                      onClick={() =>
                        moveProviderInChain(provider.id, 1)
                      }
                      className="px-2 py-1 rounded-lg border border-subtle bg-canvas hover:bg-surface text-[11px] font-semibold text-secondary hover:text-primary disabled:opacity-40"
                    >
                      Xuống
                    </button>
                  </div>
                )}
              </div>
            );
          });
        })()}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
        <div className="space-y-1">
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="shared-openai-key"
              className="block text-xs font-semibold text-primary"
            >
              Khóa API OpenAI (dự phòng dịch thuật)
            </label>
            {globalConfig?.hasOpenaiApiKey && !clearOpenaiKey && (
              <button
                type="button"
                onClick={() => {
                  setClearOpenaiKey(true);
                  setDraftOpenaiKey("");
                }}
                className="text-[11px] font-semibold text-red-600 hover:underline"
              >
                Xóa khóa đã lưu
              </button>
            )}
            {clearOpenaiKey && (
              <button
                type="button"
                onClick={() => setClearOpenaiKey(false)}
                className="text-[11px] font-semibold text-secondary hover:underline"
              >
                Hoàn tác
              </button>
            )}
          </div>
          <input
            id="shared-openai-key"
            type="password"
            maxLength={512}
            disabled={clearOpenaiKey}
            value={draftOpenaiKey}
            onChange={(e) => setDraftOpenaiKey(e.target.value)}
            placeholder={
              clearOpenaiKey
                ? "Sẽ xóa khóa OpenAI khi nhấn Lưu"
                : globalConfig?.hasOpenaiApiKey
                  ? "Đã cấu hình (nhập mới để thay đổi)"
                  : "sk-..."
            }
            className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-60"
          />
        </div>

        {draftTtsProvider !== "gemini_tts" && (
          <div className="space-y-1">
            <label
              htmlFor="shared-gemini-key-fallback"
              className="block text-xs font-semibold text-primary"
            >
              Khóa API Gemini (dùng chung dịch thuật &amp; TTS)
            </label>
            <input
              id="shared-gemini-key-fallback"
              type="password"
              maxLength={512}
              value={draftGeminiKey}
              onChange={(e) => setDraftGeminiKey(e.target.value)}
              placeholder={
                globalConfig?.hasGeminiApiKey
                  ? "Đã cấu hình (nhập mới để thay đổi)"
                  : "Dán khóa API từ Google AI Studio"
              }
              className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            />
          </div>
        )}
      </div>
    </div>
  );
}
