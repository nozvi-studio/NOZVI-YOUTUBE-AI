import type { Market } from "../types/market.ts";

type MarketGrant = Pick<Market, "id" | "canUse">;

/** Same words as the server's refusal. */
export const MARKET_NOT_GRANTED =
  "Bạn chưa được cấp quyền dùng thị trường này. Hãy liên hệ quản trị viên.";

export const MARKET_OFF = "Thị trường này đang tạm tắt hoặc đã bị xóa.";

/** Why none of `ids` can be used. The list holds only markets that are switched on. */
export function lockedReason(markets: readonly MarketGrant[], ids: readonly string[]): string {
  return markets.some((market) => ids.includes(market.id)) ? MARKET_NOT_GRANTED : MARKET_OFF;
}

/**
 * An id that is not in the list (deleted or switched off) cannot be used either. An empty list
 * means it is not loaded, so nothing is known yet; the server checks every request anyway.
 */
export function canUseMarket(markets: readonly MarketGrant[], id: string): boolean {
  if (markets.length === 0) return id !== "";
  return markets.some((market) => market.id === id && market.canUse);
}

export function usableMarketIds(markets: readonly MarketGrant[], ids: readonly string[]): string[] {
  return ids.filter((id) => canUseMarket(markets, id));
}

/** What the markets page lists: a member has no use for markets that are off or not granted. */
export function visibleMarkets<T extends Pick<Market, "canUse" | "isActive">>(
  markets: readonly T[],
  isAdmin: boolean
): T[] {
  return markets.filter((market) => isAdmin || (market.canUse && market.isActive));
}

/** What a picker lists: granted markets, and locked ones the item already holds. */
export function selectableMarkets<T extends MarketGrant>(
  markets: readonly T[],
  selectedIds: readonly string[]
): T[] {
  return markets.filter((market) => market.canUse || selectedIds.includes(market.id));
}

/** Untick `idsToClear`; the server keeps markets that were not granted, so the picker does too. */
export function clearSelection(
  markets: readonly MarketGrant[],
  selectedIds: readonly string[],
  idsToClear: readonly string[]
): string[] {
  const locked = new Set(markets.filter((market) => !market.canUse).map((market) => market.id));
  return selectedIds.filter((id) => locked.has(id) || !idsToClear.includes(id));
}
