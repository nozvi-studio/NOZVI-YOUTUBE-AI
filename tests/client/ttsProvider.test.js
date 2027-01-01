import assert from "node:assert/strict";
import test from "node:test";
import {
  canSaveProvider,
  describeProviders,
  providerForMarket,
} from "../../src/client/utils/ttsProvider.ts";

const choice = {
  provider: "vina_tts",
  isSaved: true,
  options: [
    { id: "omnivoice", ready: true },
    { id: "vina_tts", ready: true },
  ],
  vinaLanguages: { kr: "ko", jp: "ja" },
};

test("OmniVoice reads the languages vina-tts lacks", () => {
  assert.equal(providerForMarket(choice, "kr"), "vina_tts");
  assert.equal(providerForMarket(choice, "ph"), "omnivoice");
  assert.equal(
    providerForMarket({ ...choice, provider: "gemini_tts" }, "ph"),
    "gemini_tts"
  );
});

test("only a different provider that works here can be saved", () => {
  assert.equal(canSaveProvider(choice, "omnivoice"), true);
  assert.equal(canSaveProvider(choice, "vina_tts"), false);
  assert.equal(canSaveProvider(choice, "gemini_tts"), false);
  assert.equal(canSaveProvider(null, "omnivoice"), false);
  const stopped = {
    ...choice,
    provider: "omnivoice",
    options: [{ id: "vina_tts", ready: false }],
  };
  assert.equal(canSaveProvider(stopped, "vina_tts"), false);
});

test("a machine that only follows the team can keep what it shows now", () => {
  const following = { ...choice, isSaved: false };
  assert.equal(canSaveProvider(following, "vina_tts"), true);
  // Gemini always follows the team for members, so there is nothing to keep.
  const gemini = {
    ...following,
    provider: "gemini_tts",
    options: [{ id: "gemini_tts", ready: true }],
  };
  assert.equal(canSaveProvider(gemini, "gemini_tts"), false);
});

test("a video names its provider, and the markets only when they differ", () => {
  const kr = { id: "kr", code: "KR" };
  const ph = { id: "ph", code: "PH" };
  assert.equal(describeProviders(choice, [kr]), "vina-tts");
  assert.equal(describeProviders(choice, [kr, ph]), "vina-tts: KR; OmniVoice: PH");
});

test("a running or finished narration keeps the provider it was made with", () => {
  const made = { id: "kr", code: "KR", provider: "omnivoice" };
  assert.equal(describeProviders(choice, [{ ...made, state: "ready" }]), "OmniVoice");
  assert.equal(describeProviders(choice, [{ ...made, state: "failed" }]), "vina-tts");
});
