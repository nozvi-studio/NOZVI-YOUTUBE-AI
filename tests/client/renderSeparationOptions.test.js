import assert from "node:assert/strict";
import test from "node:test";
import {
  buildSeparationOptions,
  separationOverrideFromSelect,
} from "../../src/client/utils/renderSeparationOptions.ts";

const rows = (options) => options.map((o) => [o.value, o.label, o.disabled]);

test("separation select shows the Settings mode first, then both modes", () => {
  assert.deepEqual(
    rows(buildSeparationOptions("fast_2stem", { sep3Selectable: true, current: null })),
    [
      ["", "Theo Cài đặt (2 lớp)", false],
      ["fast_2stem", "2 lớp", false],
      ["cinematic_3stem", "3 lớp", false],
    ]
  );
  assert.equal(
    buildSeparationOptions("cinematic_3stem", { sep3Selectable: true, current: null })[0].label,
    "Theo Cài đặt (3 lớp)"
  );
});

test("3 lớp is locked when the separation service is not usable", () => {
  const options = buildSeparationOptions("fast_2stem", { sep3Selectable: false, current: null });
  assert.equal(options.find((o) => o.value === "cinematic_3stem").disabled, true);
});

test("a video already set to 3 lớp keeps that option visible and selectable", () => {
  const options = buildSeparationOptions("fast_2stem", {
    sep3Selectable: false,
    current: "cinematic_3stem",
  });
  assert.equal(options.find((o) => o.value === "cinematic_3stem").disabled, false);
});

test("select values map back to an override or to null", () => {
  assert.equal(separationOverrideFromSelect(""), null);
  assert.equal(separationOverrideFromSelect("cinematic_3stem"), "cinematic_3stem");
  assert.equal(separationOverrideFromSelect("fast_2stem"), "fast_2stem");
  assert.equal(separationOverrideFromSelect("x"), null);
});
