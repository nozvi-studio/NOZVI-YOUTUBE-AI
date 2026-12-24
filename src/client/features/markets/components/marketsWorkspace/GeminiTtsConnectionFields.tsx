import { GEMINI_TTS_MODEL_OPTIONS } from "../../../../utils/translationPrompt.ts";
import type { MarketsWorkspaceViewModel } from "./types.ts";

type GeminiTtsConnectionFieldsProps = Pick<MarketsWorkspaceViewModel, "draftGeminiModel" | "setDraftGeminiModel" | "ttsHealth" | "isCheckingTts" | "handleCheckTts">;

export function GeminiTtsConnectionFields({
  draftGeminiModel,
  setDraftGeminiModel,
  ttsHealth,
  isCheckingTts,
  handleCheckTts,
}: GeminiTtsConnectionFieldsProps) {
  return (
    <div className="p-3.5 rounded-xl bg-canvas border border-subtle space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold text-primary">
          Kết nối Gemini TTS
        </p>
        <button
          type="button"
          disabled={isCheckingTts}
          onClick={() => void handleCheckTts()}
          className="px-3 py-1.5 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary transition-colors disabled:opacity-50"
        >
          {isCheckingTts ? "Đang kiểm tra..." : "Kiểm tra kết nối"}
        </button>
      </div>

      <div className="space-y-1">
        <label
          htmlFor="shared-gemini-model"
          className="block text-xs font-semibold text-primary"
        >
          Mô hình giọng đọc
        </label>
        <select
          id="shared-gemini-model"
          value={draftGeminiModel}
          onChange={(e) => setDraftGeminiModel(e.target.value)}
          className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
        >
          {GEMINI_TTS_MODEL_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      {ttsHealth && (
        <p
          role="status"
          className={`text-xs font-medium ${
            ttsHealth.ok ? "text-emerald-700" : "text-red-700"
          }`}
        >
          {ttsHealth.message}
        </p>
      )}
    </div>
  );
}
