import type {
  DriveSelectedFolder,
  DriveSelectedVideo,
  IGooglePickerClient,
} from "../types/transvoice.ts";

interface GooglePickerDocument {
  id?: string;
  name?: string;
  sizeBytes?: number;
  mimeType?: string;
  url?: string;
}

interface GooglePickerCallbackData {
  action?: string;
  docs?: GooglePickerDocument[];
}

interface GoogleDocsViewInstance {
  setIncludeFolders(enabled: boolean): GoogleDocsViewInstance;
  setSelectFolderEnabled(enabled: boolean): GoogleDocsViewInstance;
  setMimeTypes(mimeTypes: string): GoogleDocsViewInstance;
}

interface GooglePickerBuilderInstance {
  addView(view: GoogleDocsViewInstance): GooglePickerBuilderInstance;
  enableFeature(feature: unknown): GooglePickerBuilderInstance;
  setAppId(appId: string): GooglePickerBuilderInstance;
  setDeveloperKey(apiKey: string): GooglePickerBuilderInstance;
  setOAuthToken(token: string): GooglePickerBuilderInstance;
  setOrigin(origin: string): GooglePickerBuilderInstance;
  setCallback(callback: (data: GooglePickerCallbackData) => void): GooglePickerBuilderInstance;
  build(): { setVisible(visible: boolean): void };
}

interface GoogleWindowNamespace {
  gapi?: {
    load(name: string, callback: () => void): void;
  };
  google?: {
    picker?: {
      ViewId: {
        DOCS: unknown;
        FOLDERS: unknown;
      };
      Feature: {
        MULTISELECT_ENABLED: unknown;
        SUPPORT_DRIVES: unknown;
      };
      Action: {
        PICKED: string;
        CANCEL: string;
      };
      DocsView: new (viewId: unknown) => GoogleDocsViewInstance;
      PickerBuilder: new () => GooglePickerBuilderInstance;
    };
  };
}

const GOOGLE_API_SCRIPT_URL = "https://apis.google.com/js/api.js";
const GOOGLE_PICKER_LOAD_TIMEOUT_MS = 15000;
const SUPPORTED_VIDEO_MIME_TYPES =
  "video/mp4,video/x-matroska,video/webm,video/quicktime";

let pickerLoadPromise: Promise<void> | null = null;

export function loadGooglePickerApi(): Promise<void> {
  const win = window as unknown as GoogleWindowNamespace;
  if (win.google?.picker) {
    return Promise.resolve();
  }
  if (pickerLoadPromise) {
    return pickerLoadPromise;
  }

  pickerLoadPromise = new Promise<void>((resolve, reject) => {
    let settled = false;
    let injectedScript: HTMLScriptElement | null = null;
    const timeoutId = setTimeout(() => {
      if (settled) return;
      settled = true;
      injectedScript?.remove();
      reject(new Error("Quá thời gian nạp công cụ chọn file Google Drive."));
    }, GOOGLE_PICKER_LOAD_TIMEOUT_MS);

    const finishResolve = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timeoutId);
      resolve();
    };

    const finishReject = (message: string, removeScript = false) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeoutId);
      if (removeScript) {
        injectedScript?.remove();
      }
      reject(new Error(message));
    };

    const loadPickerModule = () => {
      if (!win.gapi) {
        finishReject("Không thể khởi tạo công cụ chọn file Google Drive.");
        return;
      }
      win.gapi.load("picker", () => {
        if (win.google?.picker) {
          finishResolve();
        } else {
          finishReject("Không thể nạp giao diện chọn file Google Drive.");
        }
      });
    };

    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${GOOGLE_API_SCRIPT_URL}"]`
    );
    if (existing) {
      if (win.gapi) {
        loadPickerModule();
      } else {
        existing.addEventListener("load", loadPickerModule, { once: true });
        existing.addEventListener(
          "error",
          () => finishReject("Không thể tải thư viện Google Drive.", true),
          { once: true }
        );
      }
      return;
    }

    const script = document.createElement("script");
    injectedScript = script;
    script.src = GOOGLE_API_SCRIPT_URL;
    script.async = true;
    script.defer = true;
    script.onload = loadPickerModule;
    script.onerror = () =>
      finishReject("Không thể tải thư viện Google Drive.", true);
    document.head.appendChild(script);
  }).catch((err) => {
    pickerLoadPromise = null;
    throw err;
  });

  return pickerLoadPromise;
}

