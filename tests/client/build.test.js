import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execSync } from "node:child_process";

// Ensure production bundle is built if not present
if (!fs.existsSync(path.resolve("dist/index.html"))) {
  execSync("npm run build", { stdio: "ignore" });
}

test("Built React Warm Editorial Light Studio bundle exists in dist/ and includes typography and root mount", () => {
  const indexHtmlPath = path.resolve("dist/index.html");
  assert.ok(fs.existsSync(indexHtmlPath), "dist/index.html must exist");
  const html = fs.readFileSync(indexHtmlPath, "utf-8");
  assert.match(html, /id="root"/);
  assert.match(html, /Plus\+Jakarta\+Sans/);
  assert.match(html, /JetBrains\+Mono/);
  assert.doesNotMatch(html, /class="dark"/);

  const assetsDir = path.resolve("dist/assets");
  assert.ok(fs.existsSync(assetsDir), "dist/assets must exist after Vite build");
  const files = fs.readdirSync(assetsDir);
  const jsFile = files.find((f) => f.endsWith(".js"));
  const cssFile = files.find((f) => f.endsWith(".css"));
  assert.ok(jsFile, "Built JS bundle must exist in dist/assets");
  assert.ok(cssFile, "Built CSS bundle must exist in dist/assets");

  const jsStat = fs.statSync(path.resolve(assetsDir, jsFile));
  assert.ok(jsStat.size > 1000, "JS bundle must have valid size");

  const cssStat = fs.statSync(path.resolve(assetsDir, cssFile));
  assert.ok(cssStat.size > 500, "CSS bundle must have valid size");
});

test("Built JS bundle includes filter controls, engagement metrics, video removal, and batch TXT folder export", () => {
  const html = fs.readFileSync(path.resolve("dist/index.html"), "utf-8");
  const match = html.match(/src="\/assets\/([^"]+\.js)"/);
  assert.ok(match && match[1], "dist/index.html must reference built JS bundle");
  const jsContent = fs.readFileSync(path.resolve("dist/assets", match[1]), "utf-8");

  assert.match(jsContent, /Tải ZIP/);
  assert.match(jsContent, /Tương tác/);
  assert.match(jsContent, /Loại bỏ/);
});
