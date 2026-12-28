import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useAuth } from "./AuthContext.tsx";
import type {
  ActiveTusUpload,
  DriveConnectionStatus,
  DubBatch,
} from "../types/transvoice.ts";
import {
  TransVoiceHttpError,
  transVoiceApi,
} from "../services/transVoiceApi.ts";
import { applyTransVoiceSseEvent } from "../utils/transvoiceLabels.ts";
import {
  isDriveRevokedConflict,
  mapDriveCallbackError,
} from "../utils/transvoiceHelpers.ts";
import type {
  TransVoiceActionsContextValue,
  TransVoiceLiveUploadsContextValue,
  TransVoiceStateContextValue,
  TransVoiceUploadContextValue,
} from "./transVoiceUpload/types.ts";
import { DEFAULT_DRIVE_STATUS } from "./transVoiceUpload/constants.ts";
import { useTransVoiceEventListeners } from "./transVoiceUpload/useTransVoiceEventListeners.ts";
import { useTransVoiceDriveActions } from "./transVoiceUpload/useTransVoiceDriveActions.ts";
import { useTransVoiceBatchSubmission } from "./transVoiceUpload/useTransVoiceBatchSubmission.ts";
import { useTransVoiceTaskActions } from "./transVoiceUpload/useTransVoiceTaskActions.ts";

export type {
  LocalUploadSubmitOptions,
  TransVoiceActionsContextValue,
  TransVoiceLiveUploadsContextValue,
  TransVoiceStateContextValue,
  TransVoiceUploadContextValue,
} from "./transVoiceUpload/types.ts";

const TransVoiceStateContext = createContext<
  TransVoiceStateContextValue | undefined
>(undefined);
export const TransVoiceLiveUploadsContext = createContext<
  TransVoiceLiveUploadsContextValue | undefined
>(undefined);
const TransVoiceActionsContext = createContext<
  TransVoiceActionsContextValue | undefined
>(undefined);

