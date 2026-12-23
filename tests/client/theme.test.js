import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  THEME_STORAGE_KEY,
  applyTheme,
  readStoredTheme,
  saveTheme,
} from "../../src/client/utils/theme.ts";

const storageWith = (value) => ({ getItem: (key) => (key === THEME_STORAGE_KEY ? value : null) });
const throwingStorage = {
  getItem() {
    throw new Error("blocked");
  },
  setItem() {
    throw new Error("blocked");
  },
};

function fakeRoot() {
  const classes = new Set();
  return {
    classes,
    style: {},
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c, force) => (force ? classes.add(c) : classes.delete(c)),
      contains: (c) => classes.has(c),
    },
  };
}

test("theme defaults to dark until the user picks light", () => {
  assert.equal(THEME_STORAGE_KEY, "nozvi.theme");
  assert.equal(readStoredTheme(storageWith(null)), "dark");
  assert.equal(readStoredTheme(storageWith("light")), "light");
  assert.equal(readStoredTheme(storageWith("dark")), "dark");
  assert.equal(readStoredTheme(storageWith("blue")), "dark");
  assert.equal(readStoredTheme(throwingStorage), "dark");
  assert.equal(readStoredTheme(null), "dark");
});

test("applyTheme toggles the dark class and color scheme", () => {
  const root = fakeRoot();
  applyTheme("dark", root);
  assert.ok(root.classes.has("dark"));
  assert.equal(root.style.colorScheme, "dark");
  applyTheme("light", root);
  assert.ok(!root.classes.has("dark"));
  assert.equal(root.style.colorScheme, "light");
});

test("saveTheme stores the choice and never throws", () => {
  const saved = {};
  saveTheme("light", { setItem: (k, v) => (saved[k] = v) });
  assert.deepEqual(saved, { "nozvi.theme": "light" });
  assert.doesNotThrow(() => saveTheme("dark", throwingStorage));
  assert.doesNotThrow(() => saveTheme("dark", null));
});

test("index.html applies the same dark default before the app loads", () => {
  const html = readFileSync(new URL("../../src/client/index.html", import.meta.url), "utf8");
  assert.match(html, /nozvi\.theme/);
  assert.match(html, /classList\.add\("dark"\)/);
});