export class BrowserGooglePickerClient implements IGooglePickerClient {
  private readonly developerKey: string;
  private readonly appId: string;

  constructor(
    developerKey = import.meta.env?.VITE_GOOGLE_API_KEY || "",
    appId = import.meta.env?.VITE_GOOGLE_APP_ID || ""
  ) {
    this.developerKey = developerKey.trim();
    this.appId = appId.trim();
  }

  private assertConfigured(): void {
    if (!this.developerKey || !this.appId) {
      throw new Error(
        "Chưa hoàn tất cấu hình Google Drive cho trình duyệt. Vui lòng liên hệ Quản trị viên."
      );
    }
  }

  async pickVideos(pickerToken: string): Promise<DriveSelectedVideo[]> {
    this.assertConfigured();
    await loadGooglePickerApi();
    const pickerApi = (window as unknown as GoogleWindowNamespace).google?.picker;
    if (!pickerApi) {
      throw new Error("Công cụ chọn file Google Drive chưa sẵn sàng.");
    }

    return new Promise<DriveSelectedVideo[]>((resolve) => {
      // Use ViewId.DOCS + setIncludeFolders(true) + setMimeTypes(...) so users can
      // traverse folder trees reliably while selecting one or multiple video files.
      const view = new pickerApi.DocsView(pickerApi.ViewId.DOCS)
        .setIncludeFolders(true)
        .setMimeTypes(SUPPORTED_VIDEO_MIME_TYPES);

      const origin = `${window.location.protocol}//${window.location.host}`;
      const picker = new pickerApi.PickerBuilder()
        .addView(view)
        .enableFeature(pickerApi.Feature.MULTISELECT_ENABLED)
        .enableFeature(pickerApi.Feature.SUPPORT_DRIVES)
        .setAppId(this.appId)
        .setDeveloperKey(this.developerKey)
        .setOAuthToken(pickerToken)
        .setOrigin(origin)
        .setCallback((data) => {
          if (data.action === pickerApi.Action.PICKED && Array.isArray(data.docs)) {
            const selected: DriveSelectedVideo[] = data.docs
              .filter((doc) => typeof doc.id === "string" && doc.id.length > 0)
              .map((doc) => ({
                fileId: String(doc.id),
                fileName: String(doc.name || "video.mp4"),
                fileSize: Number(doc.sizeBytes || 0),
                mimeType: doc.mimeType,
              }));
            resolve(selected);
            return;
          }
          if (data.action === pickerApi.Action.CANCEL) {
            resolve([]);
          }
        })
        .build();

      picker.setVisible(true);
    });
  }

  async pickOutputFolder(
    pickerToken: string
  ): Promise<DriveSelectedFolder | null> {
    this.assertConfigured();
    await loadGooglePickerApi();
    const pickerApi = (window as unknown as GoogleWindowNamespace).google?.picker;
    if (!pickerApi) {
      throw new Error("Công cụ chọn folder đích trên Google Drive chưa sẵn sàng.");
    }

    return new Promise<DriveSelectedFolder | null>((resolve) => {
      const view = new pickerApi.DocsView(pickerApi.ViewId.FOLDERS)
        .setIncludeFolders(true)
        .setSelectFolderEnabled(true)
        .setMimeTypes("application/vnd.google-apps.folder");

      const origin = `${window.location.protocol}//${window.location.host}`;
      const picker = new pickerApi.PickerBuilder()
        .addView(view)
        .enableFeature(pickerApi.Feature.SUPPORT_DRIVES)
        .setAppId(this.appId)
        .setDeveloperKey(this.developerKey)
        .setOAuthToken(pickerToken)
        .setOrigin(origin)
        .setCallback((data) => {
          if (
            data.action === pickerApi.Action.PICKED &&
            Array.isArray(data.docs) &&
            data.docs[0]?.id
          ) {
            const folder = data.docs[0];
            const folderId = String(folder.id);
            resolve({
              folderId,
              folderName: String(folder.name || "Folder Google Drive"),
              folderLink:
                folder.url ||
                `https://drive.google.com/drive/folders/${folderId}`,
            });
            return;
          }
          if (data.action === pickerApi.Action.CANCEL) {
            resolve(null);
          }
        })
        .build();

      picker.setVisible(true);
    });
  }
}

export const googlePickerClient: IGooglePickerClient =
  new BrowserGooglePickerClient();
