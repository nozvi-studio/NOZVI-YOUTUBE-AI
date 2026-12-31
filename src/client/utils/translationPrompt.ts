export const TTS_PROVIDER_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "omnivoice", label: "OmniVoice (Clone giọng mẫu)" },
  { value: "vina_tts", label: "vina-tts (Giọng có sẵn)" },
  { value: "gemini_tts", label: "Gemini TTS (API Key)" },
  { value: "elevenlabs", label: "ElevenLabs" },
  { value: "google_tts", label: "Google Cloud TTS" },
  { value: "azure_tts", label: "Azure Speech" },
  { value: "openai_tts", label: "OpenAI TTS" },
  { value: "custom", label: "Nhà cung cấp tùy chỉnh" },
];

export const GEMINI_TTS_MODEL_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "gemini-2.5-flash-preview-tts", label: "gemini-2.5-flash-preview-tts (Nhanh)" },
  { value: "gemini-2.5-pro-preview-tts", label: "gemini-2.5-pro-preview-tts (Chất lượng cao)" },
];

export const GEMINI_VOICE_PRESETS = {
  male: ["Puck", "Charon", "Fenrir", "Orus", "Enceladus"],
  female: ["Kore", "Zephyr", "Aoede", "Leda", "Despina"],
} as const;

export function getTtsProviderLabel(provider: string | undefined | null): string {
  const clean = (provider || "").trim();
  if (!clean) return "Chưa cấu hình";
  const found = TTS_PROVIDER_OPTIONS.find((item) => item.value === clean);
  return found ? found.label : clean;
}

const BUDGET_TABLE_DURATIONS = [1, 2, 3, 5, 8] as const;

export function formatCharsPerSecond(charsPerSecond: number): string {
  const num = Number(charsPerSecond);
  if (!Number.isFinite(num) || num <= 0) return "15";
  if (Number.isInteger(num)) return String(num);
  return num.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

export function buildBudgetTable(charsPerSecond: number): string {
  const rate = Number.isFinite(charsPerSecond) && charsPerSecond > 0 ? charsPerSecond : 15;
  const lines = ["Bảng tham chiếu nhanh ngân sách độ dài:"];
  for (const seconds of BUDGET_TABLE_DURATIONS) {
    const maxChars = Math.max(1, Math.round(rate * seconds));
    lines.push(`- ${seconds} giây: tối đa ${maxChars} ký tự`);
  }
  return lines.join("\n");
}

export function renderMarketTranslationPrompt(
  template: string,
  params: {
    targetLanguage: string;
    charsPerSecond: number;
    langNotes?: string;
  }
): string {
  const replacements: Record<string, string> = {
    lang: (params.targetLanguage || "").trim() || "{lang}",
    K: formatCharsPerSecond(params.charsPerSecond),
    budget_table: buildBudgetTable(params.charsPerSecond),
    lang_notes: (params.langNotes || "").trim(),
  };

  return (template || "")
    .replace(/\{(lang|K|budget_table|lang_notes)\}/g, (_, key: string) => {
      return replacements[key] ?? `{${key}}`;
    })
    .trim();
}
