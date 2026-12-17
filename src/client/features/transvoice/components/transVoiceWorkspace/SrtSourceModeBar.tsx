import React from "react";
import { useAuth } from "../../../../contexts/AuthContext.tsx";
import { requestAuthorizedJson } from "../../../../services/httpClient.ts";

type SrtModeProvider = "faster_whisper" | "groq" | "hardsub_ocr" | "hybrid_ocr";

interface AsrSettingsResponse {
  provider: SrtModeProvider;
  groqAvailable: boolean;
  ocrAvailable?: boolean;
}

const ASR_SETTINGS_PATH = "/api/v1/auth/me/asr";

interface ModeOption {
  value: SrtModeProvider;
  label: string;
  description: string;
  disabled?: boolean;
}

export function SrtSourceModeBar() {
  const { getAccessToken, showToast } = useAuth();
  const [settings, setSettings] = React.useState<AsrSettingsResponse | null>(null);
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
        const result = await requestAuthorizedJson<AsrSettingsResponse>(
          ASR_SETTINGS_PATH,
          token,
          { signal: controller.signal }
        );
        if (!controller.signal.aborted) {
          setSettings(result);
        }
      } catch {
        if (!controller.signal.aborted) {
          setLoadFailed(true);
        }
      }
    }
    void load();
    return () => controller.abort();
  }, [getAccessToken, attempt]);

  async function handleSelect(provider: SrtModeProvider) {
    if (!settings || saving || settings.provider === provider) return;
    setSaving(true);
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      const updated = await requestAuthorizedJson<AsrSettingsResponse>(
        ASR_SETTINGS_PATH,
        token,
        {
          method: "PUT",
          body: JSON.stringify({ provider }),
        }
      );
      setSettings(updated);
      showToast("Đã cập nhật chế độ tách phụ đề cho các video mới.", "success");
    } catch {
      showToast("Không thể lưu chế độ tách phụ đề. Vui lòng thử lại.", "error");
    } finally {
      setSaving(false);
    }
  }

  const ocrDisabled = settings?.ocrAvailable === false;
  const options: ModeOption[] = [
    {
      value: "hardsub_ocr",
      label: "OCR (Chữ trên hình)",
      description: ocrDisabled
        ? "Máy chủ chưa cài công cụ đọc chữ trên hình"
        : "Đọc trực tiếp phụ đề chữ cứng trên video (Mặc định)",
      disabled: ocrDisabled,
    },
    {
      value: "hybrid_ocr",
      label: "Kết hợp (OCR + ASR)",
      description: ocrDisabled
        ? "Máy chủ chưa cài công cụ đọc chữ trên hình"
        : "Ưu tiên đọc chữ trên hình, tự bù bằng giọng nói khi thiếu chữ",
      disabled: ocrDisabled,
    },
    {
      value: "faster_whisper",
      label: "ASR (Giọng nói)",
      description: "Nghe lời thoại để tạo phụ đề",
    },
    ...(settings?.groqAvailable
      ? [
          {
            value: "groq" as const,
            label: "ASR (Groq)",
            description: "Nhận dạng giọng nói qua Groq",
          },
        ]
      : []),
  ];

  const activeOption = options.find((opt) => opt.value === settings?.provider);

  return (
    <div className="bg-surface border border-subtle rounded-2xl px-4 py-3 shadow-card flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold text-primary">Chế độ tách phụ đề (SRT)</span>
          {saving && <span className="text-[11px] text-secondary">Đang lưu...</span>}
        </div>
        <p className="text-[11px] text-secondary mt-0.5">
          {loadFailed
            ? "Không tải được cấu hình tách phụ đề."
            : activeOption
              ? activeOption.description
              : "Đang tải cấu hình..."}
        </p>
      </div>

      {loadFailed ? (
        <button
          type="button"
          onClick={() => setAttempt((n) => n + 1)}
          className="text-xs font-semibold text-accent hover:underline self-start sm:self-center"
        >
          Thử tải lại
        </button>
      ) : (
        <div
          role="group"
          aria-label="Chọn chế độ tách phụ đề"
          className="inline-flex flex-wrap items-center gap-1 bg-canvas border border-subtle rounded-xl p-1"
        >
          {options.map((opt) => {
            const isSelected = settings?.provider === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                disabled={!settings || saving || opt.disabled}
                title={opt.description}
                onClick={() => void handleSelect(opt.value)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                  isSelected
                    ? "bg-accent text-white shadow-sm"
                    : "text-secondary hover:text-primary hover:bg-surface"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
