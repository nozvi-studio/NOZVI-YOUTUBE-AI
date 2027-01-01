import type {
  CreateMarketPayload,
  DailyApiUsageResponse,
  Market,
  MarketGlobalConfig,
  UpdateMarketPayload,
  UpdateMarketTtsClimaxConfigPayload,
} from "../../../../types/market.ts";
import {
  formatCharsPerSecond,
  getTtsProviderLabel,
} from "../../../../utils/translationPrompt.ts";

export interface MarketFormState {
  code: string;
  name: string;
  targetLanguage: string;
  charsPerSecond: string;
  langNotes: string;
  ttsVoiceMale: string;
  ttsVoiceFemale: string;
  vinaVoiceMale: string;
  vinaVoiceFemale: string;
  ttsSpeakingRate: string;
  climaxEnabled: boolean;
  climaxThreshold: string;
  climaxGainDb: string;
  climaxGeminiStyle: string;
  isActive: boolean;
}

export const EMPTY_FORM: MarketFormState = {
  code: "",
  name: "",
  targetLanguage: "",
  charsPerSecond: "15",
  langNotes: "",
  ttsVoiceMale: "",
  ttsVoiceFemale: "",
  vinaVoiceMale: "",
  vinaVoiceFemale: "",
  ttsSpeakingRate: "1.0",
  climaxEnabled: false,
  climaxThreshold: "0.6",
  climaxGainDb: "2.0",
  climaxGeminiStyle:
    "Say it with intense, heightened emotion, as a dramatic climax:",
  isActive: true,
};

export function marketToForm(market: Market): MarketFormState {
  const clx = market.ttsClimaxConfig;
  return {
    code: market.code,
    name: market.name,
    targetLanguage: market.targetLanguage,
    charsPerSecond: formatCharsPerSecond(market.charsPerSecond),
    langNotes: market.langNotes,
    ttsVoiceMale: market.ttsVoiceMale,
    ttsVoiceFemale: market.ttsVoiceFemale,
    vinaVoiceMale: market.vinaVoiceMale,
    vinaVoiceFemale: market.vinaVoiceFemale,
    ttsSpeakingRate: String(market.ttsSpeakingRate),
    climaxEnabled: Boolean(clx?.enabled),
    climaxThreshold: String(clx?.threshold ?? 0.6),
    climaxGainDb: String(clx?.gainDb ?? 2.0),
    climaxGeminiStyle:
      clx?.geminiStyle ||
      "Say it with intense, heightened emotion, as a dramatic climax:",
    isActive: market.isActive,
  };
}

export function formToPayload(form: MarketFormState): CreateMarketPayload {
  return {
    code: form.code.trim().toUpperCase(),
    name: form.name.trim(),
    targetLanguage: form.targetLanguage.trim(),
    charsPerSecond: Number(form.charsPerSecond),
    langNotes: form.langNotes.trim(),
    ttsVoiceMale: form.ttsVoiceMale.trim(),
    ttsVoiceFemale: form.ttsVoiceFemale.trim(),
    ttsSpeakingRate: Number(form.ttsSpeakingRate),
    isActive: form.isActive,
  };
}

function formToClimaxPayload(
  form: MarketFormState
): UpdateMarketTtsClimaxConfigPayload {
  const threshold = Number(form.climaxThreshold) || 0.6;
  const gainDb = Number(form.climaxGainDb) || 2.0;
  return {
    enabled: form.climaxEnabled,
    threshold: Math.max(0.3, Math.min(0.95, threshold)),
    gainDb: Math.max(0, Math.min(6, gainDb)),
    geminiStyle: form.climaxGeminiStyle.trim().slice(0, 300),
  };
}

function changedEntries<T extends object>(current: T, original: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(current).filter(
      ([key, value]) => value !== original[key as keyof T]
    )
  ) as Partial<T>;
}

/**
 * Only what the user edited since `market` was loaded. Sending untouched fields
 * would put old values back over what a teammate changed in the meantime.
 */
export function changedMarketFields(
  form: MarketFormState,
  market: Market
): UpdateMarketPayload {
  const original = marketToForm(market);
  const changes: UpdateMarketPayload = changedEntries(
    formToPayload(form),
    formToPayload(original)
  );
  const climax = changedEntries(
    formToClimaxPayload(form),
    formToClimaxPayload(original)
  );
  if (form.vinaVoiceMale !== original.vinaVoiceMale) {
    changes.vinaVoiceMale = form.vinaVoiceMale;
  }
  if (form.vinaVoiceFemale !== original.vinaVoiceFemale) {
    changes.vinaVoiceFemale = form.vinaVoiceFemale;
  }
  if (Object.keys(climax).length > 0) changes.ttsClimaxConfig = climax;
  return changes;
}

/** Show the values of `after` in every field the user has not edited since `before`. */
export function rebaseMarketForm(
  form: MarketFormState,
  before: Market,
  after: Market
): MarketFormState {
  const edits = changedEntries(form, marketToForm(before));
  return { ...marketToForm(after), ...edits };
}

export function formatUsd(value: number): string {
  const num = Number(value);
  if (!Number.isFinite(num) || num <= 0) return "$0.0000";
  if (num >= 1) return `$${num.toFixed(2)}`;
  return `$${num.toFixed(4)}`;
}

export function formatIsoDateVi(isoDate: string): string {
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

export function formatCompactCount(value: number): string {
  return new Intl.NumberFormat("vi-VN").format(Math.max(0, Math.round(value)));
}

export function deriveTtsCostSummary({
  dailyUsage,
  globalConfig,
  draftTtsProvider,
  draftGeminiModel,
}: {
  dailyUsage: DailyApiUsageResponse | null;
  globalConfig: MarketGlobalConfig | null;
  draftTtsProvider: string;
  draftGeminiModel: string;
}) {
  const activeModelName =
    dailyUsage?.translationModel || globalConfig?.translationModel || "—";
  const effectiveTtsProvider =
    globalConfig?.ttsProvider ||
    draftTtsProvider ||
    dailyUsage?.ttsProvider ||
    "omnivoice";
  const sharedProviderLabel = getTtsProviderLabel(effectiveTtsProvider);
  const isEffectiveTtsPaid =
    Boolean(dailyUsage?.ttsIsPaid) || effectiveTtsProvider === "gemini_tts";
  const effectiveTtsModel =
    (effectiveTtsProvider === "gemini_tts"
      ? globalConfig?.geminiTtsModel || draftGeminiModel || dailyUsage?.ttsModel
      : dailyUsage?.ttsModel) || "gemini-2.5-flash-preview-tts";
  const isGeminiProTts = effectiveTtsModel.toLowerCase().includes("pro");
  const effectiveTtsInputCost =
    dailyUsage?.ttsIsPaid && (dailyUsage.ttsInputCostPerMtok ?? 0) > 0
      ? (dailyUsage.ttsInputCostPerMtok ?? 0)
      : isGeminiProTts
        ? 1.0
        : 0.5;
  const effectiveTtsOutputCost =
    dailyUsage?.ttsIsPaid && (dailyUsage.ttsOutputCostPerMtok ?? 0) > 0
      ? (dailyUsage.ttsOutputCostPerMtok ?? 0)
      : isGeminiProTts
        ? 20.0
        : 10.0;

  return {
    activeModelName,
    effectiveTtsProvider,
    sharedProviderLabel,
    isEffectiveTtsPaid,
    effectiveTtsModel,
    isGeminiProTts,
    effectiveTtsInputCost,
    effectiveTtsOutputCost,
  };
}

export type TtsCostSummary = ReturnType<typeof deriveTtsCostSummary>;
