import { useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  applyMarketVoiceCatalogPreset,
  deleteMarketVoiceSample,
  fetchMarketVoiceSampleUrl,
  fetchVoiceCatalog,
  fetchVoiceCatalogPreviewUrl,
  MarketHttpError,
  updateMarket,
  uploadMarketVoiceSample,
  type VoiceCatalogItem,
  type VoiceCatalogLanguage,
} from "../../../services/marketApi.ts";
import type { Market } from "../../../types/market.ts";

interface VoiceSampleEditorProps {
  market: Market;
  onUpdated: (market: Market) => void;
  compact?: boolean;
  variant?: "default" | "climax";
}

type Gender = "male" | "female";

const STYLE_LABELS_VI: Record<string, string> = {
  calm: "Trầm ổn",
  angry: "Mạnh mẽ",
  happy: "Vui tươi",
  hurt: "Cảm xúc",
};

export function VoiceSampleEditor({
  market,
  onUpdated,
  compact = false,
  variant = "default",
}: VoiceSampleEditorProps) {
  const isClimax = variant === "climax";
  const initialMaleText = isClimax
    ? market.ttsClimaxConfig?.refText?.male || ""
    : market.ttsRefTextMale || "";
  const initialFemaleText = isClimax
    ? market.ttsClimaxConfig?.refText?.female || ""
    : market.ttsRefTextFemale || "";
  const { getAccessToken } = useAuth();
  const [refTextMale, setRefTextMale] = useState(initialMaleText);
  const [refTextFemale, setRefTextFemale] = useState(initialFemaleText);
  const [busyGender, setBusyGender] = useState<Gender | null>(null);
  const [savingText, setSavingText] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [preview, setPreview] = useState<{
    gender: Gender;
    url: string;
  } | null>(null);
  const [catalogLanguages, setCatalogLanguages] = useState<VoiceCatalogLanguage[]>([]);
  const [catalogVoices, setCatalogVoices] = useState<VoiceCatalogItem[]>([]);
  const [selectedLang, setSelectedLang] = useState("");
  const [selectedPreset, setSelectedPreset] = useState<Record<Gender, string>>({
    male: "",
    female: "",
  });

  useEffect(() => {
    setRefTextMale(initialMaleText);
    setRefTextFemale(initialFemaleText);
  }, [market.id, initialMaleText, initialFemaleText]);

  useEffect(() => {
    if (isClimax) return;
    let active = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token || !active) return;
        const data = await fetchVoiceCatalog(token, {
          marketCode: market.code,
          targetLanguage: market.targetLanguage,
        });
        if (!active) return;
        setCatalogLanguages(data.languages);
        setCatalogVoices(data.voices);
        const initialLang = data.resolvedLang || data.languages[0]?.code || "";
        setSelectedLang(initialLang);
      } catch {
        // Catalog is optional; keep manual upload available
      }
    })();
    return () => {
      active = false;
    };
  }, [getAccessToken, market.id, market.code, market.targetLanguage]);

  const voicesForLang = useMemo(() => {
    const filtered = selectedLang
      ? catalogVoices.filter((v) => v.lang === selectedLang)
      : catalogVoices;
    return {
      male: filtered.filter((v) => v.gender === "male"),
      female: filtered.filter((v) => v.gender === "female"),
    };
  }, [catalogVoices, selectedLang]);

  useEffect(() => {
    setSelectedPreset({
      male:
        voicesForLang.male.find((v) => v.recommended)?.voiceId ||
        voicesForLang.male[0]?.voiceId ||
        "",
      female:
        voicesForLang.female.find((v) => v.recommended)?.voiceId ||
        voicesForLang.female[0]?.voiceId ||
        "",
    });
  }, [voicesForLang]);

  useEffect(() => {
    return () => {
      if (preview?.url) URL.revokeObjectURL(preview.url);
    };
  }, [preview]);

  const handlePreviewCatalog = async (gender: Gender) => {
    const voiceId = selectedPreset[gender];
    if (!selectedLang || !voiceId) return;
    setBusyGender(gender);
    setErrorMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const url = await fetchVoiceCatalogPreviewUrl(token, selectedLang, voiceId);
      setPreview((prev) => {
        if (prev?.url) URL.revokeObjectURL(prev.url);
        return { gender, url };
      });
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể nghe thử giọng mẫu.");
      }
    } finally {
      setBusyGender(null);
    }
  };

  const handleApplyCatalogPreset = async (gender: Gender) => {
    const voiceId = selectedPreset[gender];
    if (!selectedLang || !voiceId) return;
    setBusyGender(gender);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const updated = await applyMarketVoiceCatalogPreset(
        token,
        market.id,
        gender,
        { lang: selectedLang, voiceId, syncCps: true }
      );
      onUpdated(updated);
      if (preview?.gender === gender) {
        URL.revokeObjectURL(preview.url);
        setPreview(null);
      }
      setStatusMessage(
        gender === "male"
          ? "Đã áp dụng giọng mẫu nam từ thư viện."
          : "Đã áp dụng giọng mẫu nữ từ thư viện."
      );
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể áp dụng giọng mẫu từ thư viện.");
      }
    } finally {
      setBusyGender(null);
    }
  };

  const handleUpload = async (gender: Gender, file: File | undefined) => {
    if (!file) return;
    setBusyGender(gender);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const refText = gender === "male" ? refTextMale : refTextFemale;
      const updated = await uploadMarketVoiceSample(
        token,
        market.id,
        gender,
        file,
        refText,
        isClimax ? "climax" : undefined
      );
      onUpdated(updated);
      if (preview?.gender === gender) {
        URL.revokeObjectURL(preview.url);
        setPreview(null);
      }
      setStatusMessage(
        gender === "male"
          ? "Đã tải lên file giọng mẫu nam."
          : "Đã tải lên file giọng mẫu nữ."
      );
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể tải lên file giọng mẫu.");
      }
    } finally {
      setBusyGender(null);
    }
  };

  const handlePlay = async (gender: Gender) => {
    setBusyGender(gender);
    setErrorMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const url = await fetchMarketVoiceSampleUrl(
        token,
        market.id,
        gender,
        isClimax ? "climax" : undefined
      );
      setPreview((prev) => {
        if (prev?.url) URL.revokeObjectURL(prev.url);
        return { gender, url };
      });
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể phát file giọng mẫu.");
      }
    } finally {
      setBusyGender(null);
    }
  };

  const handleDelete = async (gender: Gender) => {
    setBusyGender(gender);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const updated = await deleteMarketVoiceSample(
        token,
        market.id,
        gender,
        isClimax ? "climax" : undefined
      );
      onUpdated(updated);
      if (preview?.gender === gender) {
        URL.revokeObjectURL(preview.url);
        setPreview(null);
      }
      setStatusMessage(
        gender === "male"
          ? "Đã xóa file giọng mẫu nam."
          : "Đã xóa file giọng mẫu nữ."
      );
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể xóa file giọng mẫu.");
      }
    } finally {
      setBusyGender(null);
    }
  };

  const isTextDirty =
    refTextMale.trim() !== initialMaleText.trim() ||
    refTextFemale.trim() !== initialFemaleText.trim();

  const handleSaveRefTexts = async () => {
    setSavingText(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setErrorMessage("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const updated = await updateMarket(
        token,
        market.id,
        isClimax
          ? {
              ttsClimaxConfig: {
                refText: {
                  male: refTextMale.trim(),
                  female: refTextFemale.trim(),
                },
              },
            }
          : {
              ttsRefTextMale: refTextMale.trim(),
              ttsRefTextFemale: refTextFemale.trim(),
            }
      );
      onUpdated(updated);
      setStatusMessage("Đã lưu lời thoại mẫu cho giọng đọc.");
    } catch (err) {
      if (err instanceof MarketHttpError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Không thể lưu lời thoại mẫu.");
      }
    } finally {
      setSavingText(false);
    }
  };

  const slots: Array<{
    gender: Gender;
    title: string;
    hasAudio: boolean;
    refText: string;
    setRefText: (val: string) => void;
  }> = [
    {
      gender: "male",
      title: isClimax ? "Giọng cao trào Nam" : "Giọng mẫu Nam",
      hasAudio: Boolean(
        isClimax
          ? market.ttsClimaxConfig?.refAudio?.male
          : market.ttsRefAudioMale
      ),
      refText: refTextMale,
      setRefText: setRefTextMale,
    },
    {
      gender: "female",
      title: isClimax ? "Giọng cao trào Nữ" : "Giọng mẫu Nữ",
      hasAudio: Boolean(
        isClimax
          ? market.ttsClimaxConfig?.refAudio?.female
          : market.ttsRefAudioFemale
      ),
      refText: refTextFemale,
      setRefText: setRefTextFemale,
    },
  ];

  return (
    <div className="space-y-3">
      {!isClimax && catalogLanguages.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-medium text-secondary">
            Thư viện giọng mẫu có sẵn
          </span>
          <select
            aria-label="Ngôn ngữ thư viện giọng mẫu"
            value={selectedLang}
            onChange={(e) => setSelectedLang(e.target.value)}
            className="px-2.5 py-1 rounded-lg bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          >
            {catalogLanguages.map((item) => (
              <option key={item.code} value={item.code}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      )}

      <div
        className={`grid grid-cols-1 ${
          compact ? "gap-2.5" : "sm:grid-cols-2 gap-3"
        }`}
      >
        {slots.map((slot) => {
          const isBusy = busyGender === slot.gender;
          const inputId = `voice-sample-${market.id}-${slot.gender}`;
          const presetOptions = voicesForLang[slot.gender];
          const chosenPresetId = selectedPreset[slot.gender];
          return (
            <div
              key={slot.gender}
              className="p-3 rounded-xl bg-canvas border border-subtle space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-primary">
                  {slot.title}
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                    slot.hasAudio
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-slate-100 text-slate-600 border-slate-200"
                  }`}
                >
                  {slot.hasAudio ? "Đã có giọng mẫu" : "Dùng giọng mặc định"}
                </span>
              </div>

              {presetOptions.length > 0 && (
                <div className="space-y-1.5">
                  <select
                    aria-label={`Chọn ${slot.title.toLowerCase()} từ thư viện`}
                    value={chosenPresetId}
                    disabled={isBusy}
                    onChange={(e) =>
                      setSelectedPreset((prev) => ({
                        ...prev,
                        [slot.gender]: e.target.value,
                      }))
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  >
                    {presetOptions.map((item) => {
                      const styleText = STYLE_LABELS_VI[item.style] || "";
                      const cpsText =
                        item.cps !== null ? `${item.cps} ký tự/giây` : "";
                      const details = [styleText, cpsText]
                        .filter(Boolean)
                        .join(" · ");
                      return (
                        <option key={item.voiceId} value={item.voiceId}>
                          {item.label}
                          {details ? ` (${details})` : ""}
                          {item.recommended ? " - Khuyên dùng" : ""}
                        </option>
                      );
                    })}
                  </select>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={isBusy || !chosenPresetId}
                      onClick={() => void handleApplyCatalogPreset(slot.gender)}
                      className="px-2.5 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-semibold transition-colors disabled:opacity-50"
                    >
                      Áp dụng giọng này
                    </button>
                    <button
                      type="button"
                      disabled={isBusy || !chosenPresetId}
                      onClick={() => void handlePreviewCatalog(slot.gender)}
                      className="px-2.5 py-1 rounded-lg border border-subtle bg-surface hover:bg-canvas text-[11px] font-semibold text-primary transition-colors disabled:opacity-50"
                    >
                      Nghe mẫu thư viện
                    </button>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <label
                  htmlFor={inputId}
                  className="inline-flex items-center px-2.5 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-[11px] font-semibold cursor-pointer transition-colors"
                >
                  {isBusy
                    ? "Đang xử lý..."
                    : slot.hasAudio
                    ? "Thay file mẫu"
                    : "Tải file giọng mẫu"}
                </label>
                <input
                  id={inputId}
                  type="file"
                  accept="audio/*,.wav,.mp3,.m4a,.ogg,.flac"
                  disabled={isBusy}
                  onChange={(e) => {
                    const selected = e.target.files?.[0];
                    e.target.value = "";
                    void handleUpload(slot.gender, selected);
                  }}
                  className="hidden"
                />
                {slot.hasAudio && (
                  <>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handlePlay(slot.gender)}
                      className="px-2.5 py-1.5 rounded-lg border border-subtle bg-surface hover:bg-canvas text-[11px] font-semibold text-primary transition-colors disabled:opacity-50"
                    >
                      Nghe thử
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleDelete(slot.gender)}
                      className="px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-[11px] font-semibold text-red-700 transition-colors disabled:opacity-50"
                    >
                      Xóa
                    </button>
                  </>
                )}
              </div>

              {preview?.gender === slot.gender && (
                <audio
                  controls
                  autoPlay
                  src={preview.url}
                  className="w-full h-8"
                />
              )}

              <div className="space-y-1">
                <label className="block text-[11px] text-secondary">
                  Lời thoại mẫu (tùy chọn)
                </label>
                <input
                  type="text"
                  maxLength={2000}
                  value={slot.refText}
                  onChange={(e) => slot.setRefText(e.target.value)}
                  placeholder="Để trống nếu muốn hệ thống tự nhận diện..."
                  className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                />
              </div>
            </div>
          );
        })}
      </div>

      {isTextDirty && (
        <div className="flex items-center justify-end text-[11px]">
          <button
            type="button"
            disabled={savingText}
            onClick={() => void handleSaveRefTexts()}
            className="px-3 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white font-semibold transition-colors disabled:opacity-50"
          >
            {savingText ? "Đang lưu..." : "Lưu lời thoại mẫu"}
          </button>
        </div>
      )}

      {statusMessage && (
        <p role="status" className="text-xs font-medium text-emerald-700">
          {statusMessage}
        </p>
      )}
      {errorMessage && (
        <p role="alert" className="text-xs font-medium text-red-700">
          {errorMessage}
        </p>
      )}
    </div>
  );
}
