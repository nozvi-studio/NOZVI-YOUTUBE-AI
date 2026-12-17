import type { MarketsWorkspaceViewModel } from "./types.ts";

type OmnivoiceConnectionFieldsProps = Pick<MarketsWorkspaceViewModel, "globalConfig" | "draftOmnivoiceUrl" | "setDraftOmnivoiceUrl" | "draftOmnivoiceKey" | "setDraftOmnivoiceKey" | "ttsHealth" | "isCheckingTts" | "handleCheckTts">;

export function OmnivoiceConnectionFields({
  globalConfig,
  draftOmnivoiceUrl,
  setDraftOmnivoiceUrl,
  draftOmnivoiceKey,
  setDraftOmnivoiceKey,
  ttsHealth,
  isCheckingTts,
  handleCheckTts,
}: OmnivoiceConnectionFieldsProps) {
  return (
    <div className="p-3.5 rounded-xl bg-canvas border border-subtle space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold text-primary">
          Kết nối máy chủ OmniVoice (GPU)
        </p>
        <button
          type="button"
          disabled={isCheckingTts}
          onClick={() => void handleCheckTts()}
          className="px-3 py-1.5 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary transition-colors disabled:opacity-50"
        >
          {isCheckingTts
            ? "Đang kiểm tra..."
            : "Kiểm tra kết nối"}
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label
            htmlFor="shared-omnivoice-url"
            className="block text-xs font-semibold text-primary"
          >
            URL máy chủ OmniVoice
          </label>
          <input
            id="shared-omnivoice-url"
            type="url"
            maxLength={512}
            value={draftOmnivoiceUrl}
            onChange={(e) => setDraftOmnivoiceUrl(e.target.value)}
            placeholder="VD: https://your-gpu-host:8880"
            className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>
        <div className="space-y-1">
          <label
            htmlFor="shared-omnivoice-key"
            className="block text-xs font-semibold text-primary"
          >
            Khóa truy cập (tùy chọn)
          </label>
          <input
            id="shared-omnivoice-key"
            type="password"
            maxLength={512}
            value={draftOmnivoiceKey}
            onChange={(e) => setDraftOmnivoiceKey(e.target.value)}
            placeholder={
              globalConfig?.hasOmnivoiceApiKey
                ? "Đã cấu hình (nhập mới để thay đổi)"
                : "Để trống nếu máy chủ không yêu cầu khóa"
            }
            className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>
      </div>

      {ttsHealth && (
        <p
          role="status"
          className={`text-xs font-medium ${
            ttsHealth.ok ? "text-emerald-700" : "text-red-700"
          }`}
        >
          {ttsHealth.message}
          {ttsHealth.device
            ? ` (${ttsHealth.device})`
            : ""}
        </p>
      )}
    </div>
  );
}
