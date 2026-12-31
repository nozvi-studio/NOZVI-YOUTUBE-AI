import type {
  CreateGlossaryTermPayload,
  CreateMarketPayload,
  DailyApiUsageResponse,
  DeleteGlossaryTermResponse,
  DeleteMarketResponse,
  GlossaryTerm,
  Market,
  MarketGlobalConfig,
  OmnivoiceHealthResponse,
  TtsProviderChoice,
  UpdateGlossaryTermPayload,
  UpdateMarketGlobalConfigPayload,
  UpdateMarketPayload,
  VinaVoice,
} from "../types/market.ts";
import { ApiHttpError, requestAuthorizedJson } from "./httpClient.ts";

export class MarketHttpError extends ApiHttpError {
  constructor(status: number, detail: string) {
    super(status, detail, "MarketHttpError");
  }
}

async function requestMarketJson<T>(
  path: string,
  accessToken: string,
  init: RequestInit,
  fallbackError: string
): Promise<T> {
  try {
    return await requestAuthorizedJson<T>(
      path,
      accessToken,
      { credentials: "include", ...init },
      fallbackError
    );
  } catch (err) {
    if (err instanceof ApiHttpError) {
      throw new MarketHttpError(err.status, err.detail);
    }
    throw err;
  }
}

export async function getMarketGlobalConfig(
  accessToken: string
): Promise<MarketGlobalConfig> {
  return requestMarketJson<MarketGlobalConfig>(
    "/api/v1/markets/config",
    accessToken,
    { method: "GET" },
    "Không thể tải cấu hình dùng chung của thị trường."
  );
}

export async function updateMarketGlobalConfig(
  accessToken: string,
  payload: UpdateMarketGlobalConfigPayload
): Promise<MarketGlobalConfig> {
  return requestMarketJson<MarketGlobalConfig>(
    "/api/v1/markets/config",
    accessToken,
    { method: "PATCH", body: JSON.stringify(payload) },
    "Không thể cập nhật cấu hình dùng chung."
  );
}

export async function getDailyApiUsage(
  accessToken: string,
  days = 7
): Promise<DailyApiUsageResponse> {
  const safeDays = Math.max(1, Math.min(30, Math.round(days)));
  return requestMarketJson<DailyApiUsageResponse>(
    `/api/v1/markets/usage/daily?days=${safeDays}`,
    accessToken,
    { method: "GET" },
    "Không thể tải thống kê chi phí API theo ngày."
  );
}

export async function listMarkets(
  accessToken: string,
  params: { search?: string; isActive?: boolean } = {}
): Promise<Market[]> {
  const qs = new URLSearchParams();
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (typeof params.isActive === "boolean") {
    qs.set("isActive", String(params.isActive));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestMarketJson<Market[]>(
    `/api/v1/markets${suffix}`,
    accessToken,
    { method: "GET" },
    "Không thể tải danh sách thị trường."
  );
}

export async function createMarket(
  accessToken: string,
  payload: CreateMarketPayload
): Promise<Market> {
  return requestMarketJson<Market>(
    "/api/v1/markets",
    accessToken,
    { method: "POST", body: JSON.stringify(payload) },
    "Không thể tạo thị trường mới."
  );
}

export async function updateMarket(
  accessToken: string,
  marketId: string,
  payload: UpdateMarketPayload
): Promise<Market> {
  return requestMarketJson<Market>(
    `/api/v1/markets/${encodeURIComponent(marketId)}`,
    accessToken,
    { method: "PATCH", body: JSON.stringify(payload) },
    "Không thể cập nhật thông tin thị trường."
  );
}

export async function deleteMarket(
  accessToken: string,
  marketId: string
): Promise<DeleteMarketResponse> {
  return requestMarketJson<DeleteMarketResponse>(
    `/api/v1/markets/${encodeURIComponent(marketId)}`,
    accessToken,
    { method: "DELETE" },
    "Không thể xóa thị trường."
  );
}

export async function checkOmnivoiceHealth(
  accessToken: string,
  payload?: { omnivoiceApiUrl?: string }
): Promise<OmnivoiceHealthResponse> {
  return requestMarketJson<OmnivoiceHealthResponse>(
    "/api/v1/markets/config/omnivoice-health",
    accessToken,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    },
    "Không thể kiểm tra kết nối máy chủ OmniVoice."
  );
}

