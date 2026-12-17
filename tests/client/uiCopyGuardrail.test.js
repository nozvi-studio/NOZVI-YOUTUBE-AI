import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function collectFiles(dir, extensions) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectFiles(full, extensions));
    } else if (extensions.some((ext) => entry.name.endsWith(ext))) {
      results.push(full);
    }
  }
  return results;
}

function stripCommentsAndImports(source) {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/^\s*import\s+[\s\S]*?from\s+["'][^"']+["'];?/gm, "");
}

function extractStringLiterals(source) {
  const cleaned = stripCommentsAndImports(source);
  const matches = cleaned.match(/(["'`])(?:\\.|(?!\1)[^\\])*\1/g) || [];
  return matches.join("\n");
}

test("All UI components forbid SDLC, roadmap, phase, tech-stack jargon, and decorative badges", () => {
  const componentFiles = [
    ...collectFiles(path.resolve("src/client/components"), [".tsx"]),
    ...collectFiles(path.resolve("src/client/features"), [".tsx"]),
    ...collectFiles(path.resolve("src/client/features"), [".ts"]).filter((f) =>
      f.split(path.sep).includes("hooks")
    ),
  ];
  assert.ok(componentFiles.length > 0);

  const forbiddenUiPatterns = [
    { name: "Phase milestone mention", regex: /\bPhase\s*\d+/i },
    { name: "Roadmap label (Lo trinh)", regex: /Lộ trình/i },
    { name: "Skeleton jargon", regex: /\bSkeleton\b/i },
    { name: "Scaffold jargon", regex: /\bScaffold\b/i },
    { name: "Release milestone jargon", regex: /bản phát hành/i },
    { name: "Future stage deferral jargon", regex: /giai đoạn tiếp theo/i },
    { name: "Unlock-at-phase jargon", regex: /Mở khóa tại/i },
    { name: "Shell frame jargon", regex: /Khung Giao Diện/i },
    { name: "Fake static status panel title", regex: /Trạng thái hệ thống xử lý/i },
    { name: "Fake navigation-ready status", regex: /Sẵn sàng điều hướng/i },
    { name: "Invented English subtitle", regex: /Content Studio/ },
    { name: "Decorative promotional nav badge", regex: /badge\s*:\s*["'](Mới|New|Beta|Hot)["']/i },
    { name: "Supabase infrastructure leak", regex: /\bSupabase\b/i },
    { name: "JWT technical leak", regex: /\bJWT\b/ },
    { name: "Mock service leak", regex: /Mock AuthService/i },
    { name: "Env var leak", regex: /biến môi trường|\.env\b/i },
  ];

  for (const filePath of componentFiles) {
    const raw = fs.readFileSync(filePath, "utf-8");
    const visibleCode = stripCommentsAndImports(raw);
    const relPath = path.relative(process.cwd(), filePath);

    for (const rule of forbiddenUiPatterns) {
      assert.doesNotMatch(
        visibleCode,
        rule.regex,
        `${relPath} violates UI Copy Guardrail (${rule.name}: ${rule.regex})`
      );
    }
  }
});

test("Production client services do not expose internal infrastructure terms in user-facing messages", () => {
  const serviceFiles = [
    ...collectFiles(path.resolve("src/client/services"), [".ts"]),
    ...collectFiles(path.resolve("src/client/features"), [".ts"]).filter((f) =>
      f.split(path.sep).includes("services")
    ),
  ];

  assert.ok(serviceFiles.length > 0);

  const forbiddenMessagePatterns = [
    { name: "Supabase in user message", regex: /Supabase/i },
    { name: "Env var in user message", regex: /biến môi trường/i },
    { name: "Phase mention in user message", regex: /\bPhase\s*\d+/i },
    { name: "Roadmap mention in user message", regex: /Lộ trình/i },
  ];

  for (const filePath of serviceFiles) {
    const raw = fs.readFileSync(filePath, "utf-8");
    const literals = extractStringLiterals(raw);
    const relPath = path.relative(process.cwd(), filePath);

    for (const rule of forbiddenMessagePatterns) {
      assert.doesNotMatch(
        literals,
        rule.regex,
        `${relPath} exposes forbidden engineering term (${rule.name}) in string literal`
      );
    }
  }
});
