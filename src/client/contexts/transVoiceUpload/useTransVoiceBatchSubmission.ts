import { useCallback } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import * as tus from "tus-js-client";
import type { useAuth } from "../AuthContext.tsx";
import type {
  ActiveTusUpload,
  CreateDriveBatchRequest,
  DubBatch,
} from "../../types/transvoice.ts";
import { transVoiceApi } from "../../services/transVoiceApi.ts";
import {
  LOCAL_UPLOAD_PROGRESS_MAX_PCT,
  TUS_CHUNK_SIZE_BYTES,
  buildTusUploadFingerprint,
  computeLocalUploadProgressPct,
} from "../../utils/transvoiceLabels.ts";
import {
  formatTusUploadError,
  patchBatchTask,
} from "../../utils/transvoiceHelpers.ts";
import type { LocalUploadSubmitOptions } from "./types.ts";

type ShowToast = ReturnType<typeof useAuth>["showToast"];

interface UseTransVoiceBatchSubmissionParams {
  getAccessToken: () => Promise<string | null>;
  handleApiFailure: (
    err: unknown,
    fallbackMessage: string,
    options?: { markDriveRevokedOn409?: boolean }
  ) => void;
  showToast: ShowToast;
  setIsSubmitting: Dispatch<SetStateAction<boolean>>;
  setNotice: Dispatch<SetStateAction<string | null>>;
  setBatches: Dispatch<SetStateAction<DubBatch[]>>;
  setActiveUploads: Dispatch<SetStateAction<Record<string, ActiveTusUpload>>>;
  abortUploadHandlesRef: MutableRefObject<Map<string, () => void>>;
}

