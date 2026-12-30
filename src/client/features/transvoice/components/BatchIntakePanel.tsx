import React, { useRef, useState } from "react";
import type {
  DriveScanLinkResponse,
  DriveSelectedFolder,
  DriveSelectedVideo,
  LocalDataScanResponse,
  OutputFolderMode,
  PipelineStepKey,
} from "../../../types/transvoice.ts";
import type { LocalUploadSubmitOptions } from "../../../contexts/TransVoiceUploadContext.tsx";
import {
  isDriveFileSizeWithinLimit,
  isFileSizeWithinLimit,
} from "../../../utils/transvoiceLabels.ts";
import { generateLocalStagedKey } from "../../../utils/transvoiceHelpers.ts";
import { getDefaultMarketId } from "../../../utils/userSettings.ts";
import { IntakeSourceCards } from "./IntakeSourceCards.tsx";
import type { StagedItem } from "./StagedVideoList.tsx";

interface BatchIntakePanelProps {
  isDriveConnected: boolean;
  hasDriveReadScope: boolean;
  onConnectDrive: () => void;
  onPickDriveVideos: () => Promise<DriveSelectedVideo[]>;
  onScanDriveLink: (url: string) => Promise<DriveScanLinkResponse | null>;
  onStageItems: (items: StagedItem[]) => void;
  onValidationMessage: (message: string) => void;
  onScanLocalData?: () => Promise<LocalDataScanResponse | null>;
}

export function buildLocalBatchSubmission(
  stagedItems: StagedItem[],
  outputMode: OutputFolderMode = "per_video",
  defaultFolder: DriveSelectedFolder | null = null,
  perVideoFolders: Record<string, DriveSelectedFolder> = {}
): { files: File[]; options: LocalUploadSubmitOptions } {
  const uploadItems = stagedItems.filter(
    (item): item is Extract<StagedItem, { source: "upload" }> =>
      item.source === "upload"
  );
  const files = uploadItems.map((item) => item.file);
  const perVideoFoldersByIndex = uploadItems.map((item) =>
    outputMode === "per_video" ? perVideoFolders[item.key] ?? null : null
  );
  const perVideoPipelineStepsByIndex: Array<PipelineStepKey[] | undefined> =
    uploadItems.map(
      (item) => item.pipelineSteps ?? (["srt"] as PipelineStepKey[])
    );
  const perVideoTargetMarketIdsByIndex = uploadItems.map((item) => {
    const list =
      item.targetMarketIds && item.targetMarketIds.length > 0
        ? item.targetMarketIds
        : item.targetMarketId
        ? [item.targetMarketId]
        : [];
    return list[0] ?? null;
  });
  const perVideoTargetMarketIdsListByIndex = uploadItems.map((item) =>
    item.targetMarketIds && item.targetMarketIds.length > 0
      ? item.targetMarketIds
      : item.targetMarketId
      ? [item.targetMarketId]
      : []
  );
  const perVideoFilmIdByIndex = uploadItems.map((item) => item.filmId ?? null);
  const perVideoOcrConfigByIndex = uploadItems.map((item) =>
    item.ocrBand ? { bands: [item.ocrBand] } : null
  );
  const perVideoByName: Record<string, DriveSelectedFolder> = {};
  uploadItems.forEach((item) => {
    const folder = perVideoFolders[item.key];
    if (folder) {
      perVideoByName[item.file.name] = folder;
    }
  });

  return {
    files,
    options: {
      outputMode,
      defaultFolder: outputMode === "batch_root" ? defaultFolder : null,
      perVideoFolders: perVideoByName,
      perVideoFoldersByIndex,
      perVideoPipelineStepsByIndex,
      perVideoTargetMarketIdsByIndex,
      perVideoTargetMarketIdsListByIndex,
      perVideoFilmIdByIndex,
      perVideoOcrConfigByIndex,
    },
  };
}