export async function checkTtsHealth(
  accessToken: string,
  payload?: {
    ttsProvider?: string;
    omnivoiceApiUrl?: string;
    geminiTtsModel?: string;
  }
): Promise<OmnivoiceHealthResponse> {
  return requestMarketJson<OmnivoiceHealthResponse>(
    "/api/v1/markets/config/tts-health",
    accessToken,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    },
    "Không thể kiểm tra kết nối nhà cung cấp giọng đọc."
  );
}

export async function uploadMarketVoiceSample(
  accessToken: string,
  marketId: string,
  gender: "male" | "female",
  file: File,
  refText?: string,
  variant?: "climax"
): Promise<Market> {
  const form = new FormData();
  form.append("file", file);
  if (refText !== undefined) {
    form.append("refText", refText);
  }
  const qs = variant === "climax" ? "?variant=climax" : "";
  const res = await fetch(
    `/api/v1/markets/${encodeURIComponent(marketId)}/voice-sample/${gender}${qs}`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
      credentials: "include",
      body: form,
    }
  );
  if (!res.ok) {
    let detail = "Không thể tải lên file giọng mẫu.";
    try {
      const body = (await res.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new MarketHttpError(res.status, detail);
  }
  return (await res.json()) as Market;
}

export async function fetchMarketVoiceSampleUrl(
  accessToken: string,
  marketId: string,
  gender: "male" | "female",
  variant?: "climax"
): Promise<string> {
  const qs = variant === "climax" ? "?variant=climax" : "";
  const res = await fetch(
    `/api/v1/markets/${encodeURIComponent(marketId)}/voice-sample/${gender}${qs}`,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${accessToken}` },
      credentials: "include",
    }
  );
  if (!res.ok) {
    throw new MarketHttpError(res.status, "Không thể tải file giọng mẫu để nghe thử.");
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function deleteMarketVoiceSample(
  accessToken: string,
  marketId: string,
  gender: "male" | "female",
  variant?: "climax"
): Promise<Market> {
  const qs = variant === "climax" ? "?variant=climax" : "";
  return requestMarketJson<Market>(
    `/api/v1/markets/${encodeURIComponent(marketId)}/voice-sample/${gender}${qs}`,
    accessToken,
    { method: "DELETE" },
    "Không thể xóa file giọng mẫu."
  );
}

export interface VoiceCatalogLanguage {
  code: string;
  label: string;
}

export interface VoiceCatalogItem {
  lang: string;
  langLabel: string;
  voiceId: string;
  gender: "male" | "female";
  label: string;
  style: string;
  recommended: boolean;
  refText: string;
  durationSeconds: number | null;
  cps: number | null;
  cerMeanPct: number | null;
  seed: number | null;
}

export interface VoiceCatalogResponse {
  resolvedLang: string;
  languages: VoiceCatalogLanguage[];
  voices: VoiceCatalogItem[];
}

export async function fetchVoiceCatalog(
  accessToken: string,
  params?: {
    lang?: string;
    gender?: "male" | "female";
    marketCode?: string;
    targetLanguage?: string;
  }
): Promise<VoiceCatalogResponse> {
  const qs = new URLSearchParams();
  if (params?.lang) qs.set("lang", params.lang);
  if (params?.gender) qs.set("gender", params.gender);
  if (params?.marketCode) qs.set("marketCode", params.marketCode);
  if (params?.targetLanguage) qs.set("targetLanguage", params.targetLanguage);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestMarketJson<VoiceCatalogResponse>(
    `/api/v1/markets/voice-catalog${suffix}`,
    accessToken,
    { method: "GET" },
    "Không thể tải thư viện giọng mẫu."
  );
}

export async function fetchVoiceCatalogPreviewUrl(
  accessToken: string,
  lang: string,
  voiceId: string
): Promise<string> {
  const res = await fetch(
    `/api/v1/markets/voice-catalog/${encodeURIComponent(lang)}/${encodeURIComponent(voiceId)}/preview`,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${accessToken}` },
      credentials: "include",
    }
  );
  if (!res.ok) {
    throw new MarketHttpError(res.status, "Không thể tải giọng mẫu để nghe thử.");
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function getTtsProviderChoice(
  accessToken: string
): Promise<TtsProviderChoice> {
  return requestMarketJson<TtsProviderChoice>(
    "/api/v1/markets/tts-provider",
    accessToken,
    { method: "GET" },
    "Chưa tải được nhà cung cấp giọng đọc."
  );
}

export async function saveTtsProviderChoice(
  accessToken: string,
  provider: string
): Promise<TtsProviderChoice> {
  return requestMarketJson<TtsProviderChoice>(
    "/api/v1/markets/tts-provider",
    accessToken,
    { method: "PUT", body: JSON.stringify({ provider }) },
    "Chưa lưu được nhà cung cấp giọng đọc. Hãy thử lại."
  );
}

export async function listVinaVoices(accessToken: string): Promise<VinaVoice[]> {
  return requestMarketJson<VinaVoice[]>(
    "/api/v1/markets/vina-voices",
    accessToken,
    { method: "GET" },
    "Chưa tải được danh sách giọng."
  );
}

/** Caller releases the returned object URL. */
export async function fetchVinaVoicePreviewUrl(
  accessToken: string,
  lang: string,
  voiceId: string
): Promise<string> {
  const res = await fetch(
    `/api/v1/markets/vina-voices/${encodeURIComponent(voiceId)}/preview?lang=${encodeURIComponent(lang)}`,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${accessToken}` },
      credentials: "include",
    }
  );
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new MarketHttpError(
      res.status,
      typeof body?.detail === "string" ? body.detail : "Không thể nghe thử giọng này."
    );
  }
  return URL.createObjectURL(await res.blob());
}

export async function applyMarketVoiceCatalogPreset(
  accessToken: string,
  marketId: string,
  gender: "male" | "female",
  payload: { lang: string; voiceId: string; syncCps?: boolean }
): Promise<Market> {
  return requestMarketJson<Market>(
    `/api/v1/markets/${encodeURIComponent(marketId)}/voice-sample/${gender}/preset`,
    accessToken,
    {
      method: "POST",
      body: JSON.stringify({
        lang: payload.lang,
        voiceId: payload.voiceId,
        syncCps: Boolean(payload.syncCps),
      }),
    },
    "Không thể áp dụng giọng mẫu từ thư viện."
  );
}

export async function listGlossaryTerms(
  accessToken: string,
  params: {
    marketId?: string;
    scope?: "all" | "global" | "market";
    search?: string;
  } = {}
): Promise<GlossaryTerm[]> {
  const qs = new URLSearchParams();
  if (params.marketId) qs.set("marketId", params.marketId);
  if (params.scope) qs.set("scope", params.scope);
  if (params.search?.trim()) qs.set("search", params.search.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestMarketJson<GlossaryTerm[]>(
    `/api/v1/markets/glossary${suffix}`,
    accessToken,
    { method: "GET" },
    "Không thể tải bảng thuật ngữ dịch thuật."
  );
}

export async function createGlossaryTerm(
  accessToken: string,
  payload: CreateGlossaryTermPayload
): Promise<GlossaryTerm> {
  return requestMarketJson<GlossaryTerm>(
    "/api/v1/markets/glossary",
    accessToken,
    { method: "POST", body: JSON.stringify(payload) },
    "Không thể thêm thuật ngữ mới."
  );
}

export async function updateGlossaryTerm(
  accessToken: string,
  termId: string,
  payload: UpdateGlossaryTermPayload
): Promise<GlossaryTerm> {
  return requestMarketJson<GlossaryTerm>(
    `/api/v1/markets/glossary/${encodeURIComponent(termId)}`,
    accessToken,
    { method: "PATCH", body: JSON.stringify(payload) },
    "Không thể cập nhật thuật ngữ."
  );
}

export async function deleteGlossaryTerm(
  accessToken: string,
  termId: string
): Promise<DeleteGlossaryTermResponse> {
  return requestMarketJson<DeleteGlossaryTermResponse>(
    `/api/v1/markets/glossary/${encodeURIComponent(termId)}`,
    accessToken,
    { method: "DELETE" },
    "Không thể xóa thuật ngữ."
  );
}
