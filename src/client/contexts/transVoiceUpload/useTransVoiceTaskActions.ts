import { useCallback } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import type { useAuth } from "../AuthContext.tsx";
import type {
  ActiveTusUpload,
  DubBatch,
  UpdateTaskPayload,
} from "../../types/transvoice.ts";
import {
  TransVoiceHttpError,
  translateTaskSrt,
  transVoiceApi,
} from "../../services/transVoiceApi.ts";
import { patchBatchTask } from "../../utils/transvoiceHelpers.ts";

type ShowToast = ReturnType<typeof useAuth>["showToast"];

interface UseTransVoiceTaskActionsParams {
  getAccessToken: () => Promise<string | null>;
  handleApiFailure: (
    err: unknown,
    fallbackMessage: string,
    options?: { markDriveRevokedOn409?: boolean }
  ) => void;
  showToast: ShowToast;
  refreshState: () => Promise<void>;
  setNotice: Dispatch<SetStateAction<string | null>>;
  setBatches: Dispatch<SetStateAction<DubBatch[]>>;
  setActiveUploads: Dispatch<SetStateAction<Record<string, ActiveTusUpload>>>;
  setPendingTaskIds: Dispatch<SetStateAction<Record<string, boolean>>>;
  setPendingBatchIds: Dispatch<SetStateAction<Record<string, boolean>>>;
  abortUploadHandlesRef: MutableRefObject<Map<string, () => void>>;
  pendingTaskIdsRef: MutableRefObject<Set<string>>;
  pendingBatchIdsRef: MutableRefObject<Set<string>>;
}

