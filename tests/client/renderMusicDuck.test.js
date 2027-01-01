import assert from "node:assert/strict";
import test from "node:test";
import { loadSavedSubtitleConfig } from "../../src/client/utils/renderConfigStorage.ts";

function load(saved) {
  globalThis.window = { localStorage: { getItem: () => JSON.stringify(saved) } };
  try {
    return loadSavedSubtitleConfig().musicDuckGain;
  } finally {
    delete globalThis.window;
  }
}

test("settings saved before this option keep the music level unchanged", () => {
  assert.equal(load({ musicGain: 0.75 }), null);
  assert.equal(load({ musicDuckGain: "loud" }), null);
});

test("the chosen level is remembered, including silence", () => {
  assert.equal(load({ musicDuckGain: 0.3 }), 0.3);
  assert.equal(load({ musicDuckGain: 0 }), 0);
  assert.equal(load({ musicDuckGain: 4 }), 1);
});
