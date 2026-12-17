import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { requestAuthorizedJson } from "../../../services/httpClient.ts";

type Provider = "faster_whisper" | "groq" | "hardsub_ocr" | "hybrid_ocr";
type Settings = { provider: Provider; groqAvailable: boolean; ocrAvailable?: boolean };
const path = "/api/v1/auth/me/asr";

export function AsrSettingsField() {
  const { getAccessToken, showToast } = useAuth();
  const [settings, setSettings] = React.useState<Settings | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [loadFailed, setLoadFailed] = React.useState(false);
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoadFailed(false);
      try {
        const token = await getAccessToken();
        if (!token) throw new Error();
        const result = await requestAuthorizedJson<Settings>(path, token, { signal: controller.signal });
        if (!controller.signal.aborted) setSettings(result);
      } catch {
        if (!controller.signal.aborted) setLoadFailed(true);
      }
    }
    void load();
    return () => controller.abort();
  }, [getAccessToken, attempt]);

  async function save(provider: Provider) {
    setSaving(true);
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      setSettings(await requestAuthorizedJson<Settings>(path, token, {
        method: "PUT",
        body: JSON.stringify({ provider }),
      }));
      showToast("Đã lưu lựa chọn cho các tác vụ mới.", "success");
    } catch {
      showToast("Không thể lưu lựa chọn nhận dạng giọng nói. Vui lòng thử lại.", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-surface border border-subtle rounded-2xl p-5 sm:p-6 shadow-card space-y-2">
      <label htmlFor="settings-asr" className="block text-sm font-bold text-primary">Nhận dạng giọng nói</label>
      <select
        id="settings-asr"
        value={settings?.provider ?? ""}
        disabled={!settings || saving}
        onChange={(event) => void save(event.target.value as Provider)}
        className="w-full sm:max-w-sm min-h-11 px-3 rounded-xl bg-canvas border border-subtle text-sm text-primary focus:ring-2 focus:ring-accent disabled:opacity-60"
      >
        {!settings && <option value="">{loadFailed ? "Chưa tải được cài đặt" : "Đang tải…"}</option>}
        <option value="hardsub_ocr" disabled={settings?.ocrAvailable === false}>
          Đọc phụ đề sẵn trên hình — OCR (Mặc định)
        </option>
        <option value="hybrid_ocr" disabled={settings?.ocrAvailable === false}>
          Kết hợp đọc chữ trên hình và giọng nói (tự bù đoạn không có chữ)
        </option>
        <option value="faster_whisper">faster-whisper (xử lý trên máy chủ)</option>
        <option value="groq" disabled={!settings?.groqAvailable}>Groq API (gửi âm thanh đến Groq)</option>
      </select>
      {settings && !settings.groqAvailable && <p className="text-xs text-secondary">Groq chưa được cấu hình.</p>}
      {settings && settings.ocrAvailable === false && (
        <p className="text-xs text-secondary">Tính năng đọc phụ đề trên hình chưa được cài đặt trên máy chủ này.</p>
      )}
      {loadFailed && (
        <button type="button" className="text-sm text-accent underline" onClick={() => setAttempt(attempt + 1)}>
          Thử tải lại
        </button>
      )}
    </section>
  );
}
