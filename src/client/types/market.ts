export type TranslationProviderId = "anthropic" | "openai" | "gemini";

export interface TranslationProviderInfo {
  id: TranslationProviderId;
  label: string;
  model: string;
  configured: boolean;
}

export interface MarketGlobalConfig {
  ttsProvider: string;
  omnivoiceApiUrl: string;
  hasOmnivoiceApiKey: boolean;
  hasGeminiApiKey: boolean;
  hasOpenaiApiKey?: boolean;
  geminiTtsModel: string;
  ttsConcurrency?: number;
  translationPromptTemplate: string;
  defaultTranslationPromptTemplate: string;
  translationProvider: string;
  translationModel: string;
  translationProviderChain?: TranslationProviderId[];
  translationProviders?: TranslationProviderInfo[];
  updatedAt: string;
}

export interface UpdateMarketGlobalConfigPayload {
  ttsProvider?: string;
  omnivoiceApiUrl?: string;
  geminiTtsModel?: string;
  translationPromptTemplate?: string;
  translationProviderChain?: TranslationProviderId[];
}

export interface GlossaryTerm {
  id: string;
  userId: string;
  marketId: string | null;
  sourceTerm: string;
  targetTerm: string;
  note: string;
  caseSensitive: boolean;
  isActive: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface CreateGlossaryTermPayload {
  marketId?: string | null;
  sourceTerm: string;
  targetTerm: string;
  note?: string;
  caseSensitive?: boolean;
  isActive?: boolean;
}

export interface UpdateGlossaryTermPayload {
  marketId?: string | null;
  sourceTerm?: string;
  targetTerm?: string;
  note?: string;
  caseSensitive?: boolean;
  isActive?: boolean;
}

export interface DeleteGlossaryTermResponse {
  deleted: boolean;
  id: string;
}

export interface OmnivoiceHealthResponse {
  ok: boolean;
  mode: "remote" | "local" | "unconfigured" | "unsupported";
  device?: string | null;
  model?: string | null;
  message: string;
}

export type TtsHealthResponse = OmnivoiceHealthResponse;

export interface MarketTtsClimaxConfig {
  enabled: boolean;
  threshold: number;
  gainDb: number;
  geminiStyle: string;
  refAudio: { male: string; female: string };
  refText: { male: string; female: string };
}

export interface UpdateMarketTtsClimaxConfigPayload {
  enabled?: boolean;
  threshold?: number;
  gainDb?: number;
  geminiStyle?: string;
  refText?: { male?: string; female?: string };
}

export interface Market {
  id: string;
  userId: string;
  /** Whether the signed-in account may start or change work for this market. */
  canUse: boolean;
  code: string;
  name: string;
  targetLanguage: string;
  charsPerSecond: number;
  langNotes: string;
  ttsVoiceMale: string;
  ttsVoiceFemale: string;
  ttsRefAudioMale: string;
  ttsRefTextMale: string;
  ttsRefAudioFemale: string;
  ttsRefTextFemale: string;
  vinaVoiceMale: string;
  vinaVoiceFemale: string;
  ttsSpeakingRate: number;
  ttsClimaxConfig?: MarketTtsClimaxConfig;
  isActive: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface CreateMarketPayload {
  code: string;
  name: string;
  targetLanguage: string;
  charsPerSecond: number;
  langNotes: string;
  ttsVoiceMale: string;
  ttsVoiceFemale: string;
  ttsSpeakingRate: number;
  isActive: boolean;
}

export type UpdateMarketPayload = Partial<CreateMarketPayload> & {
  ttsRefTextMale?: string;
  ttsRefTextFemale?: string;
  vinaVoiceMale?: string;
  vinaVoiceFemale?: string;
  ttsClimaxConfig?: UpdateMarketTtsClimaxConfigPayload;
};

/** The voice provider saved on this machine and what this account may choose. */
export interface TtsProviderChoice {
  provider: string;
  isSaved: boolean;
  options: Array<{ id: string; ready: boolean }>;
  /** Market id to the language vina-tts reads it in; OmniVoice reads the others. */
  vinaLanguages: Record<string, string>;
}

export interface VinaVoice {
  voiceId: string;
  label: string;
  gender: "male" | "female";
}

export interface DeleteMarketResponse {
  deleted: boolean;
  marketId: string;
}

export interface DailyModelUsageItem {
  modelName: string;
  provider: string;
  serviceType: string;
  requestCount: number;
  inputTokens: number;
  cacheWriteTokens?: number;
  cacheReadTokens?: number;
  outputTokens: number;
  charactersCount: number;
  costUsd: number;
}

export interface DailyApiUsageDay {
  date: string;
  totalCostUsd: number;
  requestCount: number;
  inputTokens: number;
  cacheWriteTokens?: number;
  cacheReadTokens?: number;
  outputTokens: number;
  charactersCount: number;
  byModel: DailyModelUsageItem[];
}

export interface DailyApiUsageResponse {
  translationProvider: string;
  translationModel: string;
  inputCostPerMtok: number;
  outputCostPerMtok: number;
  daysCount: number;
  todayCostUsd: number;
  periodTotalCostUsd: number;
  ttsProvider?: string;
  ttsModel?: string;
  ttsIsPaid?: boolean;
  ttsInputCostPerMtok?: number;
  ttsOutputCostPerMtok?: number;
  ttsTodayCostUsd?: number;
  ttsPeriodTotalCostUsd?: number;
  days: DailyApiUsageDay[];
  translationDays?: DailyApiUsageDay[];
  ttsDays?: DailyApiUsageDay[];
}
