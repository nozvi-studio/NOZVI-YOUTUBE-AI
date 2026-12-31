import assert from "node:assert/strict";
import test from "node:test";
import {
  changedMarketFields,
  marketToForm,
  rebaseMarketForm,
} from "../../src/client/features/markets/components/marketsWorkspace/helpers.ts";

const market = {
  id: "kr",
  code: "KR",
  name: "Hàn Quốc",
  targetLanguage: "Tiếng Hàn",
  charsPerSecond: 8.04,
  langNotes: "Ghi chú buổi sáng",
  ttsVoiceMale: "",
  ttsVoiceFemale: "",
  ttsSpeakingRate: 1.05,
  isActive: true,
};

test("saving an untouched form sends nothing", () => {
  assert.deepEqual(changedMarketFields(marketToForm(market), market), {});
});

test("saving sends only what the user edited", () => {
  const form = { ...marketToForm(market), ttsSpeakingRate: "1.3", climaxGainDb: "4" };
  assert.deepEqual(changedMarketFields(form, market), {
    ttsSpeakingRate: 1.3,
    ttsClimaxConfig: { gainDb: 4 },
  });
});

test("a vina-tts voice is sent only when it was changed", () => {
  const form = { ...marketToForm(market), vinaVoiceFemale: "F3" };
  assert.deepEqual(changedMarketFields(form, market), { vinaVoiceFemale: "F3" });
});

test("a cleared note is sent as an empty note", () => {
  const form = { ...marketToForm(market), langNotes: "  " };
  assert.deepEqual(changedMarketFields(form, market), { langNotes: "" });
});

test("a library voice updates the form but keeps unsaved edits", () => {
  const form = { ...marketToForm(market), name: "Seoul" };
  const updated = { ...market, charsPerSecond: 9.1, langNotes: "Ghi chú buổi trưa" };
  const rebased = rebaseMarketForm(form, market, updated);
  assert.equal(rebased.charsPerSecond, marketToForm(updated).charsPerSecond);
  assert.deepEqual(changedMarketFields(rebased, updated), { name: "Seoul" });
});
