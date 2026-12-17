import assert from "node:assert/strict";
import test from "node:test";
import {
  buildMaskModeOptions,
  maskOverrideFromSelect,
} from "../../src/client/utils/renderMaskOptions.ts";

test("mask select shows the global mode first, then every mode", () => {
  const options = buildMaskModeOptions("blur", { inpaintAvailable: false, current: null });
  assert.deepEqual(
    options.map((o) => [o.value, o.label, o.disabled]),
    [
      ["", "Theo Cài đặt (Làm mờ)", false],
      ["blur", "Làm mờ", false],
      ["box", "Dải đen", false],
      ["inpaint", "Xóa AI", true],
      ["none", "Không che", false],
    ]
  );
});

test("global mode none reads as no mask", () => {
  const [first] = buildMaskModeOptions("none", { inpaintAvailable: true, current: null });
  assert.equal(first.label, "Theo Cài đặt (Không che)");
});

test("a saved inpaint override stays selectable when inpaint is unavailable", () => {
  const inpaint = buildMaskModeOptions("blur", { inpaintAvailable: false, current: "inpaint" }).find(
    (o) => o.value === "inpaint"
  );
  assert.equal(inpaint.disabled, false);
});

test("select value maps back to an override", () => {
  assert.equal(maskOverrideFromSelect(""), null);
  assert.equal(maskOverrideFromSelect("box"), "box");
  assert.equal(maskOverrideFromSelect("none"), "none");
  assert.equal(maskOverrideFromSelect("weird"), null);
});
