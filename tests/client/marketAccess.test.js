import assert from "node:assert/strict";
import test from "node:test";
import {
  canUseMarket,
  clearSelection,
  lockedReason,
  MARKET_NOT_GRANTED,
  MARKET_OFF,
  selectableMarkets,
  usableMarketIds,
  visibleMarkets,
} from "../../src/client/utils/marketAccess.ts";
import { marketsToTranslate } from "../../src/client/features/srtTranslate/srtJobs.ts";

const markets = [
  { id: "kr", code: "KR", canUse: true },
  { id: "jp", code: "JP", canUse: false },
  { id: "th", code: "TH", canUse: true },
  { id: "id", code: "ID", canUse: false },
];

test("only granted markets can be used, in the order asked for", () => {
  assert.equal(canUseMarket(markets, "kr"), true);
  assert.equal(canUseMarket(markets, "jp"), false);
  assert.equal(canUseMarket(markets, "deleted"), false);
  assert.deepEqual(usableMarketIds(markets, ["th", "jp", "deleted", "kr"]), ["th", "kr"]);
});

test("a market that is switched off is not blamed on the account", () => {
  // The list holds only markets that are on, for admins too.
  assert.equal(lockedReason(markets, ["off"]), MARKET_OFF);
  assert.equal(lockedReason(markets, ["jp"]), MARKET_NOT_GRANTED);
  assert.equal(lockedReason(markets, ["off", "jp"]), MARKET_NOT_GRANTED);
  assert.notEqual(MARKET_OFF, MARKET_NOT_GRANTED);
});

test("a list that could not be loaded is not a missing grant", () => {
  // The server still checks; the page must not blame the account for a network failure.
  assert.equal(canUseMarket([], "kr"), true);
  assert.deepEqual(usableMarketIds([], ["kr"]), ["kr"]);
  assert.equal(canUseMarket([], ""), false);
});

test("a market not granted is listed only while the video holds it", () => {
  assert.deepEqual(selectableMarkets(markets, []).map((m) => m.id), ["kr", "th"]);
  assert.deepEqual(selectableMarkets(markets, ["jp"]).map((m) => m.id), ["kr", "jp", "th"]);
});

test("the markets page lists what a member can work with, and everything for an admin", () => {
  const all = [
    { id: "kr", canUse: true, isActive: true },
    { id: "jp", canUse: false, isActive: true },
    { id: "th", canUse: true, isActive: false },
  ];
  assert.deepEqual(visibleMarkets(all, false).map((m) => m.id), ["kr"]);
  // An admin needs the ones that are off, to switch them on again.
  assert.deepEqual(visibleMarkets(all, true), all);
});

test("clearing the selection keeps the markets that are locked", () => {
  assert.deepEqual(clearSelection(markets, ["kr", "jp", "th"], ["kr", "jp", "th"]), ["jp"]);
  // Only what the search shows is cleared.
  assert.deepEqual(clearSelection(markets, ["kr", "jp", "th"], ["th"]), ["kr", "jp"]);
});

test("an SRT file is never sent to a market that was not granted", () => {
  const job = { id: "1", markets: [{ marketId: "kr", status: "completed" }] };
  assert.deepEqual(marketsToTranslate(job, usableMarketIds(markets, ["kr", "jp", "th"])), ["th"]);
  assert.deepEqual(marketsToTranslate(job, usableMarketIds(markets, ["jp"])), []);
});
