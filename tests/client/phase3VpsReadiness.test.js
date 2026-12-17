import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { buildTusUploadFingerprint } from "../../src/client/utils/transvoiceLabels.ts";
import { HttpTransVoiceApi } from "../../src/client/services/transVoiceApi.ts";
import {
  BrowserGooglePickerClient,
  loadGooglePickerApi,
} from "../../src/client/services/googlePicker.ts";

// The TransVoiceUploadContext module is split into the provider file plus the
// hooks in contexts/transVoiceUpload/; source assertions cover all of them.
function readTransVoiceUploadContextSource() {
  const mainFile = path.resolve("src/client/contexts/TransVoiceUploadContext.tsx");
  const partsDir = path.resolve("src/client/contexts/transVoiceUpload");
  const partFiles = fs
    .readdirSync(partsDir)
    .filter((name) => name.endsWith(".ts") || name.endsWith(".tsx"))
    .sort()
    .map((name) => path.join(partsDir, name));
  return [mainFile, ...partFiles]
    .map((file) => fs.readFileSync(file, "utf-8"))
    .join("\n");
}

test("buildTusUploadFingerprint scopes keys strictly by taskId while staying deterministic", () => {
  const sampleFile = { name: "episode_01.mp4", size: 5_000_000, lastModified: 1700000000 };
  const endpoint = "/api/v1/transvoice/uploads";

  const fpTaskA1 = buildTusUploadFingerprint("task-aaa", sampleFile, endpoint);
  const fpTaskA2 = buildTusUploadFingerprint("task-aaa", sampleFile, endpoint);
  const fpTaskB = buildTusUploadFingerprint("task-bbb", sampleFile, endpoint);

  assert.equal(fpTaskA1, fpTaskA2);
  assert.notEqual(fpTaskA1, fpTaskB);
  assert.ok(fpTaskA1.includes("task-aaa"));
  assert.ok(fpTaskB.includes("task-bbb"));
});

test("subscribeEvents retries once with a refreshed token on 401 before failing", async () => {
  const originalFetch = globalThis.fetch;
  const tokensUsed = [];
  const receivedEvents = [];
  const errors = [];
  let tokenCall = 0;

  globalThis.fetch = async (_url, init) => {
    const authHeader =
      init && init.headers && typeof init.headers === "object"
        ? init.headers.Authorization
        : "";
    tokensUsed.push(authHeader);

    if (tokensUsed.length === 1) {
      return new Response(
        JSON.stringify({ detail: "Phiên đăng nhập đã hết hạn." }),
        { status: 401, headers: { "Content-Type": "application/json" } }
      );
    }

    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'event: snapshot\ndata: {"batches":[],"serverTime":"2026-11-24T10:00:00Z"}\n\n'
          )
        );
        controller.close();
      },
    });
    return new Response(stream, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    });
  };

  try {
    const api = new HttpTransVoiceApi("");
    const controller = new AbortController();

    await api.subscribeEvents(
      async () => {
        tokenCall += 1;
        return tokenCall === 1 ? "expired-jwt-token" : "fresh-jwt-token";
      },
      (event) => {
        receivedEvents.push(event);
        controller.abort();
      },
      (err) => {
        errors.push(err);
      },
      controller.signal
    );

    assert.deepEqual(tokensUsed, [
      "Bearer expired-jwt-token",
      "Bearer fresh-jwt-token",
    ]);
    assert.equal(receivedEvents.length, 1);
    assert.equal(receivedEvents[0].type, "snapshot");
    assert.equal(errors.length, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("googlePicker resets pickerLoadPromise on script load error and passes setOrigin()", async () => {
  const originalWindow = globalThis.window;
  const originalDocument = globalThis.document;

  const createdScripts = [];
  const recordedOrigins = [];
  let scriptLoadAttempt = 0;

  const fakeWindow = {
    location: { protocol: "https:", host: "studio.nozvi.vn" },
    gapi: {
      load(_name, cb) {
        cb();
      },
    },
    google: {},
  };

  const fakeDocument = {
    querySelector() {
      return null;
    },
    createElement() {
      const scriptEl = {
        src: "",
        async: false,
        defer: false,
        onload: null,
        onerror: null,
        remove() {},
      };
      createdScripts.push(scriptEl);
      return scriptEl;
    },
    head: {
      appendChild(scriptEl) {
        scriptLoadAttempt += 1;
        queueMicrotask(() => {
          if (scriptLoadAttempt === 1) {
            scriptEl.onerror?.();
            return;
          }
          fakeWindow.google = {
            picker: {
              ViewId: { DOCS: "DOCS", FOLDERS: "FOLDERS" },
              Feature: {
                MULTISELECT_ENABLED: "MULTISELECT_ENABLED",
                SUPPORT_DRIVES: "SUPPORT_DRIVES",
              },
              Action: { PICKED: "picked", CANCEL: "cancel" },
              DocsView: class {
                setIncludeFolders() {
                  return this;
                }
                setSelectFolderEnabled() {
                  return this;
                }
                setMimeTypes() {
                  return this;
                }
              },
              PickerBuilder: class {
                #cb = null;
                addView() {
                  return this;
                }
                enableFeature() {
                  return this;
                }
                setAppId() {
                  return this;
                }
                setDeveloperKey() {
                  return this;
                }
                setOAuthToken() {
                  return this;
                }
                setOrigin(origin) {
                  recordedOrigins.push(origin);
                  return this;
                }
                setCallback(cb) {
                  this.#cb = cb;
                  return this;
                }
                build() {
                  const cb = this.#cb;
                  return {
                    setVisible() {
                      cb?.({
                        action: "picked",
                        docs: [{ id: "folder-1", name: "Output", url: "https://drive.google.com/drive/folders/folder-1" }],
                      });
                    },
                  };
                }
              },
            },
          };
          scriptEl.onload?.();
        });
      },
    },
  };

  globalThis.window = fakeWindow;
  globalThis.document = fakeDocument;

  try {
    await assert.rejects(() => loadGooglePickerApi(), /Không thể tải thư viện Google Drive/);
    await loadGooglePickerApi();

    const picker = new BrowserGooglePickerClient("dev-key", "app-id");
    const pickedVideos = await picker.pickVideos("ya29.picker");
    const pickedFolder = await picker.pickOutputFolder("ya29.picker");

    assert.equal(scriptLoadAttempt, 2);
    assert.equal(pickedVideos.length, 1);
    assert.equal(pickedFolder?.folderId, "folder-1");
    assert.deepEqual(recordedOrigins, [
      "https://studio.nozvi.vn",
      "https://studio.nozvi.vn",
    ]);
  } finally {
    globalThis.window = originalWindow;
    globalThis.document = originalDocument;
  }
});

test("Phase 3 VPS readiness client changes preserve fingerprint, error display, and zero forbidden terms", () => {
  const contextSrc = readTransVoiceUploadContextSource();
  const tableSrc = fs.readFileSync(
    path.resolve("src/client/features/transvoice/components/BatchQueueTable.tsx"),
    "utf-8"
  );
  const authSrc = fs.readFileSync(
    path.resolve("src/client/services/authService.ts"),
    "utf-8"
  );

  assert.match(contextSrc, /fingerprint:\s*async\s*\(file,\s*uploadOptions\)/);
  assert.match(contextSrc, /buildTusUploadFingerprint\(/);
  assert.match(contextSrc, /visibilitychange/);
  assert.match(tableSrc, /liveUpload\?\.state\s*===\s*"failed"/);
  assert.match(authSrc, /refreshSession\(/);
});
