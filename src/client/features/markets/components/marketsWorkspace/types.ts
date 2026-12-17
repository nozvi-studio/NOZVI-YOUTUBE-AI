import type { useMarketsWorkspaceState } from "../../hooks/useMarketsWorkspaceState.ts";
import type { useGlobalConfigActions } from "../../hooks/useGlobalConfigActions.ts";
import type { useMarketFormActions } from "../../hooks/useMarketFormActions.ts";
import type { useAuth } from "../../../../contexts/AuthContext.tsx";
import type { TtsCostSummary } from "./helpers.ts";

export type MarketsWorkspaceViewModel = ReturnType<
  typeof useMarketsWorkspaceState
> &
  ReturnType<typeof useGlobalConfigActions> &
  ReturnType<typeof useMarketFormActions> &
  TtsCostSummary &
  Pick<ReturnType<typeof useAuth>, "getAccessToken">;
