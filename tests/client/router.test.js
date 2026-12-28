import assert from "node:assert/strict";
import test from "node:test";
import { buildRoutePath, parseAppRoute } from "../../src/client/utils/router.ts";

test("parseAppRoute maps clean URL paths to workspace and pipeline step", () => {
  assert.deepEqual(parseAppRoute("/"), { workspace: "transvoice", pipelineStep: 1 });
  assert.deepEqual(parseAppRoute("/", "?workspace=research"), {
    workspace: "research",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/research"), {
    workspace: "research",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/srt"), {
    workspace: "transvoice",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/translate"), {
    workspace: "transvoice",
    pipelineStep: 2,
  });
  assert.deepEqual(parseAppRoute("/translate-srt"), {
    workspace: "srt-translate",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/tts"), {
    workspace: "transvoice",
    pipelineStep: 3,
  });
  assert.deepEqual(parseAppRoute("/render"), {
    workspace: "transvoice",
    pipelineStep: 4,
  });
  assert.deepEqual(parseAppRoute("/markets"), {
    workspace: "markets",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/logs"), {
    workspace: "logs",
    pipelineStep: 1,
  });
  assert.deepEqual(parseAppRoute("/settings"), {
    workspace: "settings",
    pipelineStep: 1,
  });
});

test("parseAppRoute preserves Google Drive OAuth callback query compatibility", () => {
  assert.deepEqual(
    parseAppRoute("/", "?workspace=transvoice&drive_connected=1"),
    { workspace: "transvoice", pipelineStep: 1 }
  );
  assert.deepEqual(parseAppRoute("/", "?drive_error=access_denied"), {
    workspace: "transvoice",
    pipelineStep: 1,
  });
});

test("buildRoutePath builds canonical paths for all workspaces and pipeline steps", () => {
  assert.equal(buildRoutePath("research"), "/research");
  assert.equal(buildRoutePath("transvoice", 1), "/srt");
  assert.equal(buildRoutePath("transvoice", 2), "/translate");
  assert.equal(buildRoutePath("transvoice", 3), "/tts");
  assert.equal(buildRoutePath("transvoice", 4), "/render");
  assert.equal(buildRoutePath("srt-translate"), "/translate-srt");
  assert.equal(buildRoutePath("markets"), "/markets");
  assert.equal(buildRoutePath("logs"), "/logs");
  assert.equal(buildRoutePath("settings"), "/settings");
});
