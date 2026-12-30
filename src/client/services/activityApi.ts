import { buildAuthorizedHeaders } from "./httpClient.ts";

export type ActivityEvent = "login" | "logout" | "active";

const REPORT_TIMEOUT_MS = 2_000;
const ACTIVE_INTERVAL_MS = 5 * 60_000;
const CHECK_INTERVAL_MS = 60_000;

/** Tell the backend what the account does on this machine. Never fails: nobody may be held up by it. */
export async function reportActivity(
  event: ActivityEvent,
  accessToken: string,
  fetchFn: typeof fetch = (input, init) => fetch(input, init)
): Promise<void> {
  try {
    await fetchFn("/api/v1/auth/me/activity", {
      method: "POST",
      headers: buildAuthorizedHeaders(accessToken, undefined, true),
      body: JSON.stringify({ event }),
      signal: AbortSignal.timeout(REPORT_TIMEOUT_MS),
      // Still sent when the tab is closed right after signing out.
      keepalive: true,
    });
  } catch {
    // Skipped on purpose.
  }
}

interface Page {
  now: () => number;
  isVisible: () => boolean;
  every: (ms: number, run: () => void) => () => void;
  onVisibilityChange: (run: () => void) => () => void;
}

const browserPage: Page = {
  now: () => Date.now(),
  isVisible: () => document.visibilityState === "visible",
  every: (ms, run) => {
    const id = setInterval(run, ms);
    return () => clearInterval(id);
  },
  onVisibilityChange: (run) => {
    document.addEventListener("visibilitychange", run);
    return () => document.removeEventListener("visibilitychange", run);
  },
};

/** Call `send` now and about every 5 minutes while the page is on screen. Returns how to stop. */
export function startActivityReports(send: () => void, page: Page = browserPage): () => void {
  let lastSent = -Infinity;
  const sendIfDue = () => {
    if (!page.isVisible() || page.now() - lastSent < ACTIVE_INTERVAL_MS) return;
    lastSent = page.now();
    send();
  };
  sendIfDue();
  const stopTimer = page.every(CHECK_INTERVAL_MS, sendIfDue);
  const stopListening = page.onVisibilityChange(sendIfDue);
  return () => {
    stopTimer();
    stopListening();
  };
}