export function BatchIntakePanel({
  isDriveConnected,
  hasDriveReadScope,
  onConnectDrive,
  onPickDriveVideos,
  onScanDriveLink,
  onStageItems,
  onValidationMessage,
  onScanLocalData,
}: BatchIntakePanelProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const [driveLinkUrl, setDriveLinkUrl] = useState("");
  const [isScanningLink, setIsScanningLink] = useState(false);

  const handleOpenDrivePicker = async () => {
    if (!isDriveConnected) {
      onValidationMessage(
        "Vui lòng kết nối tài khoản Google Drive trước khi chọn file video."
      );
      return;
    }
    const picked = await onPickDriveVideos();
    if (picked.length === 0) {
      return;
    }
    const valid = picked.filter((v) => isDriveFileSizeWithinLimit(v.fileSize));
    if (valid.length < picked.length) {
      onValidationMessage(
        "Một số file vượt quá giới hạn 15 GB mỗi video và đã được loại bỏ khỏi danh sách."
      );
    }
    if (valid.length === 0) {
      return;
    }

    const defaultMarketId = getDefaultMarketId();
    const mapped: StagedItem[] = valid.map((video) => ({
      key: `gdrive-${video.fileId}`,
      source: "gdrive",
      video,
      fileName: video.fileName,
      fileSize: video.fileSize,
      pipelineSteps: ["srt"],
      targetMarketId: defaultMarketId,
    }));
    onStageItems(mapped);
  };

  const handleScanDriveLink = async () => {
    const trimmedUrl = driveLinkUrl.trim();
    if (!trimmedUrl) return;
    if (!isDriveConnected) {
      onValidationMessage(
        "Vui lòng kết nối tài khoản Google Drive trước khi quét video từ link."
      );
      return;
    }
    setIsScanningLink(true);
    try {
      const result = await onScanDriveLink(trimmedUrl);
      if (!result) {
        return;
      }
      if (result.videos.length === 0) {
        onValidationMessage(
          "Không tìm thấy file video hợp lệ nào trong đường dẫn Google Drive này."
        );
        return;
      }
      const defaultMarketId = getDefaultMarketId();
      const mapped: StagedItem[] = result.videos.map((video) => ({
        key: `gdrive-${video.fileId}`,
        source: "gdrive",
        video,
        fileName: video.fileName,
        fileSize: video.fileSize,
        pipelineSteps: ["srt"],
        targetMarketId: defaultMarketId,
      }));
      onStageItems(mapped);
      setDriveLinkUrl("");

      const notes: string[] = [
        `Đã quét được ${mapped.length} video${result.sourceName ? ` từ "${result.sourceName}"` : ""}.`,
      ];
      if (result.skippedCount > 0) {
        notes.push(`Bỏ qua ${result.skippedCount} file không hợp lệ hoặc quá 15 GB.`);
      }
      if (result.truncated) {
        notes.push("Chỉ lấy tối đa 200 video đầu tiên.");
      }
      onValidationMessage(notes.join(" "));
    } finally {
      setIsScanningLink(false);
    }
  };

  const acceptLocalFiles = (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    if (files.length === 0) {
      return;
    }
    const valid = files.filter((file) =>
      isFileSizeWithinLimit(Math.max(1, file.size))
    );
    if (valid.length < files.length) {
      onValidationMessage(
        "Một số file vượt quá giới hạn 15 GB mỗi video và không thể đưa vào hàng đợi."
      );
    }
    if (valid.length === 0) {
      return;
    }

    const defaultMarketId = getDefaultMarketId();
    const mapped: StagedItem[] = valid.map((file) => ({
      key: generateLocalStagedKey(file),
      source: "upload",
      file,
      fileName: file.name,
      fileSize: Math.max(1, file.size),
      pipelineSteps: ["srt"],
      targetMarketId: defaultMarketId,
    }));
    onStageItems(mapped);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      acceptLocalFiles(e.target.files);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragOver(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      acceptLocalFiles(e.dataTransfer.files);
    }
  };

  const handleOpenLocalPicker = () => {
    fileInputRef.current?.click();
  };

  return (
    <div className="w-full">
      <IntakeSourceCards
        fileInputRef={fileInputRef}
        isDragOver={isDragOver}
        isDriveConnected={isDriveConnected}
        hasDriveReadScope={hasDriveReadScope}
        driveLinkUrl={driveLinkUrl}
        isScanningLink={isScanningLink}
        onDriveLinkUrlChange={setDriveLinkUrl}
        onScanDriveLink={() => void handleScanDriveLink()}
        onReconnectDrive={onConnectDrive}
        onOpenDrivePicker={() => void handleOpenDrivePicker()}
        onOpenLocalPicker={handleOpenLocalPicker}
        onFileInputChange={handleFileInputChange}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={handleDrop}
        onScanLocalData={onScanLocalData}
      />
    </div>
  );
}
