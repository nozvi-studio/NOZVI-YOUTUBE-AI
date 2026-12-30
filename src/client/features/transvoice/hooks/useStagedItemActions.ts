import type React from "react";
import type { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import type {
  CreateDriveBatchRequest,
  OcrBand,
  PipelineStepKey,
} from "../../../types/transvoice.ts";
import { buildLocalBatchSubmission } from "../components/BatchIntakePanel.tsx";
import type { StagedItem } from "../components/StagedVideoList.tsx";

type TransVoiceActions = ReturnType<typeof useTransVoiceActions>;

interface UseStagedItemActionsOptions {
  setStagedItems: React.Dispatch<React.SetStateAction<StagedItem[]>>;
  setLocalNotice: React.Dispatch<React.SetStateAction<string>>;
  isDriveConnected: boolean;
  submitDriveBatch: TransVoiceActions["submitDriveBatch"];
  submitLocalUploadBatch: TransVoiceActions["submitLocalUploadBatch"];
}

export function useStagedItemActions({
  setStagedItems,
  setLocalNotice,
  isDriveConnected,
  submitDriveBatch,
  submitLocalUploadBatch,
}: UseStagedItemActionsOptions) {
  const handleStageItems = (incoming: StagedItem[]) => {
    setStagedItems((prev) => {
      const existingKeys = new Set(prev.map((item) => item.key));
      const deduped = incoming.filter((item) => !existingKeys.has(item.key));
      return [...deduped, ...prev];
    });
  };

  const handleRenameStagedItem = (itemKey: string, newFileName: string) => {
    setStagedItems((prev) =>
      prev.map((item) => {
        if (item.key !== itemKey) return item;
        if (item.source === "gdrive") {
          return {
            ...item,
            fileName: newFileName,
            video: { ...item.video, fileName: newFileName },
          };
        }
        const renamedFile = new File([item.file], newFileName, {
          type: item.file.type,
          lastModified: item.file.lastModified,
        });
        return { ...item, fileName: newFileName, file: renamedFile };
      })
    );
  };

  const handleRemoveStagedItem = (itemKey: string) => {
    setStagedItems((prev) => prev.filter((item) => item.key !== itemKey));
  };

  const handleUpdateStagedSteps = (
    itemKey: string,
    steps: PipelineStepKey[]
  ) => {
    setStagedItems((prev) =>
      prev.map((item) =>
        item.key === itemKey ? { ...item, pipelineSteps: steps } : item
      )
    );
  };

  const handleUpdateStagedMarkets = (
    itemKey: string,
    marketIds: string[]
  ) => {
    setStagedItems((prev) =>
      prev.map((item) =>
        item.key === itemKey
          ? {
              ...item,
              targetMarketIds: marketIds,
              targetMarketId: marketIds[0] ?? null,
            }
          : item
      )
    );
  };

  const handleBulkApplyStagedSteps = (steps: PipelineStepKey[]) => {
    setStagedItems((prev) =>
      prev.map((item) => ({ ...item, pipelineSteps: steps }))
    );
  };

  /** For one waiting video, or for all of them. */
  const handleUpdateStagedFilm = (itemKey: string | null, filmId: string | null) => {
    setStagedItems((prev) =>
      prev.map((item) => (itemKey === null || item.key === itemKey ? { ...item, filmId } : item))
    );
  };

  const handleUpdateStagedOcrBand = (
    itemKey: string,
    band: OcrBand | null
  ) => {
    setStagedItems((prev) =>
      prev.map((item) =>
        item.key === itemKey ? { ...item, ocrBand: band } : item
      )
    );
  };

  const handleBulkApplyStagedOcrBand = (band: OcrBand | null) => {
    setStagedItems((prev) => prev.map((item) => ({ ...item, ocrBand: band })));
  };

  const submitStagedSubset = async (itemsToSubmit: StagedItem[]) => {
    if (itemsToSubmit.length === 0) return;

    const missingMarketItem = itemsToSubmit.find((item) => {
      const steps = item.pipelineSteps ?? ["srt"];
      const needsMarket = steps.includes("translate") || steps.includes("tts");
      const selectedMarkets =
        item.targetMarketIds && item.targetMarketIds.length > 0
          ? item.targetMarketIds
          : item.targetMarketId
          ? [item.targetMarketId]
          : [];
      return needsMarket && selectedMarkets.length === 0;
    });
    if (missingMarketItem) {
      setLocalNotice(
        `Vui lòng chọn ít nhất một thị trường mục tiêu cho "${missingMarketItem.fileName}" trước khi chạy bước Dịch hoặc TTS.`
      );
      return;
    }

    const driveItems = itemsToSubmit.filter(
      (item): item is Extract<StagedItem, { source: "gdrive" }> =>
        item.source === "gdrive"
    );
    const uploadItems = itemsToSubmit.filter(
      (item): item is Extract<StagedItem, { source: "upload" }> =>
        item.source === "upload"
    );

    const submittedKeys = new Set<string>();

    if (driveItems.length > 0) {
      if (!isDriveConnected) {
        setLocalNotice(
          "Vui lòng kết nối Google Drive trước khi xử lý các video từ Google Drive."
        );
      } else {
        const payload: CreateDriveBatchRequest = {
          outputMode: "per_video",
          defaultOutputFolderId: null,
          defaultOutputFolderName: "data",
          defaultOutputFolderLink: null,
          files: driveItems.map((item) => {
            const marketIds =
              item.targetMarketIds && item.targetMarketIds.length > 0
                ? item.targetMarketIds
                : item.targetMarketId
                ? [item.targetMarketId]
                : [];
            return {
              fileId: item.video.fileId,
              fileName: item.fileName,
              fileSize: item.fileSize,
              targetOutputFolderId: null,
              pipelineSteps: item.pipelineSteps ?? ["srt"],
              targetMarketId: marketIds[0] ?? null,
              targetMarketIds: marketIds,
              filmId: item.filmId ?? null,
              ocrConfig: item.ocrBand ? { bands: [item.ocrBand] } : null,
            };
          }),
        };
        const res = await submitDriveBatch(payload);
        if (res) {
          driveItems.forEach((i) => submittedKeys.add(i.key));
        }
      }
    }

    if (uploadItems.length > 0) {
      const { files, options } = buildLocalBatchSubmission(uploadItems);
      const res = await submitLocalUploadBatch(files, options);
      if (res) {
        uploadItems.forEach((i) => submittedKeys.add(i.key));
      }
    }

    if (submittedKeys.size > 0) {
      setStagedItems((prev) =>
        prev.filter((item) => !submittedKeys.has(item.key))
      );
    }
  };

  return {
    handleStageItems,
    handleRenameStagedItem,
    handleRemoveStagedItem,
    handleUpdateStagedSteps,
    handleUpdateStagedMarkets,
    handleBulkApplyStagedSteps,
    handleUpdateStagedFilm,
    handleUpdateStagedOcrBand,
    handleBulkApplyStagedOcrBand,
    submitStagedSubset,
  };
}