export function useTransVoiceTaskActions({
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
}: UseTransVoiceTaskActionsParams) {
  const setTaskPending = useCallback((taskId: string, pending: boolean) => {
    if (pending) {
      pendingTaskIdsRef.current.add(taskId);
      setPendingTaskIds((prev) => ({ ...prev, [taskId]: true }));
      return;
    }
    pendingTaskIdsRef.current.delete(taskId);
    setPendingTaskIds((prev) => {
      if (!prev[taskId]) return prev;
      const next = { ...prev };
      delete next[taskId];
      return next;
    });
  }, []);

  const setBatchPending = useCallback((batchId: string, pending: boolean) => {
    if (pending) {
      pendingBatchIdsRef.current.add(batchId);
      setPendingBatchIds((prev) => ({ ...prev, [batchId]: true }));
      return;
    }
    pendingBatchIdsRef.current.delete(batchId);
    setPendingBatchIds((prev) => {
      if (!prev[batchId]) return prev;
      const next = { ...prev };
      delete next[batchId];
      return next;
    });
  }, []);

  const cancelTask = useCallback(
    async (taskId: string) => {
      if (pendingTaskIdsRef.current.has(taskId)) return;
      const token = await getAccessToken();
      if (!token) return;

      setTaskPending(taskId, true);
      const abortFn = abortUploadHandlesRef.current.get(taskId);
      if (abortFn) {
        abortFn();
        abortUploadHandlesRef.current.delete(taskId);
        setActiveUploads((prev) => {
          const next = { ...prev };
          delete next[taskId];
          return next;
        });
      }

      try {
        const updated = await transVoiceApi.cancelTask(token, taskId);
        setBatches((prev) =>
          patchBatchTask(prev, updated.batchId, (t) =>
            t.id === updated.id ? updated : t
          )
        );
      } catch (err) {
        if (err instanceof TransVoiceHttpError && err.status === 409) {
          void refreshState();
        }
        handleApiFailure(err, "Không thể hủy tác vụ video.");
      } finally {
        setTaskPending(taskId, false);
      }
    },
    [getAccessToken, handleApiFailure, refreshState, setTaskPending]
  );

  const retryTask = useCallback(
    async (taskId: string) => {
      if (pendingTaskIdsRef.current.has(taskId)) return;
      const token = await getAccessToken();
      if (!token) return;

      setTaskPending(taskId, true);
      try {
        const updated = await transVoiceApi.retryTask(token, taskId);
        setBatches((prev) =>
          patchBatchTask(prev, updated.batchId, (t) =>
            t.id === updated.id ? updated : t
          )
        );
      } catch (err) {
        if (err instanceof TransVoiceHttpError && err.status === 409) {
          void refreshState();
        }
        handleApiFailure(err, "Không thể thử lại tác vụ video.");
      } finally {
        setTaskPending(taskId, false);
      }
    },
    [getAccessToken, handleApiFailure, refreshState, setTaskPending]
  );

  const updateTask = useCallback(
    async (
      taskId: string,
      payload: string | UpdateTaskPayload
    ): Promise<boolean> => {
      if (pendingTaskIdsRef.current.has(taskId)) return false;
      const token = await getAccessToken();
      if (!token) return false;

      setTaskPending(taskId, true);
      try {
        const updated = await transVoiceApi.updateTask(token, taskId, payload);
        setBatches((prev) =>
          patchBatchTask(prev, updated.batchId, (t) =>
            t.id === updated.id ? updated : t
          )
        );
        if (typeof payload === "string" || payload.fileName) {
          showToast("Đã đổi tên video thành công.", "success");
        }
        return true;
      } catch (err) {
        handleApiFailure(err, "Không thể cập nhật thông tin video.");
        if (err instanceof TransVoiceHttpError && err.status === 409) {
          void refreshState();
        }
        return false;
      } finally {
        setTaskPending(taskId, false);
      }
    },
    [getAccessToken, handleApiFailure, refreshState, setTaskPending, showToast]
  );

  const translateTask = useCallback(
    async (
      taskId: string,
      marketIdOrIds?: string | string[] | null
    ): Promise<boolean> => {
      if (pendingTaskIdsRef.current.has(taskId)) return false;
      const token = await getAccessToken();
      if (!token) return false;

      setTaskPending(taskId, true);
      setNotice(null);
      try {
        const updated = await translateTaskSrt(token, taskId, marketIdOrIds);
        setBatches((prev) =>
          patchBatchTask(prev, updated.batchId, (t) =>
            t.id === updated.id ? updated : t
          )
        );
        showToast("Đã bắt đầu dịch phụ đề SRT.", "info");
        return true;
      } catch (err) {
        handleApiFailure(err, "Không thể bắt đầu dịch phụ đề SRT.");
        if (err instanceof TransVoiceHttpError && err.status === 409) {
          void refreshState();
        }
        return false;
      } finally {
        setTaskPending(taskId, false);
      }
    },
    [getAccessToken, handleApiFailure, refreshState, setTaskPending, showToast]
  );

  const deleteTask = useCallback(
    async (taskId: string): Promise<boolean> => {
      if (pendingTaskIdsRef.current.has(taskId)) return false;
      const token = await getAccessToken();
      if (!token) return false;

      setTaskPending(taskId, true);
      try {
        abortUploadHandlesRef.current.get(taskId)?.();
        const result = await transVoiceApi.deleteTask(token, taskId);
        setBatches((prev) =>
          prev
            .map((batch) => {
              if (batch.id !== result.batchId) return batch;
              const remaining = batch.tasks.filter((t) => t.id !== taskId);
              return {
                ...batch,
                totalFiles: remaining.length,
                tasks: remaining,
              };
            })
            .filter((batch) => batch.tasks.length > 0)
        );
        showToast("Đã xóa video khỏi danh sách.", "info");
        return true;
      } catch (err) {
        handleApiFailure(err, "Không thể xóa video.");
        if (err instanceof TransVoiceHttpError && err.status === 409) {
          void refreshState();
        }
        return false;
      } finally {
        setTaskPending(taskId, false);
      }
    },
    [getAccessToken, handleApiFailure, refreshState, setTaskPending, showToast]
  );

  const retryFailedBatch = useCallback(
    async (batchId: string) => {
      if (pendingBatchIdsRef.current.has(batchId)) return;
      const token = await getAccessToken();
      if (!token) return;

      setBatchPending(batchId, true);
      try {
        const result = await transVoiceApi.retryFailedBatch(token, batchId);
        const byId = new Map(result.tasks.map((t) => [t.id, t]));
        setBatches((prev) =>
          patchBatchTask(prev, batchId, (t) => byId.get(t.id) ?? t)
        );
        if (result.retriedCount > 0) {
          showToast(
            `Đã đưa ${result.retriedCount} video lỗi quay lại hàng đợi.`,
            "info"
          );
        } else {
          const emptyRetryMsg =
            "Không có video lỗi nào đủ điều kiện thử lại. Với file tải từ máy đã bị dọn dẹp, vui lòng chọn và tải lên lại.";
          setNotice(emptyRetryMsg);
          showToast(emptyRetryMsg, "error");
        }
      } catch (err) {
        handleApiFailure(err, "Không thể thử lại các video lỗi trong lô.");
      } finally {
        setBatchPending(batchId, false);
      }
    },
    [getAccessToken, handleApiFailure, setBatchPending, showToast]
  );

  return {
    cancelTask,
    retryTask,
    updateTask,
    translateTask,
    deleteTask,
    retryFailedBatch,
  };
}
