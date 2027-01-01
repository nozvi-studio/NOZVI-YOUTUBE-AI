import type { Page, Route } from "@playwright/test";

const GB = 1024 * 1024 * 1024;

interface E2EProfile {
  id: string;
  email: string;
  fullName: string;
  role: "admin" | "member";
  isActive: boolean;
  createdAt: string;
}

const E2E_PROFILES: Record<"admin" | "member", E2EProfile> = {
  admin: {
    id: "00000000-0000-4000-8000-000000000001",
    email: "admin@nozvi.studio",
    fullName: "Nguyễn Minh Anh",
    role: "admin",
    isActive: true,
    createdAt: "2026-11-22T09:00:00Z",
  },
  member: {
    id: "00000000-0000-4000-8000-000000000002",
    email: "member@nozvi.studio",
    fullName: "Trần Quốc Bảo",
    role: "member",
    isActive: true,
    createdAt: "2026-11-22T09:05:00Z",
  },
};

function toBase64Url(obj: unknown): string {
  return Buffer.from(JSON.stringify(obj))
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function mintFakeJwt(email: string, userId: string): string {
  const nowSec = Math.floor(Date.now() / 1000);
  const header = toBase64Url({ alg: "HS256", typ: "JWT" });
  const payload = toBase64Url({
    sub: userId,
    email,
    aud: "authenticated",
    role: "authenticated",
    iat: nowSec,
    exp: nowSec + 3600,
  });
  return `${header}.${payload}.e2e-signature`;
}

function extractEmailFromAuthHeader(headerValue: string | undefined): string {
  if (!headerValue) return "";
  const token = headerValue.replace(/^Bearer\s+/i, "").trim();
  const parts = token.split(".");
  if (parts.length < 2) return "";
  try {
    const json = Buffer.from(parts[1], "base64url").toString("utf-8");
    const parsed = JSON.parse(json) as { email?: string };
    return (parsed.email || "").toLowerCase();
  } catch {
    return "";
  }
}

function decodeTusMetadata(rawHeader: string | undefined): Record<string, string> {
  const result: Record<string, string> = {};
  if (!rawHeader) return result;
  for (const entry of rawHeader.split(",")) {
    const trimmed = entry.trim();
    if (!trimmed) continue;
    const [key, b64] = trimmed.split(" ");
    if (key && b64) {
      try {
        result[key.trim()] = Buffer.from(b64.trim(), "base64").toString("utf-8");
      } catch {
        // ignore invalid base64
      }
    }
  }
  return result;
}

function deriveBatchStatus(statuses: string[]): string {
  if (statuses.length === 0) return "queued";
  if (statuses.every((s) => s === "completed")) return "completed";
  if (statuses.every((s) => s === "cancelled")) return "cancelled";
  if (statuses.every((s) => s === "failed")) return "failed";
  if (
    statuses.some((s) =>
      ["downloading", "extracting", "transcribing", "uploading_output"].includes(s)
    )
  ) {
    return "processing";
  }
  if (statuses.some((s) => s === "uploading")) return "uploading";
  if (statuses.some((s) => s === "queued")) {
    return statuses.some((s) => s === "completed" || s === "failed")
      ? "processing"
      : "queued";
  }
  if (
    statuses.some((s) => s === "failed") &&
    statuses.some((s) => s === "completed")
  ) {
    return "partial_failed";
  }
  if (statuses.some((s) => s === "failed")) return "failed";
  return "completed";
}

export async function installGooglePickerStub(page: Page): Promise<void> {
  const batch1Docs = [
    {
      id: "1DriveVideoBatchOne001",
      name: "Tap_01_Phong_Van_Chuyen_Sau.mp4",
      sizeBytes: Math.round(13.4 * GB),
      mimeType: "video/mp4",
    },
    {
      id: "1DriveVideoBatchOne002",
      name: "Tap_02_Phan_Tich_Kenh.mp4",
      sizeBytes: Math.round(14.2 * GB),
      mimeType: "video/mp4",
    },
    {
      id: "1DriveVideoBatchOne003",
      name: "Tap_03_Toa_Dam_San_Xuat.mp4",
      sizeBytes: Math.round(12.8 * GB),
      mimeType: "video/mp4",
    },
    {
      id: "1DriveVideoBatchOne004",
      name: "Tap_04_Hau_Truong_Studio.mp4",
      sizeBytes: Math.round(14.6 * GB),
      mimeType: "video/mp4",
    },
    {
      id: "1DriveVideoBatchOne005",
      name: "Tap_05_Tong_Hop_Du_Lieu.mp4",
      sizeBytes: Math.round(13.1 * GB),
      mimeType: "video/mp4",
    },
  ];

  const batch2Docs = [
    {
      id: "1DriveVideoBatchTwo001",
      name: "Tap_06_Ky_Nang_Bien_Tap.mp4",
      sizeBytes: Math.round(12.5 * GB),
      mimeType: "video/mp4",
    },
    {
      id: "1DriveVideoBatchTwo002",
      name: "Tap_07_Chien_Luoc_Noi_Dung.mp4",
      sizeBytes: Math.round(14.1 * GB),
      mimeType: "video/mp4",
    },
  ];

  const folderQueue = [
    {
      id: "1RootOutputFolderThang11",
      name: "SRT_Output_Thang_11",
      url: "https://drive.google.com/drive/folders/1RootOutputFolderThang11",
    },
    {
      id: "1PerVideoOutputFolder01",
      name: "SRT_Tap_Rieng_01",
      url: "https://drive.google.com/drive/folders/1PerVideoOutputFolder01",
    },
    {
      id: "1PerVideoOutputFolder02",
      name: "SRT_Tap_Rieng_02",
      url: "https://drive.google.com/drive/folders/1PerVideoOutputFolder02",
    },
  ];

  await page.addInitScript(
    ({ videoQueues, folders }) => {
      const state = {
        videoIndex: 0,
        folderIndex: 0,
      };

      class FakeDocsView {
        viewId: string;
        constructor(viewId: string) {
          this.viewId = viewId;
        }
        setIncludeFolders() {
          return this;
        }
        setSelectFolderEnabled() {
          return this;
        }
        setMimeTypes() {
          return this;
        }
      }

      class FakePickerBuilder {
        private viewId = "DOCS";
        private cb: ((data: { action: string; docs: unknown[] }) => void) | null = null;

        addView(view: FakeDocsView) {
          this.viewId = view.viewId;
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
        setOrigin() {
          return this;
        }
        setCallback(cb: (data: { action: string; docs: unknown[] }) => void) {
          this.cb = cb;
          return this;
        }
        build() {
          const currentView = this.viewId;
          const callback = this.cb;
          return {
            setVisible(visible: boolean) {
              if (!visible || !callback) return;
              setTimeout(() => {
                if (currentView === "FOLDERS") {
                  const pickedFolder =
                    folders[state.folderIndex % folders.length];
                  state.folderIndex += 1;
                  callback({ action: "picked", docs: [pickedFolder] });
                } else {
                  const pickedVideos =
                    videoQueues[state.videoIndex % videoQueues.length];
                  state.videoIndex += 1;
                  callback({ action: "picked", docs: pickedVideos });
                }
              }, 20);
            },
          };
        }
      }

      (window as unknown as Record<string, unknown>).gapi = {
        load(_name: string, onReady: () => void) {
          onReady();
        },
      };
      (window as unknown as Record<string, unknown>).google = {
        picker: {
          ViewId: { DOCS: "DOCS", FOLDERS: "FOLDERS" },
          Feature: {
            MULTISELECT_ENABLED: "MULTISELECT_ENABLED",
            SUPPORT_DRIVES: "SUPPORT_DRIVES",
          },
          Action: { PICKED: "picked", CANCEL: "cancel" },
          DocsView: FakeDocsView,
          PickerBuilder: FakePickerBuilder,
        },
      };
    },
    { videoQueues: [batch1Docs, batch2Docs], folders: folderQueue }
  );
}

export async function installApiRouteHarness(page: Page) {
  let driveStatus: {
    connected: boolean;
    googleEmail: string | null;
    status: "active" | "revoked" | "error" | null;
    connectedAt: string | null;
  } = {
    connected: false,
    googleEmail: null,
    status: null,
    connectedAt: null,
  };

  interface TaskRecord {
    id: string;
    batchId: string;
    fileName: string;
    fileSize: number;
    duration: number | null;
    sourceType: "gdrive" | "upload";
    sourceDriveFileId: string | null;
    targetOutputFolderId: string;
    createVideoSubfolder: boolean;
    resolvedOutputFolderId: string | null;
    outputSrtDriveFileId: string | null;
    outputDriveWebLink: string | null;
    status: string;
    progressPct: number;
    attempts: number;
    maxAttempts: number;
    errorCode: string | null;
    errorMessage: string | null;
    createdAt: string;
    updatedAt: string;
  }

  interface BatchRecord {
    id: string;
    totalFiles: number;
    outputMode: "batch_root" | "per_video";
    defaultOutputFolderId: string | null;
    defaultOutputFolderName: string | null;
    defaultOutputFolderLink: string | null;
    status: string;
    createdAt: string;
    updatedAt: string;
    tasks: TaskRecord[];
  }

  const batches: BatchRecord[] = [];
  const tusUploads = new Map<
    string,
    { taskId: string; size: number; offset: number }
  >();
  let seq = 1;

  const nextUuid = (prefix: string) =>
    `${prefix}-4000-8000-0000-${String(seq++).padStart(12, "0")}`;

  const findTask = (taskId: string) => {
    for (const batch of batches) {
      const task = batch.tasks.find((t) => t.id === taskId);
      if (task) return { batch, task };
    }
    return null;
  };

  const updateTask = (taskId: string, patch: Partial<TaskRecord>) => {
    const found = findTask(taskId);
    if (!found) return null;
    const now = new Date().toISOString();
    Object.assign(found.task, patch, { updatedAt: now });
    found.batch.status = deriveBatchStatus(found.batch.tasks.map((t) => t.status));
    found.batch.updatedAt = now;
    return found.task;
  };

  // 0. Fallback for every other API call, so no request reaches a real backend.
  // Registered first: Playwright checks the most recently added route first.
  const emptyReads: Record<string, unknown> = {
    "/api/v1/markets": [],
    "/api/v1/markets/config": {
      ttsProvider: "omnivoice",
      omnivoiceApiUrl: "",
      hasOmnivoiceApiKey: false,
      hasGeminiApiKey: false,
      geminiTtsModel: "",
      ttsConcurrency: 3,
      translationPromptTemplate: "",
      defaultTranslationPromptTemplate: "",
      translationProvider: "anthropic",
      translationModel: "e2e-model",
      updatedAt: "2026-11-22T09:00:00Z",
    },
    "/api/v1/markets/tts-provider": {
      provider: "omnivoice",
      isSaved: false,
      options: [{ id: "omnivoice", ready: true }],
      vinaLanguages: {},
    },
    "/api/v1/markets/usage/daily": { days: [] },
    "/api/v1/tts/states": { states: {} },
    "/api/v1/render/jobs": { jobs: {} },
    "/api/v1/render/capabilities": { bundledFonts: [] },
    "/api/v1/auth/me/asr": {},
  };
  await page.route("**/api/v1/**", async (route: Route) => {
    const { pathname } = new URL(route.request().url());
    const known = route.request().method() === "GET" && pathname in emptyReads;
    await route.fulfill({
      status: known ? 200 : 404,
      json: known ? emptyReads[pathname] : { detail: "Not Found" },
    });
  });

  await page.route("**/api/v1/auth/me/activity", (route: Route) =>
    route.fulfill({ status: route.request().method() === "POST" ? 204 : 405 })
  );

  // 1. Intercept Supabase GoTrue Auth requests
  await page.route("**/auth/v1/**", async (route: Route) => {
    const req = route.request();
    const url = req.url();
    const method = req.method();

    if (url.includes("/token") && method === "POST") {
      const body = (req.postDataJSON() || {}) as { email?: string };
      const email = (body.email || "").trim().toLowerCase();
      const profile =
        email === "member@nozvi.studio" || email === "loading@nozvi.studio"
          ? E2E_PROFILES.member
          : E2E_PROFILES.admin;
      const accessToken = mintFakeJwt(email, profile.id);
      const nowSec = Math.floor(Date.now() / 1000);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: accessToken,
          token_type: "bearer",
          expires_in: 3600,
          expires_at: nowSec + 3600,
          refresh_token: `fake-refresh-${email}`,
          user: {
            id: profile.id,
            aud: "authenticated",
            role: "authenticated",
            email,
            email_confirmed_at: "2026-11-22T09:00:00Z",
            app_metadata: { provider: "email", providers: ["email"] },
            user_metadata: {},
            created_at: "2026-11-22T09:00:00Z",
            updated_at: "2026-11-22T09:00:00Z",
          },
        }),
      });
      return;
    }

    if (url.includes("/logout") && method === "POST") {
      await route.fulfill({ status: 204, body: "" });
      return;
    }

    if (url.includes("/user")) {
      const email = extractEmailFromAuthHeader(req.headers()["authorization"]);
      const profile =
        email === "member@nozvi.studio" || email === "loading@nozvi.studio"
          ? E2E_PROFILES.member
          : E2E_PROFILES.admin;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: profile.id,
          aud: "authenticated",
          role: "authenticated",
          email: email || profile.email,
        }),
      });
      return;
    }

    await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });

  // 2. Intercept /api/v1/auth/me
  await page.route("**/api/v1/auth/me", async (route: Route) => {
    const email = extractEmailFromAuthHeader(
      route.request().headers()["authorization"]
    );
    if (!email) {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
        }),
      });
      return;
    }
    if (email === "inactive@nozvi.studio") {
      await route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "Tài khoản chưa được kích hoạt hoặc đã bị vô hiệu hóa.",
        }),
      });
      return;
    }
    if (email === "loading@nozvi.studio") {
      await new Promise((resolve) => setTimeout(resolve, 900));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(E2E_PROFILES.member),
      });
      return;
    }
    if (email === "member@nozvi.studio") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(E2E_PROFILES.member),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(E2E_PROFILES.admin),
    });
  });

  // 3. Intercept /api/v1/drive/*
  await page.route("**/api/v1/drive/**", async (route: Route) => {
    const req = route.request();
    const pathname = new URL(req.url()).pathname;
    const method = req.method();

    if (pathname.endsWith("/status") && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(driveStatus),
      });
      return;
    }

    if (pathname.endsWith("/oauth/start") && method === "POST") {
      driveStatus = {
        connected: true,
        googleEmail: "editor@nozvi.studio",
        status: "active",
        connectedAt: new Date().toISOString(),
      };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authUrl: "/?workspace=transvoice&drive_connected=1",
        }),
      });
      return;
    }

    if (pathname.endsWith("/picker-token") && method === "POST") {
      if (!driveStatus.connected || !driveStatus.googleEmail) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({
            detail: "Tài khoản chưa kết nối Google Drive.",
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          accessToken: "e2e-short-lived-picker-token",
          expiresIn: 3600,
          googleEmail: driveStatus.googleEmail,
        }),
      });
      return;
    }

    if (pathname.endsWith("/connection") && method === "DELETE") {
      driveStatus = {
        connected: false,
        googleEmail: null,
        status: null,
        connectedAt: null,
      };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ disconnected: true }),
      });
      return;
    }

    await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Not Found" }) });
  });

  // 4. Intercept /api/v1/transvoice/* (REST + SSE + TUS v1.0.0)
  await page.route("**/api/v1/transvoice/**", async (route: Route) => {
    const req = route.request();
    const urlObj = new URL(req.url());
    const pathname = urlObj.pathname;
    const method = req.method();

    // SSE stream
    if (pathname.endsWith("/events") && method === "GET") {
      const snapshotPayload = JSON.stringify({
        type: "snapshot",
        batches,
        serverTime: new Date().toISOString(),
      });
      await route.fulfill({
        status: 200,
        headers: {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache, no-transform",
          "X-Accel-Buffering": "no",
        },
        body: `event: snapshot\ndata: ${snapshotPayload}\n\n`,
      });
      return;
    }

    // TUS v1.0.0 collection POST
    if (
      (pathname.endsWith("/uploads") || pathname.endsWith("/uploads/")) &&
      method === "POST"
    ) {
      const headers = req.headers();
      const metadata = decodeTusMetadata(headers["upload-metadata"]);
      const size = Number(headers["upload-length"] || "0");
      const uploadId = `tus-${seq++}`;
      tusUploads.set(uploadId, {
        taskId: metadata.taskId || "",
        size,
        offset: 0,
      });
      await route.fulfill({
        status: 201,
        headers: {
          Location: `${urlObj.origin}/api/v1/transvoice/uploads/${uploadId}`,
          "Tus-Resumable": "1.0.0",
          "Upload-Offset": "0",
          "Access-Control-Expose-Headers":
            "Location, Upload-Offset, Upload-Length, Tus-Resumable",
        },
        body: "",
      });
      return;
    }

    // TUS v1.0.0 item HEAD/PATCH/DELETE
    const tusMatch = pathname.match(/\/uploads\/([^/]+)$/);
    if (tusMatch) {
      const uploadId = tusMatch[1];
      const rec = tusUploads.get(uploadId);
      if (method === "HEAD") {
        await route.fulfill({
          status: rec ? 200 : 404,
          headers: {
            "Tus-Resumable": "1.0.0",
            "Upload-Offset": String(rec?.offset ?? 0),
            "Upload-Length": String(rec?.size ?? 0),
          },
          body: "",
        });
        return;
      }
      if (method === "PATCH") {
        const bodyBuf = req.postDataBuffer();
        const chunkLen = bodyBuf ? bodyBuf.length : 0;
        await new Promise((resolve) => setTimeout(resolve, 350));
        if (rec) {
          rec.offset = Math.min(rec.size || chunkLen, rec.offset + chunkLen);
          const isComplete = rec.offset >= rec.size;
          const pct =
            rec.size > 0
              ? Math.min(30, Math.round((rec.offset / rec.size) * 30))
              : 30;
          updateTask(rec.taskId, {
            status: isComplete ? "queued" : "uploading",
            progressPct: isComplete ? 30 : pct,
          });
          if (isComplete) {
            setTimeout(() => {
              const found = findTask(rec.taskId);
              if (!found || found.task.status === "cancelled") return;
              updateTask(rec.taskId, { status: "extracting", progressPct: 35 });
            }, 300);
          }
        }
        await route.fulfill({
          status: 204,
          headers: {
            "Tus-Resumable": "1.0.0",
            "Upload-Offset": String(rec?.offset ?? chunkLen),
          },
          body: "",
        });
        return;
      }
      if (method === "DELETE") {
        tusUploads.delete(uploadId);
        await route.fulfill({ status: 204, body: "" });
        return;
      }
    }

    if (pathname.endsWith("/monitoring") && method === "GET") {
      await route.fulfill({ json: { activeJobs: [] } });
      return;
    }

    if (pathname.endsWith("/job-runs") && method === "GET") {
      await route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20 } });
      return;
    }

    // List batches
    if (pathname.endsWith("/batches") && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(batches),
      });
      return;
    }

    // Create Drive batch
    if (pathname.endsWith("/batches/drive") && method === "POST") {
      const payload = req.postDataJSON() as {
        outputMode: "batch_root" | "per_video";
        defaultOutputFolderId: string | null;
        defaultOutputFolderName: string | null;
        defaultOutputFolderLink: string | null;
        files: Array<{
          fileId: string;
          fileName: string;
          fileSize: number;
          targetOutputFolderId?: string | null;
        }>;
      };
      const now = new Date().toISOString();
      const batchId = nextUuid("b3000000");
      const createSub = payload.outputMode === "batch_root";

      const tasks: TaskRecord[] = payload.files.map((item) => ({
        id: nextUuid("t3000000"),
        batchId,
        fileName: item.fileName,
        fileSize: item.fileSize,
        duration: null,
        sourceType: "gdrive",
        sourceDriveFileId: item.fileId,
        targetOutputFolderId:
          item.targetOutputFolderId || payload.defaultOutputFolderId || "",
        createVideoSubfolder: createSub,
        resolvedOutputFolderId: null,
        outputSrtDriveFileId: null,
        outputDriveWebLink: null,
        status: "queued",
        progressPct: 0,
        attempts: 0,
        maxAttempts: 3,
        errorCode: null,
        errorMessage: null,
        createdAt: now,
        updatedAt: now,
      }));

      const batch: BatchRecord = {
        id: batchId,
        totalFiles: tasks.length,
        outputMode: payload.outputMode,
        defaultOutputFolderId: payload.defaultOutputFolderId,
        defaultOutputFolderName: payload.defaultOutputFolderName,
        defaultOutputFolderLink: payload.defaultOutputFolderLink,
        status: "queued",
        createdAt: now,
        updatedAt: now,
        tasks,
      };
      batches.unshift(batch);

      // Simulate worker progression delivered via SSE snapshot updates
      tasks.forEach((task, idx) => {
        if (idx === 0) {
          setTimeout(() => {
            if (task.status === "cancelled") return;
            const resolvedId = task.createVideoSubfolder
              ? `1SubFolder_${task.id.slice(0, 8)}`
              : task.targetOutputFolderId;
            updateTask(task.id, {
              status: "completed",
              progressPct: 100,
              duration: 6180,
              resolvedOutputFolderId: resolvedId,
              outputSrtDriveFileId: `1SrtFile_${task.id.slice(0, 8)}`,
              outputDriveWebLink: `https://drive.google.com/drive/folders/${resolvedId}`,
            });
          }, 450);
        } else if (idx === 1 && tasks.length >= 2) {
          setTimeout(() => {
            if (task.status === "cancelled") return;
            updateTask(task.id, {
              status: "failed",
              progressPct: 35,
              attempts: 1,
              errorCode: "whisper_failed",
              errorMessage:
                "Kết nối nhận diện giọng nói bị gián đoạn tạm thời. Vui lòng bấm Thử lại.",
            });
          }, 400);
        } else if (idx === 2) {
          setTimeout(() => {
            if (task.status === "cancelled") return;
            updateTask(task.id, {
              status: "transcribing",
              progressPct: 54,
              duration: 5820,
            });
          }, 300);
        }
      });

      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify(batch),
      });
      return;
    }

    // Init local upload batch
    if (pathname.endsWith("/batches/upload/init") && method === "POST") {
      const payload = req.postDataJSON() as {
        outputMode: "batch_root" | "per_video";
        defaultOutputFolderId: string | null;
        defaultOutputFolderName: string | null;
        defaultOutputFolderLink: string | null;
        files: Array<{
          fileName: string;
          fileSize: number;
          targetOutputFolderId?: string | null;
        }>;
      };
      const now = new Date().toISOString();
      const batchId = nextUuid("b4000000");
      const createSub = payload.outputMode === "batch_root";
      const tasks: TaskRecord[] = payload.files.map((item) => ({
        id: nextUuid("t4000000"),
        batchId,
        fileName: item.fileName,
        fileSize: item.fileSize,
        duration: null,
        sourceType: "upload",
        sourceDriveFileId: null,
        targetOutputFolderId:
          item.targetOutputFolderId || payload.defaultOutputFolderId || "",
        createVideoSubfolder: createSub,
        resolvedOutputFolderId: null,
        outputSrtDriveFileId: null,
        outputDriveWebLink: null,
        status: "uploading",
        progressPct: 0,
        attempts: 0,
        maxAttempts: 3,
        errorCode: null,
        errorMessage: null,
        createdAt: now,
        updatedAt: now,
      }));
      const batch: BatchRecord = {
        id: batchId,
        totalFiles: tasks.length,
        outputMode: payload.outputMode,
        defaultOutputFolderId: payload.defaultOutputFolderId,
        defaultOutputFolderName: payload.defaultOutputFolderName,
        defaultOutputFolderLink: payload.defaultOutputFolderLink,
        status: "uploading",
        createdAt: now,
        updatedAt: now,
        tasks,
      };
      batches.unshift(batch);

      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          batch,
          tusEndpoint: "/api/v1/transvoice/uploads",
        }),
      });
      return;
    }

    // Cancel task
    const cancelMatch = pathname.match(/\/tasks\/([^/]+)\/cancel$/);
    if (cancelMatch && method === "POST") {
      const found = findTask(cancelMatch[1]);
      if (!found) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Không tìm thấy tác vụ video này." }),
        });
        return;
      }
      if (found.task.status === "completed") {
        await route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            detail: "Tác vụ đã hoàn tất tạo phụ đề SRT và không thể hủy.",
          }),
        });
        return;
      }
      const updated = updateTask(cancelMatch[1], {
        status: "cancelled",
        errorCode: null,
        errorMessage: null,
      });
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(updated),
      });
      return;
    }

    // Retry task
    const retryMatch = pathname.match(/\/tasks\/([^/]+)\/retry$/);
    if (retryMatch && method === "POST") {
      const taskId = retryMatch[1];
      const updated = updateTask(taskId, {
        status: "queued",
        progressPct: 0,
        attempts: 0,
        errorCode: null,
        errorMessage: null,
      });
      if (!updated) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Không tìm thấy tác vụ video này." }),
        });
        return;
      }
      setTimeout(() => {
        const found = findTask(taskId);
        if (!found || found.task.status === "cancelled") return;
        const resolvedId = found.task.createVideoSubfolder
          ? `1SubFolder_${taskId.slice(0, 8)}`
          : found.task.targetOutputFolderId;
        updateTask(taskId, {
          status: "completed",
          progressPct: 100,
          resolvedOutputFolderId: resolvedId,
          outputSrtDriveFileId: `1SrtRetry_${taskId.slice(0, 8)}`,
          outputDriveWebLink: `https://drive.google.com/drive/folders/${resolvedId}`,
        });
      }, 450);

      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify(updated),
      });
      return;
    }

    await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Not Found" }) });
  });
}
