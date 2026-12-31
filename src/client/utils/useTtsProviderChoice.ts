import React from "react";
import { useAuth } from "../contexts/AuthContext.tsx";
import { getTtsProviderChoice } from "../services/marketApi.ts";
import type { TtsProviderChoice } from "../types/market.ts";

/** The voice provider of this machine. Null while loading, or when it could not be read. */
export function useTtsProviderChoice(enabled = true) {
  const { getAccessToken } = useAuth();
  const [choice, setChoice] = React.useState<TtsProviderChoice | null>(null);
  const [loadFailed, setLoadFailed] = React.useState(false);

  const reload = React.useCallback(async () => {
    setLoadFailed(false);
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      setChoice(await getTtsProviderChoice(token));
    } catch {
      setLoadFailed(true);
    }
  }, [getAccessToken]);

  React.useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);

  return { choice, setChoice, loadFailed, reload };
}