export function TransVoiceUploadProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const {
    isProfileVerified,
    getAccessToken,
    handleAuthError,
    setActiveWorkspace,
    showToast,
  } = useAuth();

  const [driveStatus, setDriveStatus] =
    useState<DriveConnectionStatus>(DEFAULT_DRIVE_STATUS);
  const [isDriveLoading, setIsDriveLoading] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSseConnected, setIsSseConnected] = useState(false);
  const [batches, setBatches] = useState<DubBatch[]>([]);
  const [activeUploads, setActiveUploads] = useState<
    Record<string, ActiveTusUpload>
  >({});
  const [pendingTaskIds, setPendingTaskIds] = useState<Record<string, boolean>>({});
  const [pendingBatchIds, setPendingBatchIds] = useState<Record<string, boolean>>({});
  const [notice, setNotice] = useState<string | null>(null);

  const abortUploadHandlesRef = useRef<Map<string, () => void>>(new Map());
  const pendingTaskIdsRef = useRef<Set<string>>(new Set());
  const pendingBatchIdsRef = useRef<Set<string>>(new Set());
  const handledOAuthCallbackRef = useRef(false);
  const isSseConnectedRef = useRef(false);
  const {
    narrationListenersRef,
    renderListenersRef,
    srtJobListenersRef,
    logListenersRef,
    monitoringListenersRef,
    subscribeNarrationUpdates,
    subscribeRenderUpdates,
    subscribeSrtJobUpdates,
    subscribeLogUpdates,
    subscribeMonitoringSignals,
  } = useTransVoiceEventListeners();

  const clearNotice = useCallback(() => setNotice(null), []);

  const abortAllActiveUploads = useCallback(() => {
    for (const abortFn of abortUploadHandlesRef.current.values()) {
      try {
        abortFn();
      } catch {
        // Ignore abort cleanup errors
      }
    }
    abortUploadHandlesRef.current.clear();
    setActiveUploads({});
  }, []);

  const handleApiFailure = useCallback(
    (
      err: unknown,
      fallbackMessage: string,
      options?: { markDriveRevokedOn409?: boolean }
    ) => {
      if (err instanceof TransVoiceHttpError) {
        if (err.status === 401 || err.status === 403) {
          void handleAuthError(err.status, err.detail);
          return;
        }
        if (
          err.status === 409 &&
          (options?.markDriveRevokedOn409 || isDriveRevokedConflict(err))
        ) {
          setDriveStatus((prev) =>
            prev.connected ? { ...prev, status: "revoked" } : prev
          );
        }
        setNotice(err.detail);
        showToast(err.detail, "error");
        return;
      }
      const message =
        err instanceof Error && err.message ? err.message : fallbackMessage;
      setNotice(message);
      showToast(message, "error");
    },
    [handleAuthError, showToast]
  );

  const refreshState = useCallback(async () => {
    if (!isProfileVerified) {
      return;
    }
    const token = await getAccessToken();
    if (!token) {
      return;
    }

    setIsDriveLoading(true);
    try {
      const [statusResult, batchList] = await Promise.all([
        transVoiceApi.getDriveStatus(token),
        transVoiceApi.listBatches(token, 50, 0),
      ]);
      setDriveStatus(statusResult);
      setBatches(batchList);
    } catch (err) {
      if (err instanceof TransVoiceHttpError && err.status === 501) {
        return;
      }
      handleApiFailure(err, "Không thể tải trạng thái xưởng xử lý.");
    } finally {
      setIsDriveLoading(false);
    }
  }, [getAccessToken, handleApiFailure, isProfileVerified]);

  // Process Google Drive OAuth callback query params once after profile verification, then clean URL
  useEffect(() => {
    if (!isProfileVerified || handledOAuthCallbackRef.current) {
      return;
    }
    if (typeof window === "undefined") {
      return;
    }
    const url = new URL(window.location.href);
    const hasWorkspace = url.searchParams.has("workspace");
    const driveConnected = url.searchParams.get("drive_connected");
    const driveError = url.searchParams.get("drive_error");

    if (!hasWorkspace && driveConnected === null && driveError === null) {
      return;
    }

    handledOAuthCallbackRef.current = true;
    if (
      url.searchParams.get("workspace") === "transvoice" ||
      driveConnected !== null ||
      driveError !== null
    ) {
      setActiveWorkspace("transvoice");
    }

    if (driveConnected === "1") {
      showToast("Đã kết nối tài khoản Google Drive thành công.", "success");
    } else if (driveError) {
      const msg = mapDriveCallbackError(driveError);
      setNotice(msg);
      showToast(msg, "error");
    }

    url.searchParams.delete("workspace");
    url.searchParams.delete("drive_connected");
    url.searchParams.delete("drive_error");
    const nextSearch = url.searchParams.toString();
    const targetPath =
      url.pathname === "/" || url.pathname === "/transvoice"
        ? "/srt"
        : url.pathname;
    const cleanUrl = `${targetPath}${nextSearch ? `?${nextSearch}` : ""}${url.hash}`;
    window.history.replaceState({}, "", cleanUrl);
  }, [isProfileVerified, setActiveWorkspace, showToast]);

  // Synchronize state & keep SSE subscription alive at top level across workspace switches
  useEffect(() => {
    if (!isProfileVerified) {
      abortAllActiveUploads();
      handledOAuthCallbackRef.current = false;
      pendingTaskIdsRef.current.clear();
      pendingBatchIdsRef.current.clear();
      setPendingTaskIds({});
      setPendingBatchIds({});
      setDriveStatus(DEFAULT_DRIVE_STATUS);
      setBatches([]);
      isSseConnectedRef.current = false;
      setIsSseConnected(false);
      setNotice(null);
      return;
    }

    void refreshState();

    const controller = new AbortController();
    void transVoiceApi.subscribeEvents(
      getAccessToken,
      (event) => {
        isSseConnectedRef.current = true;
        setIsSseConnected(true);
        if (event.type === "resync_required") {
          void refreshState();
          for (const listener of srtJobListenersRef.current) {
            listener(null);
          }
          return;
        }
        if (event.type === "srt_job_update") {
          for (const listener of srtJobListenersRef.current) {
            listener(event);
          }
          return;
        }
        if (event.type === "log_update") {
          for (const listener of logListenersRef.current) {
            listener();
          }
          return;
        }
        if (event.type === "narration_update") {
          for (const listener of narrationListenersRef.current) {
            listener(event);
          }
          for (const listener of monitoringListenersRef.current) {
            listener();
          }
          return;
        }
        if (event.type === "render_update") {
          for (const listener of renderListenersRef.current) {
            listener(event);
          }
          for (const listener of monitoringListenersRef.current) {
            listener();
          }
          return;
        }
        if (event.type === "task_update" || event.type === "batch_update") {
          for (const listener of monitoringListenersRef.current) {
            listener();
          }
        }
        setBatches((prev) => applyTransVoiceSseEvent(prev, event));
      },
      (err) => {
        isSseConnectedRef.current = false;
        setIsSseConnected(false);
        if (
          err instanceof TransVoiceHttpError &&
          (err.status === 401 || err.status === 403)
        ) {
          void handleAuthError(err.status, err.detail);
        }
      },
      controller.signal
    );

    const handleVisibilityChange = () => {
      if (
        typeof document !== "undefined" &&
        document.visibilityState === "visible" &&
        !isSseConnectedRef.current
      ) {
        void refreshState();
      }
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibilityChange);
    }

    return () => {
      controller.abort();
      isSseConnectedRef.current = false;
      setIsSseConnected(false);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibilityChange);
      }
    };
  }, [abortAllActiveUploads, getAccessToken, handleAuthError, isProfileVerified, refreshState]);

  const hasActiveTranslation = useMemo(
    () =>
      batches.some((batch) =>
        batch.tasks.some(
          (task) =>
            task.translateStatus === "queued" ||
            task.translateStatus === "translating"
        )
      ),
    [batches]
  );

  useEffect(() => {
    if (!isProfileVerified || !hasActiveTranslation || isSseConnected) {
      return;
    }
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") {
        return;
      }
      void (async () => {
        const token = await getAccessToken();
        if (!token) return;
        try {
          const batchList = await transVoiceApi.listBatches(token, 50, 0);
          setBatches(batchList);
        } catch {
          // Ignore transient polling error while SSE/next tick retries
        }
      })();
    }, 6000);
    return () => window.clearInterval(timer);
  }, [getAccessToken, hasActiveTranslation, isProfileVerified, isSseConnected]);

  const {
    connectDrive,
    disconnectDrive,
    pickDriveVideos,
    scanDriveLink,
    pickDriveOutputFolder,
  } = useTransVoiceDriveActions({
    getAccessToken,
    handleApiFailure,
    showToast,
    setIsDriveLoading,
    setNotice,
    setDriveStatus,
  });

  const { submitDriveBatch, submitLocalUploadBatch } =
    useTransVoiceBatchSubmission({
      getAccessToken,
      handleApiFailure,
      showToast,
      setIsSubmitting,
      setNotice,
      setBatches,
      setActiveUploads,
      abortUploadHandlesRef,
    });

  const {
    cancelTask,
    retryTask,
    updateTask,
    translateTask,
    deleteTask,
    retryFailedBatch,
  } = useTransVoiceTaskActions({
    getAccessToken,
    handleApiFailure,
    showToast,
    refreshState,
    setNotice,
    setBatches,
    setActiveUploads,
    setPendingTaskIds,
    setPendingBatchIds,
    abortUploadHandlesRef,
    pendingTaskIdsRef,
    pendingBatchIdsRef,
  });

  const stateValue = useMemo<TransVoiceStateContextValue>(
    () => ({
      driveStatus,
      isDriveLoading,
      isSubmitting,
      isSseConnected,
      batches,
      pendingTaskIds,
      pendingBatchIds,
      notice,
    }),
    [
      batches,
      driveStatus,
      isDriveLoading,
      isSseConnected,
      isSubmitting,
      notice,
      pendingBatchIds,
      pendingTaskIds,
    ]
  );

  const liveUploadsValue = useMemo<TransVoiceLiveUploadsContextValue>(
    () => ({ activeUploads }),
    [activeUploads]
  );

  const actionsValue = useMemo<TransVoiceActionsContextValue>(
    () => ({
      clearNotice,
      connectDrive,
      disconnectDrive,
      pickDriveVideos,
      scanDriveLink,
      pickDriveOutputFolder,
      submitDriveBatch,
      submitLocalUploadBatch,
      cancelTask,
      retryTask,
      updateTask,
      translateTask,
      deleteTask,
      retryFailedBatch,
      refreshState,
      subscribeNarrationUpdates,
      subscribeRenderUpdates,
      subscribeSrtJobUpdates,
      subscribeLogUpdates,
      subscribeMonitoringSignals,
    }),
    [
      cancelTask,
      clearNotice,
      connectDrive,
      deleteTask,
      disconnectDrive,
      pickDriveOutputFolder,
      pickDriveVideos,
      refreshState,
      retryFailedBatch,
      retryTask,
      scanDriveLink,
      submitDriveBatch,
      submitLocalUploadBatch,
      subscribeSrtJobUpdates,
      subscribeLogUpdates,
      subscribeMonitoringSignals,
      subscribeNarrationUpdates,
      subscribeRenderUpdates,
      translateTask,
      updateTask,
    ]
  );

  return (
    <TransVoiceActionsContext.Provider value={actionsValue}>
      <TransVoiceStateContext.Provider value={stateValue}>
        <TransVoiceLiveUploadsContext.Provider value={liveUploadsValue}>
          {children}
        </TransVoiceLiveUploadsContext.Provider>
      </TransVoiceStateContext.Provider>
    </TransVoiceActionsContext.Provider>
  );
}

export function useTransVoiceState(): TransVoiceStateContextValue {
  const ctx = useContext(TransVoiceStateContext);
  if (!ctx) {
    throw new Error(
      "useTransVoiceState phải được gọi bên trong TransVoiceUploadProvider."
    );
  }
  return ctx;
}

export function useTransVoiceLiveUploads(): TransVoiceLiveUploadsContextValue {
  const ctx = useContext(TransVoiceLiveUploadsContext);
  if (!ctx) {
    throw new Error(
      "useTransVoiceLiveUploads phải được gọi bên trong TransVoiceUploadProvider."
    );
  }
  return ctx;
}

export function useTransVoiceActions(): TransVoiceActionsContextValue {
  const ctx = useContext(TransVoiceActionsContext);
  if (!ctx) {
    throw new Error(
      "useTransVoiceActions phải được gọi bên trong TransVoiceUploadProvider."
    );
  }
  return ctx;
}

export function useTransVoiceUploads(): TransVoiceUploadContextValue {
  const state = useTransVoiceState();
  const liveUploads = useTransVoiceLiveUploads();
  const actions = useTransVoiceActions();
  return useMemo(
    () => ({ ...state, ...liveUploads, ...actions }),
    [actions, liveUploads, state]
  );
}
