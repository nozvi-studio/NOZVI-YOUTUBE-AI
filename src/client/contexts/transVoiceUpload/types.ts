import type {
  ActiveTusUpload,
  CreateDriveBatchRequest,
  DriveConnectionStatus,
  DriveScanLinkResponse,
  DriveSelectedFolder,
  DriveSelectedVideo,
  DubBatch,
  OcrConfig,
  OutputFolderMode,
  PipelineStepKey,
  UpdateTaskPayload,
} from "../../types/transvoice.ts";

export interface LocalUploadSubmitOptions {
  outputMode: OutputFolderMode;
  defaultFolder: DriveSelectedFolder | null;
  perVideoFolders?: Record<string, DriveSelectedFolder>;
  perVideoFoldersByIndex?: Array<DriveSelectedFolder | null | undefined>;
  perVideoPipelineStepsByIndex?: Array<PipelineStepKey[] | undefined>;
  perVideoTargetMarketIdsByIndex?: Array<string | null | undefined>;
  perVideoTargetMarketIdsListByIndex?: Array<string[] | undefined>;
  perVideoFilmIdByIndex?: Array<string | null | undefined>;
  perVideoOcrConfigByIndex?: Array<Partial<OcrConfig> | null | undefined>;
}

export interface TransVoiceStateContextValue {
  driveStatus: DriveConnectionStatus;
  isDriveLoading: boolean;
  isSubmitting: boolean;
  isSseConnected: boolean;
  batches: DubBatch[];
  pendingTaskIds: Record<string, boolean>;
  pendingBatchIds: Record<string, boolean>;
  notice: string | null;
}

export interface TransVoiceLiveUploadsContextValue {
  activeUploads: Record<string, ActiveTusUpload>;
}

export interface TransVoiceActionsContextValue {
  clearNotice: () => void;
  connectDrive: () => Promise<void>;
  disconnectDrive: () => Promise<void>;
  pickDriveVideos: () => Promise<DriveSelectedVideo[]>;
  scanDriveLink: (url: string) => Promise<DriveScanLinkResponse | null>;
  pickDriveOutputFolder: () => Promise<DriveSelectedFolder | null>;
  submitDriveBatch: (payload: CreateDriveBatchRequest) => Promise<DubBatch | null>;
  submitLocalUploadBatch: (
    files: File[],
    options: LocalUploadSubmitOptions
  ) => Promise<DubBatch | null>;
  cancelTask: (taskId: string) => Promise<void>;
  retryTask: (taskId: string) => Promise<void>;
  updateTask: (
    taskId: string,
    payload: string | UpdateTaskPayload
  ) => Promise<boolean>;
  translateTask: (
    taskId: string,
    marketIdOrIds?: string | string[] | null
  ) => Promise<boolean>;
  deleteTask: (taskId: string) => Promise<boolean>;
  retryFailedBatch: (batchId: string) => Promise<void>;
  refreshState: () => Promise<void>;
  subscribeNarrationUpdates: (
    listener: (event: import("../../types/transvoice.ts").NarrationUpdateEvent) => void
  ) => () => void;
  subscribeRenderUpdates: (
    listener: (event: import("../../types/transvoice.ts").RenderUpdateEvent) => void
  ) => () => void;
  /** The listener gets null when updates were lost and the list must be loaded again. */
  subscribeSrtJobUpdates: (
    listener: (event: import("../../types/transvoice.ts").SrtJobUpdateEvent | null) => void
  ) => () => void;
  subscribeLogUpdates: (listener: () => void) => () => void;
  subscribeMonitoringSignals: (listener: () => void) => () => void;
}

export interface TransVoiceUploadContextValue
  extends TransVoiceStateContextValue,
    TransVoiceLiveUploadsContextValue,
    TransVoiceActionsContextValue {}
