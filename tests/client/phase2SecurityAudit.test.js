import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function collectSourceFiles(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectSourceFiles(full));
    } else if (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) {
      results.push(full);
    }
  }
  return results;
}

test("authService.ts contains zero Phase 1 mock backdoors or demo credentials", () => {
  const authServiceContent = fs.readFileSync(
    path.resolve("src/client/services/authService.ts"),
    "utf-8"
  );

  const forbiddenPatterns = [
    /dev@nozvi\.studio/i,
    /123456/,
    /mock-jwt-token-/,
    /createMockSession/,
    /MockAuthService/,
    /MOCK_DEFAULT_USER/,
    /role:\s*["']admin["']/,
  ];

  for (const pattern of forbiddenPatterns) {
    assert.doesNotMatch(
      authServiceContent,
      pattern,
      `authService.ts must not contain ${pattern}`
    );
  }
});

test("Sidebar and TransVoiceWorkspace contain zero Phase 1 scaffold or demo strings", () => {
  const sidebarContent = fs.readFileSync(
    path.resolve("src/client/components/layout/Sidebar.tsx"),
    "utf-8"
  );
  assert.doesNotMatch(sidebarContent, /Phase 1 Scaffold/);
  assert.doesNotMatch(sidebarContent, /dev@nozvi\.studio/i);

  const transVoiceContent = [
    path.resolve("src/client/features/transvoice/components/TransVoiceWorkspace.tsx"),
    ...collectSourceFiles(
      path.resolve("src/client/features/transvoice/components/transVoiceWorkspace")
    ),
    ...collectSourceFiles(path.resolve("src/client/features/transvoice/hooks")),
  ]
    .map((filePath) => fs.readFileSync(filePath, "utf-8"))
    .join("\n");
  assert.doesNotMatch(transVoiceContent, /Khung Giao Diện Shell/);
  assert.doesNotMatch(transVoiceContent, /Mock AuthService/);
  assert.doesNotMatch(transVoiceContent, /Phase 1 Implement/);
  assert.doesNotMatch(transVoiceContent, /Kế hoạch triển khai Phase 1/);
  assert.doesNotMatch(transVoiceContent, /Skeleton Scaffold/);
});

test("All client TypeScript/TSX files comply strictly with Zero Emoji rule", () => {
  const emojiRegex =
    /[\u{1F300}-\u{1F6FF}\u{1F900}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u;

  const files = collectSourceFiles(path.resolve("src/client"));
  assert.ok(files.length > 0);
  for (const filePath of files) {
    const content = fs.readFileSync(filePath, "utf-8");
    assert.equal(
      emojiRegex.test(content),
      false,
      `File ${path.relative(process.cwd(), filePath)} must contain zero emojis`
    );
  }
});
