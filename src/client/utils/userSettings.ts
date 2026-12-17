export const MONITORING_INTERVAL_STORAGE_KEY = "nozvi_monitoring_interval_ms";
export const DEFAULT_MARKET_STORAGE_KEY = "nozvi_default_market_id";
export const SETTINGS_CHANGED_EVENT = "nozvi:settings-changed";

export const MONITORING_INTERVAL_OPTIONS = [
  { value: 5000, label: "5 giây" },
  { value: 10000, label: "10 giây (Mặc định)" },
  { value: 15000, label: "15 giây" },
  { value: 30000, label: "30 giây" },
] as const;

export const DEFAULT_MONITORING_INTERVAL_MS = 10000;

export function getMonitoringIntervalMs(): number {
  if (typeof window === "undefined") return DEFAULT_MONITORING_INTERVAL_MS;
  try {
    const raw = window.localStorage.getItem(MONITORING_INTERVAL_STORAGE_KEY);
    const parsed = raw ? Number(raw) : NaN;
    if (
      parsed === 5000 ||
      parsed === 10000 ||
      parsed === 15000 ||
      parsed === 30000
    ) {
      return parsed;
    }
  } catch {
    // Ignore storage read errors
  }
  return DEFAULT_MONITORING_INTERVAL_MS;
}

export function setMonitoringIntervalMs(ms: number): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(MONITORING_INTERVAL_STORAGE_KEY, String(ms));
    window.dispatchEvent(new CustomEvent(SETTINGS_CHANGED_EVENT));
  } catch {
    // Ignore storage write errors
  }
}

export function getDefaultMarketId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(DEFAULT_MARKET_STORAGE_KEY);
    return raw && raw.trim() ? raw.trim() : null;
  } catch {
    return null;
  }
}

export function setDefaultMarketId(marketId: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (marketId && marketId.trim()) {
      window.localStorage.setItem(DEFAULT_MARKET_STORAGE_KEY, marketId.trim());
    } else {
      window.localStorage.removeItem(DEFAULT_MARKET_STORAGE_KEY);
    }
    window.dispatchEvent(new CustomEvent(SETTINGS_CHANGED_EVENT));
  } catch {
    // Ignore storage write errors
  }
}
