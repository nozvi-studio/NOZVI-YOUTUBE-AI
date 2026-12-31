import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  fetchVinaVoicePreviewUrl,
  listVinaVoices,
  MarketHttpError,
} from "../../../services/marketApi.ts";
import type { VinaVoice } from "../../../types/market.ts";
import { BTN_SECONDARY } from "../../../components/ui/uiTokens.ts";

type Gender = VinaVoice["gender"];

interface VinaVoicePickerProps {
  idPrefix: string;
  language: string;
  voices: Record<Gender, string>;
  onChange: (gender: Gender, voiceId: string) => void;
}

const SLOTS: Array<{ gender: Gender; label: string; fallback: string }> = [
  { gender: "female", label: "Giọng nữ", fallback: "F1" },
  { gender: "male", label: "Giọng nam", fallback: "M1" },
];

export function VinaVoicePicker({
  idPrefix,
  language,
  voices,
  onChange,
}: VinaVoicePickerProps) {
  const { getAccessToken } = useAuth();
  const [list, setList] = React.useState<VinaVoice[]>([]);
  const [loadingGender, setLoadingGender] = React.useState<Gender | null>(null);
  const [error, setError] = React.useState("");
  const [preview, setPreview] = React.useState<{
    gender: Gender;
    url: string;
  } | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token) throw new Error();
        const items = await listVinaVoices(token);
        if (!cancelled) setList(items);
      } catch {
        if (!cancelled) setError("Chưa tải được danh sách giọng.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [getAccessToken]);

  React.useEffect(() => {
    if (!preview) return;
    return () => URL.revokeObjectURL(preview.url);
  }, [preview]);

  async function listen(gender: Gender, voiceId: string) {
    setLoadingGender(gender);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      const url = await fetchVinaVoicePreviewUrl(token, language, voiceId);
      setPreview({ gender, url });
    } catch (err) {
      setError(
        err instanceof MarketHttpError ? err.detail : "Không thể nghe thử giọng này."
      );
    } finally {
      setLoadingGender(null);
    }
  }

  return (
    <div className="space-y-2 pt-2 border-t border-subtle">
      <p className="text-xs font-semibold text-primary">Giọng vina-tts</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {SLOTS.map(({ gender, label, fallback }) => {
          const voiceId = voices[gender] || fallback;
          return (
            <div key={gender} className="space-y-1.5">
              <label
                htmlFor={`${idPrefix}-vina-${gender}`}
                className="block text-xs font-semibold text-secondary"
              >
                {label}
              </label>
              <div className="flex items-center gap-2">
                <select
                  id={`${idPrefix}-vina-${gender}`}
                  value={voiceId}
                  onChange={(e) => {
                    setPreview(null);
                    onChange(gender, e.target.value);
                  }}
                  className="h-8 flex-1 min-w-0 px-2.5 rounded-lg bg-surface border border-subtle text-xs text-primary focus:border-accent focus:outline-none"
                >
                  {list
                    .filter((voice) => voice.gender === gender)
                    .map((voice) => (
                      <option key={voice.voiceId} value={voice.voiceId}>
                        {voice.label}
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  disabled={loadingGender !== null || list.length === 0}
                  onClick={() => void listen(gender, voiceId)}
                  className={BTN_SECONDARY}
                >
                  {loadingGender === gender ? "Đang tải..." : "Nghe thử"}
                </button>
              </div>
              {preview?.gender === gender && (
                <audio
                  key={preview.url}
                  src={preview.url}
                  controls
                  autoPlay
                  className="w-full h-8"
                />
              )}
            </div>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-xs text-rose-700">
          {error}
        </p>
      )}
    </div>
  );
}