export function useTransVoiceBatchSubmission({
  getAccessToken,
  handleApiFailure,
  showToast,
  setIsSubmitting,
  setNotice,
  setBatches,
  setActiveUploads,
  abortUploadHandlesRef,
}: UseTransVoiceBatchSubmissionParams) {
  const submitDriveBatch = useCallback(
    async (payload: CreateDriveBatchRequest): Promise<DubBatch | null> => {
      const token = await getAccessToken();
      if (!token) return null;

      setIsSubmitting(true);
      setNotice(null);
      try {
        const created = await transVoiceApi.createDriveBatch(token, payload);
        setBatches((prev) => [
          created,
          ...prev.filter((b) => b.id !== created.id),
        ]);
        showToast(
          `Đã tiếp nhận lô ${created.totalFiles} video từ Google Drive vào hàng đợi.`,
          "success"
        );
        return created;
      } catch (err) {
        handleApiFailure(err, "Không thể gửi lô video từ Google Drive.");
        return null;
      } finally {
        setIsSubmitting(false);
      }
    },
    [getAccessToken, handleApiFailure, showToast]
  );

  const submitLocalUploadBatch = useCallback(
    async (
      files: File[],
      options: LocalUploadSubmitOptions
    ): Promise<DubBatch | null> => {
      const token = await getAccessToken();
      if (!token || files.length === 0) return null;

      setIsSubmitting(true);
      setNotice(null);
      try {
        const initResponse = await transVoiceApi.initLocalUploadBatch(token, {
          outputMode: options.outputMode,
          defaultOutputFolderId: options.defaultFolder?.folderId ?? null,
          defaultOutputFolderName: options.defaultFolder?.folderName ?? null,
          defaultOutputFolderLink: options.defaultFolder?.folderLink ?? null,
          files: files.map((file, index) => ({
            fileName: file.name,
            fileSize: Math.max(1, file.size),
            targetOutputFolderId:
              options.outputMode === "per_video"
                ? options.perVideoFoldersByIndex?.[index]?.folderId ??
                  options.perVideoFolders?.[file.name]?.folderId ??
                  options.defaultFolder?.folderId ??
                  null
                : null,
            pipelineSteps: options.perVideoPipelineStepsByIndex?.[index] ?? ["srt"],
            targetMarketId: options.perVideoTargetMarketIdsByIndex?.[index] ?? null,
            targetMarketIds:
              options.perVideoTargetMarketIdsListByIndex?.[index] ??
              (options.perVideoTargetMarketIdsByIndex?.[index]
                ? [options.perVideoTargetMarketIdsByIndex[index] as string]
                : []),
            filmId: options.perVideoFilmIdByIndex?.[index] ?? null,
            ocrConfig: options.perVideoOcrConfigByIndex?.[index] ?? null,
          })),
        });

        const { batch, tusEndpoint } = initResponse;
        setBatches((prev) => [batch, ...prev.filter((b) => b.id !== batch.id)]);

        batch.tasks.forEach((task, index) => {
          const sourceFile = files[index];
          if (!sourceFile) return;

          setActiveUploads((prev) => ({
            ...prev,
            [task.id]: {
              taskId: task.id,
              batchId: batch.id,
              fileName: sourceFile.name,
              bytesUploaded: 0,
              bytesTotal: Math.max(1, sourceFile.size),
              progressPct: 0,
              state: "uploading",
              errorMessage: null,
            },
          }));

          const onUploadProgress = (
            bytesUploaded: number,
            bytesTotal: number
          ) => {
            const pct = computeLocalUploadProgressPct(bytesUploaded, bytesTotal);
            setActiveUploads((prev) => ({
              ...prev,
              [task.id]: {
                taskId: task.id,
                batchId: batch.id,
                fileName: sourceFile.name,
                bytesUploaded,
                bytesTotal,
                progressPct: pct,
                state: "uploading",
                errorMessage: null,
              },
            }));
          };

          const onUploadComplete = () => {
            abortUploadHandlesRef.current.delete(task.id);
            setActiveUploads((prev) => {
              const current = prev[task.id];
              if (!current) return prev;
              return {
                ...prev,
                [task.id]: {
                  ...current,
                  bytesUploaded: current.bytesTotal,
                  progressPct: LOCAL_UPLOAD_PROGRESS_MAX_PCT,
                  state: "completed",
                },
              };
            });
          };

          const onUploadError = (message: string) => {
            const abortFn = abortUploadHandlesRef.current.get(task.id);
            abortUploadHandlesRef.current.delete(task.id);
            if (abortFn) {
              try {
                abortFn();
              } catch {
                // Ignore best-effort upload termination failure
              }
            }
            setActiveUploads((prev) => {
              const current = prev[task.id];
              if (!current) return prev;
              return {
                ...prev,
                [task.id]: {
                  ...current,
                  state: "failed",
                  errorMessage: message,
                },
              };
            });
            setBatches((prev) =>
              patchBatchTask(prev, batch.id, (t) =>
                t.id === task.id
                  ? { ...t, status: "failed" as const, errorMessage: message }
                  : t
              )
            );
            setNotice(message);
            showToast(message, "error");
          };

          const upload = new tus.Upload(sourceFile, {
            endpoint: tusEndpoint,
            chunkSize: TUS_CHUNK_SIZE_BYTES,
            retryDelays: [0, 1000, 3000, 5000, 10000],
            removeFingerprintOnSuccess: true,
            fingerprint: async (file, uploadOptions) =>
              buildTusUploadFingerprint(task.id, file, uploadOptions.endpoint || ""),
            metadata: {
              taskId: task.id,
              batchId: batch.id,
              filename: sourceFile.name,
              filetype: sourceFile.type || "video/mp4",
            },
            onBeforeRequest: async (req) => {
              const freshToken = await getAccessToken();
              if (freshToken) {
                req.setHeader("Authorization", `Bearer ${freshToken}`);
              }
            },
            onProgress: onUploadProgress,
            onSuccess: onUploadComplete,
            onError: (err) => {
              onUploadError(formatTusUploadError(err));
            },
          });

          abortUploadHandlesRef.current.set(task.id, () => {
            void upload.abort(true);
          });

          upload.findPreviousUploads().then((previous) => {
            if (previous.length > 0) {
              upload.resumeFromPreviousUpload(previous[0]);
            }
            upload.start();
          });
        });

        showToast(
          `Đang tải lên ${batch.totalFiles} file video từ máy tính.`,
          "info"
        );
        return batch;
      } catch (err) {
        handleApiFailure(err, "Không thể khởi tạo tải lên từ máy tính.");
        return null;
      } finally {
        setIsSubmitting(false);
      }
    },
    [getAccessToken, handleApiFailure, showToast]
  );

  return { submitDriveBatch, submitLocalUploadBatch };
}
