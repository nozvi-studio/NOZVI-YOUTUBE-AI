import assert from "node:assert/strict";
import test from "node:test";
import {
  ASPECT_OPTIONS,
  aspectFromValue,
  formatAspectShort,
} from "../../src/client/utils/renderAspectOptions.ts";
import {
  formatRenderConfigSummary,
  loadSavedSubtitleConfig,
} from "../../src/client/utils/renderConfigStorage.ts";

test("the list offers the original frame and seven ratios", () => {
  assert.deepEqual(
    ASPECT_OPTIONS.map((o) => o.value),
    ["original", "16:9", "9:16", "4:3", "3:4", "1:1", "4:5", "21:9"]
  );
});

test("unknown values are not a ratio", () => {
  assert.equal(aspectFromValue("21:9"), "21:9");
  for (const bad of ["", "2:1", null, undefined, 9]) {
    assert.equal(aspectFromValue(bad), null);
  }
});

test("short names", () => {
  assert.equal(formatAspectShort("original"), "Gốc");
  assert.equal(formatAspectShort(undefined), "Gốc");
  assert.equal(formatAspectShort("4:5"), "4:5");
});

test("saved settings keep a new ratio and drop an unknown one", () => {
  const load = (aspectPreset) => {
    globalThis.window = {
      localStorage: { getItem: () => JSON.stringify({ aspectPreset }) },
    };
    try {
      return loadSavedSubtitleConfig();
    } finally {
      delete globalThis.window;
    }
  };
  assert.equal(load("1:1").aspectPreset, "1:1");
  assert.equal(load("2:1").aspectPreset, "original");
  assert.equal(load(undefined).aspectPreset, "original");
  assert.match(formatRenderConfigSummary(load("16:9")), /Khung: 16:9/);
});
