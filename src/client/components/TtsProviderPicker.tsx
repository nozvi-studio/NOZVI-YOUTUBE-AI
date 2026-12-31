import React from "react";
import { useAuth } from "../contexts/AuthContext.tsx";
import { ApiHttpError } from "../services/httpClient.ts";
import { saveTtsProviderChoice } from "../services/marketApi.ts";
import type { TtsProviderChoice } from "../types/market.ts";
import { getTtsProviderLabel } from "../utils/translationPrompt.ts";
import { canSaveProvider } from "../utils/ttsProvider.ts";
import { BTN_PRIMARY, BTN_SECONDARY } from "./ui/uiTokens.ts";

interface TtsProviderPickerProps {
  choice: TtsProviderChoice | null;
  loadFailed: boolean;
  onRetry: () => void;
  onSaved: (choice: TtsProviderChoice) => void;
}

export function TtsProviderPicker({
  choice,
  loadFailed,
  onRetry,
  onSaved,
}: TtsProviderPickerProps) {
  const { getAccessToken, showToast } = useAuth();
  const [picked, setPicked] = React.useState<string | null>(null);
  const [isSaving, setIsSaving] = React.useState(false);
  const selected = picked ?? choice?.provider ?? "";

  async function save() {
    setIsSaving(true);
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      const saved = await saveTtsProviderChoice(token, selected);
      setPicked(null);
      onSaved(saved);
      showToast("Đã lưu nhà cung cấp giọng đọc cho máy này.", "success");
    } catch (err) {
      showToast(
        err instanceof ApiHttpError
          ? err.detail
          : "Chưa lưu được nhà cung cấp giọng đọc. Hãy thử lại.",
        "error"
      );
    } finally {
      setIsSaving(false);
    }
  }

  if (loadFailed && !choice) {
    return (
      <div className="flex items-center gap-3 text-xs text-secondary">
        <span>Chưa tải được nhà cung cấp giọng đọc.</span>
        <button type="button" onClick={onRetry} className={BTN_SECONDARY}>
          Thử lại
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        aria-label="Nhà cung cấp giọng đọc"
        value={selected}
        disabled={!choice || isSaving}
        onChange={(e) => setPicked(e.target.value)}
        className="h-8 px-2.5 rounded-lg bg-surface border border-subtle text-xs text-primary focus:border-accent focus:outline-none disabled:opacity-60"
      >
        {!choice && <option value="">Đang tải...</option>}
        {choice?.options.map((item) => (
          <option
            key={item.id}
            value={item.id}
            disabled={!item.ready && item.id !== choice.provider}
          >
            {getTtsProviderLabel(item.id)}
            {item.ready ? "" : " - chưa chạy trên máy này"}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={() => void save()}
        disabled={isSaving || !canSaveProvider(choice, selected)}
        className={BTN_PRIMARY}
      >
        {isSaving ? "Đang lưu..." : "Lưu"}
      </button>
    </div>
  );
}
