import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function collectFiles(dir, predicate = () => true) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === "__pycache__" || entry.name === "node_modules") {
      continue;
    }
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectFiles(full, predicate));
    } else if (predicate(full, entry.name)) {
      out.push(full);
    }
  }
  return out;
}

test("Phase 3 UI enforces Non-Goals: no manual Drive URL input, no SRT preview modal, no SRT/ZIP download", () => {
  const transvoiceFiles = [
    ...collectFiles(
      path.resolve("src/client/features/transvoice"),
      (_full, name) => name.endsWith(".ts") || name.endsWith(".tsx")
    ),
    path.resolve("src/client/components/common/DriveConnectionBar.tsx"),
    path.resolve("src/client/components/ui/uiTokens.ts"),
    path.resolve("src/client/features/settings/components/RenderConfigPanel.tsx"),
  ];
  assert.ok(
    transvoiceFiles.some((f) => f.endsWith("TransVoiceWorkspace.tsx")),
    "TransVoiceWorkspace.tsx must be scanned"
  );

  for (const filePath of transvoiceFiles) {
    const content = fs.readFileSync(filePath, "utf-8");
    const rel = path.relative(process.cwd(), filePath);

    assert.doesNotMatch(
      content,
      /dán link|dán URL|paste.*drive.*url/i,
      `${rel} must not render a manual Google Drive URL paste input`
    );
    assert.doesNotMatch(
      content,
      /Xem trước SRT|Tải tệp SRT|Tải ZIP/i,
      `${rel} must not render SRT preview modal or ZIP download buttons`
    );
    assert.doesNotMatch(
      content,
      /folder lưu|thư mục|tệp/i,
      `${rel} must consistently use "file" and "folder" terminology`
    );
  }
});

test("Zero Mock in src/, backend/app/, and playwright.config.ts: 0 *mock* files and 0 VITE_USE_MOCK_BOUNDARY", () => {
  const srcFiles = collectFiles(path.resolve("src"));
  const backendAppFiles = collectFiles(path.resolve("backend/app"));

  const mockNamedFiles = [...srcFiles, ...backendAppFiles].filter((filePath) =>
    /mock/i.test(path.basename(filePath))
  );
  assert.deepEqual(
    mockNamedFiles.map((f) => path.relative(process.cwd(), f)),
    [],
    "src/ and backend/app/ must contain zero *mock* files"
  );

  const auditedFiles = [
    ...srcFiles.filter((f) => /\.(ts|tsx|js|jsx|css|html)$/.test(f)),
    ...backendAppFiles.filter((f) => f.endsWith(".py")),
    path.resolve("playwright.config.ts"),
  ];

  for (const filePath of auditedFiles) {
    const content = fs.readFileSync(filePath, "utf-8");
    const rel = path.relative(process.cwd(), filePath);
    assert.doesNotMatch(
      content,
      /VITE_USE_MOCK_BOUNDARY/,
      `${rel} must contain zero VITE_USE_MOCK_BOUNDARY references`
    );
    assert.doesNotMatch(
      content,
      /MockLocalUploadController|mockProfileApi|mockTransVoiceApi|mockDrivePickerModal/,
      `${rel} must contain zero mock boundary symbols or imports`
    );
  }
});

test("Production dist bundle excludes all mock boundary code completely (0 bytes)", () => {
  const assetsDir = path.resolve("dist/assets");
  if (!fs.existsSync(assetsDir)) {
    return;
  }
  const jsFiles = fs
    .readdirSync(assetsDir)
    .filter((file) => file.endsWith(".js"));
  assert.ok(jsFiles.length > 0);

  for (const file of jsFiles) {
    const bundle = fs.readFileSync(path.join(assetsDir, file), "utf-8");
    assert.doesNotMatch(
      bundle,
      /__NOZVI_MOCK_TRANSVOICE_BOUNDARY__|__NOZVI_MOCK_DRIVE_PICKER__|VITE_USE_MOCK_BOUNDARY/,
      `Production bundle ${file} must not include any mock boundary code`
    );
  }
});
