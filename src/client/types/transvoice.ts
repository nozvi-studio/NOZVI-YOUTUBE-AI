export type DriveCredentialStatus = "active" | "revoked" | "error";

export interface DriveConnectionStatus {
  connected: boolean;
  googleEmail: string | null;
  status: DriveCredentialStatus | null;
  connectedAt: string | null;
  hasReadScope?: boolean;
}

export interface DriveScanLinkResponse {
  sourceKind: "folder" | "file";
  sourceId: string;
  sourceName: string | null;
  videos: DriveSelectedVideo[];
  skippedCount: number;
  truncated: boolean;
}

export type PipelineStepKey = "srt" | "translate" | "tts" | "render";

/** waiting_names: waits for the character table of the film to be built or approved. */
export type TranslationStatus =
  | "idle"
  | "queued"
  | "translating"
  | "waiting_names"
  | "completed"
  | "failed";

export interface Film {
  id: string;
  name: string;
}

export interface CharacterRow {
  source: string;
  target: string;
  gender: "male" | "female" | "unknown";
  address: string;
  /** Found in a later episode and not saved by the user yet. */
  isNew: boolean;
}

export interface CharacterTable {
  filmId: string;
  marketId: string;
  status: "none" | "review" | "ready";
  version: number;
  rows: CharacterRow[];
  waitingCount: number;
  /** Copies that could not be written, for example because Excel has them open. */
  unsavedFiles: string[];
}

export interface MarketTranslationState {
  status: TranslationStatus;
  progressPct: number;
  translatedSrtPath?: string | null;
  errorMessage?: string | null;
  updatedAt?: string | null;
}

export interface UpdateTaskPayload {
  fileName?: string;
  pipelineSteps?: PipelineStepKey[];
  targetMarketId?: string | null;
  targetMarketIds?: string[];
  filmId?: string | null;
}

export interface DriveOAuthStartResponse {
  authUrl: string;
}

export interface DrivePickerTokenResponse {
  accessToken: string;
  expiresIn: number;
  googleEmail: string;
}

import type { TaskRenderOverrides } from "./render.ts";

export type OutputFolderMode = "batch_root" | "per_video";
export type VideoSourceType = "gdrive" | "upload";

export type DubBatchStatus =
  | "uploading"
  | "queued"
  | "processing"
  | "completed"
  | "partial_failed"
  | "failed"
  | "cancelled";

export type DubTaskStatus =
  | "uploading"
  | "queued"
  | "downloading"
  | "extracting"
  | "transcribing"
  | "uploading_output"
  | "completed"
  | "failed"
  | "cancelled";

export interface DriveSelectedFolder {
  folderId: string;
  folderName: string;
  folderLink: string | null;
}

export interface DriveSelectedVideo {
  fileId: string;
  fileName: string;
  fileSize: number;
  mimeType?: string;
}

export type SrtSourceEngine =
  | "faster_whisper"
  | "groq"
  | "hardsub_ocr"
  | "hybrid_ocr"
  | "ocr_fallback_asr";

export interface DubTask {
  id: string;
  batchId: string;
  fileName: string;
  fileSize: number;
  duration: number | null;
  asrProvider?: string | null;
  srtSourceEngine?: SrtSourceEngine | null;
  sourceType: VideoSourceType;
  sourceDriveFileId: string | null;
  targetOutputFolderId: string;
  createVideoSubfolder: boolean;
  resolvedOutputFolderId: string | null;
  outputSrtDriveFileId: string | null;
  outputDriveWebLink: string | null;
  pipelineSteps?: PipelineStepKey[];
  targetMarketId?: string | null;
  targetMarketIds?: string[];
  filmId?: string | null;
  marketTranslations?: Record<string, MarketTranslationState>;
  translateStatus?: TranslationStatus;
  translateProgressPct?: number;
  translatedSrtPath?: string | null;
  translateErrorMessage?: string | null;
  renderOverrides?: TaskRenderOverrides | null;
  ocrConfig?: OcrConfig | null;
  srtQuality?: SrtQualitySummary | null;
  status: DubTaskStatus;
  progressPct: number;
  attempts: number;
  maxAttempts: number;
  errorCode: string | null;
  errorMessage: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface DubBatch {
  id: string;
  totalFiles: number;
  outputMode: OutputFolderMode;
  defaultOutputFolderId: string | null;
  defaultOutputFolderName: string | null;
  defaultOutputFolderLink: string | null;
  status: DubBatchStatus;
  createdAt: string;
  updatedAt: string;
  tasks: DubTask[];
}

export interface CreateDriveBatchFileInput {
  fileId: string;
  fileName: string;
  fileSize: number;
  targetOutputFolderId?: string | null;
  pipelineSteps?: PipelineStepKey[];
  targetMarketId?: string | null;
  targetMarketIds?: string[];
  filmId?: string | null;
  ocrConfig?: Partial<OcrConfig> | null;
}

export interface CreateDriveBatchRequest {
  outputMode: OutputFolderMode;
  defaultOutputFolderId: string | null;
  defaultOutputFolderName: string | null;
  defaultOutputFolderLink: string | null;
  files: CreateDriveBatchFileInput[];
}

export interface InitUploadBatchFileInput {
  fileName: string;
  fileSize: number;
  targetOutputFolderId?: string | null;
  pipelineSteps?: PipelineStepKey[];
  targetMarketId?: string | null;
  targetMarketIds?: string[];
  filmId?: string | null;
  ocrConfig?: Partial<OcrConfig> | null;
}

export interface InitUploadBatchRequest {
  outputMode: OutputFolderMode;
  defaultOutputFolderId: string | null;
  defaultOutputFolderName: string | null;
  defaultOutputFolderLink: string | null;
  files: InitUploadBatchFileInput[];
}

export interface InitUploadBatchResponse {
  batch: DubBatch;
  tusEndpoint: string;
}

export interface RetryFailedBatchResponse {
  batchId: string;
  retriedCount: number;
  tasks: DubTask[];
}

export interface DeleteTaskResponse {
  deleted: boolean;
  taskId: string;
  batchId: string;
  batchDeleted: boolean;
}

export interface NarrationUpdateEvent {
  type: "narration_update";
  taskId: string;
  marketId: string;
  state: "new" | "preparing" | "review" | "queued" | "running" | "ready" | "failed";
  version: number;
  message: string | null;
  provider?: string;
  progress?: {
    completed: number;
    total: number;
    percent: number;
    stage: string;
  };
  updatedAt: string;
}

export interface RenderUpdateEvent {
  type: "render_update";
  taskId: string;
  marketId: string;
  state: "queued" | "separating" | "mixing" | "ready" | "failed" | "deleted";
  progressPct: number;
  stage?: string;
  outputPath?: string | null;
  fileSize?: number | null;
  message: string | null;
  updatedAt: string;
}

/** `stopping`: the user stopped it and the last request is still finishing. `idle`: stopped. */
export type SrtJobStatus =
  | "queued"
  | "translating"
  | "stopping"
  | "completed"
  | "failed"
  | "idle";

export interface SrtJobUpdateEvent {
  type: "srt_job_update";
  jobId: string;
  marketId: string;
  marketCode: string;
  status: SrtJobStatus;
  progressPct: number;
  errorMessage: string | null;
  /** A finished translation can be downloaded, even while it is translated again. */
  hasOutput: boolean;
  /** All finished runs of this market. */
  costUsd: number;
}

export type TransVoiceSseEvent =
  | { type: "snapshot"; batches: DubBatch[]; serverTime: string }
  | {
      type: "task_update";
      taskId: string;
      batchId: string;
      status: DubTaskStatus;
      progressPct: number;
      duration: number | null;
      outputDriveWebLink: string | null;
      targetMarketId?: string | null;
      targetMarketIds?: string[];
      filmId?: string | null;
      marketTranslations?: Record<string, MarketTranslationState>;
      translateStatus?: TranslationStatus;
      translateProgressPct?: number;
      translatedSrtPath?: string | null;
      translateErrorMessage?: string | null;
      srtSourceEngine?: SrtSourceEngine | null;
      errorCode: string | null;
      errorMessage: string | null;
      updatedAt: string;
    }
  | {
      type: "batch_update";
      batchId: string;
      status: DubBatchStatus;
      updatedAt: string;
    }
  | NarrationUpdateEvent
  | RenderUpdateEvent
  | SrtJobUpdateEvent
  | {
      type: "log_update";
      logId: string;
      level: string;
      eventType: string;
      updatedAt: string;
    }
  | { type: "resync_required"; reason: string };

export interface ActiveTusUpload {
  taskId: string;
  batchId: string;
  fileName: string;
  bytesUploaded: number;
  bytesTotal: number;
  progressPct: number;
  state: "uploading" | "paused" | "completed" | "failed" | "cancelled";
  errorMessage: string | null;
}

export interface ITransVoiceApi {
  getDriveStatus(accessToken: string): Promise<DriveConnectionStatus>;
  startDriveOAuth(accessToken: string): Promise<DriveOAuthStartResponse>;
  getDrivePickerToken(accessToken: string): Promise<DrivePickerTokenResponse>;
  scanDriveLink(
    accessToken: string,
    url: string
  ): Promise<DriveScanLinkResponse>;
  disconnectDrive(accessToken: string): Promise<void>;
  createDriveBatch(
    accessToken: string,
    payload: CreateDriveBatchRequest
  ): Promise<DubBatch>;
  initLocalUploadBatch(
    accessToken: string,
    payload: InitUploadBatchRequest
  ): Promise<InitUploadBatchResponse>;
  listBatches(
    accessToken: string,
    limit?: number,
    offset?: number
  ): Promise<DubBatch[]>;
  getBatch(accessToken: string, batchId: string): Promise<DubBatch>;
  cancelTask(accessToken: string, taskId: string): Promise<DubTask>;
  retryTask(accessToken: string, taskId: string): Promise<DubTask>;
  updateTask(
    accessToken: string,
    taskId: string,
    payload: string | UpdateTaskPayload
  ): Promise<DubTask>;
  deleteTask(accessToken: string, taskId: string): Promise<DeleteTaskResponse>;
  retryFailedBatch(
    accessToken: string,
    batchId: string
  ): Promise<RetryFailedBatchResponse>;
  subscribeEvents(
    getAccessToken: () => Promise<string | null>,
    onEvent: (event: TransVoiceSseEvent) => void,
    onError: (error: Error) => void,
    signal: AbortSignal
  ): Promise<void>;
}

export interface IGooglePickerClient {
  pickVideos(pickerToken: string): Promise<DriveSelectedVideo[]>;
  pickOutputFolder(pickerToken: string): Promise<DriveSelectedFolder | null>;
}

export type TransvoiceLogLevel = "info" | "warning" | "error" | "success";

export interface TransvoiceEventLog {
  id: string;
  videoId: string | null;
  videoTitle: string | null;
  actorId: string | null;
  actorEmail?: string | null;
  actorName?: string | null;
  level: TransvoiceLogLevel;
  eventType: string;
  message: string;
  metadata: Record<string, unknown> | null;
  createdAt: string | null;
}

export interface TransvoiceLogListResponse {
  items: TransvoiceEventLog[];
  total: number;
  page: number;
  pageSize: number;
}

export type JobRunStatus = "running" | "completed" | "failed" | "cancelled";

export interface JobRunItem {
  id: string;
  userId: string | null;
  actorEmail: string | null;
  machineName: string | null;
  volume: string | null;
  videoName: string;
  folderName: string | null;
  durationSec: number | null;
  marketCodes: string[];
  pipelineSteps: string[];
  currentStage: string;
  status: JobRunStatus;
  progressPct: number;
  elapsedSec: number | null;
  costUsd: number;
  errorMessage: string | null;
  stageTimings: Record<string, unknown> | null;
  startedAt: string | null;
  updatedAt: string | null;
  finishedAt: string | null;
}

export interface JobRunListResponse {
  items: JobRunItem[];
  total: number;
  page: number;
  pageSize: number;
}

export interface MonitoringResources {
  cpuPercent: number;
  cpuCores: number;
  ramUsedBytes: number;
  ramTotalBytes: number;
  ramPercent: number;
  diskUsedBytes: number;
  diskTotalBytes: number;
  diskFreeBytes: number;
  diskPercent: number;
  workspaceBytes: number;
}

export interface MonitoringActiveJob {
  id: string;
  title: string;
  sourceType: VideoSourceType;
  step?: "srt" | "translate" | "tts" | "render";
  marketCode?: string | null;
  actorName?: string | null;
  actorEmail?: string | null;
  phase:
    | "uploading"
    | "downloading"
    | "extracting"
    | "queued"
    | "translating"
    | "tts"
    | "rendering";
  uploadStatus: string;
  srtStatus: string;
  srtProgress: number;
  srtStageLabel: string | null;
  speedBps: number;
  downloadedBytes: number;
  totalBytes: number;
  completedChunks: number;
  totalChunks: number;
  srtChunksPerMin: number;
  srtAvgSecPerChunk: number;
  etaSeconds: number | null;
}

export interface MonitoringSummary {
  activeCount: number;
  systemActiveCount?: number;
  workerProcesses?: number;
  downloadingCount: number;
  uploadingCount: number;
  extractingCount: number;
  queuedCount: number;
  translatingCount?: number;
  ttsCount?: number;
  renderingCount?: number;
  totalDownloadSpeedBps: number;
  totalUploadSpeedBps: number;
  avgSrtChunksPerMin: number;
}

export interface TransvoiceMonitoringResponse {
  timestamp: string;
  resources: MonitoringResources;
  summary: MonitoringSummary;
  activeJobs: MonitoringActiveJob[];
}

export interface CueMarketTranslation {
  translatedText: string;
  translatedCharCount: number;
  maxChars: number;
  overBudget: boolean;
}

export interface SrtCompareCue {
  speaker?: number | null;
  speakers?: number[];
  warnings?: string[];
  index: number;
  start: string;
  end: string;
  durationSec: number;
  maxChars: number;
  originalText: string;
  translatedText: string;
  translatedCharCount: number;
  overBudget: boolean;
  translationsByMarket?: Record<string, CueMarketTranslation>;
}

export interface AvailableTranslationItem {
  marketId?: string | null;
  marketCode: string;
  marketName: string;
  targetLanguage: string;
  charsPerSecond: number;
  fileName: string;
  hasTranslatedSrt?: boolean;
  translateStatus?: TranslationStatus | string;
  translateProgressPct?: number;
  errorMessage?: string | null;
}

export interface TaskSrtCompareResponse {
  speakerCount?: number | null;
  taskId: string;
  fileName: string;
  srtStatus: string;
  translateStatus: TranslationStatus;
  translateProgressPct: number;
  translateErrorMessage: string | null;
  hasOriginalSrt: boolean;
  hasTranslatedSrt: boolean;
  marketId: string | null;
  marketCode: string | null;
  marketName: string | null;
  targetLanguage: string | null;
  charsPerSecond: number;
  translationModel: string;
  availableTranslations?: AvailableTranslationItem[];
  cues: SrtCompareCue[];
}

export interface LocalDataFolderItem {
  folderName: string;
  fileName: string;
  fileSize: number;
  hasSourceVideo: boolean;
  hasOriginalSrt: boolean;
  translatedMarkets: string[];
  narrationMarkets: string[];
  renderedMarkets: string[];
  modifiedAt: string | null;
}

export interface LocalDataScanResponse {
  scannedAt: string;
  totalFolders: number;
  folders: LocalDataFolderItem[];
}

export interface OcrBand {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface OcrConfig {
  bands: OcrBand[];
  boxguard: boolean;
  edgetrim: boolean;
  zhBigram: boolean;
  recheck: boolean;
  fps: number | null;
  minConfidence: number | null;
  diffThreshold: number | null;
}

export interface TaskOcrConfigResponse {
  taskId: string;
  config: OcrConfig;
  isDefault: boolean;
  defaults: OcrConfig;
  ocrAvailable: boolean;
  jiebaAvailable: boolean;
}

export interface BatchOcrConfigResponse {
  batchId: string;
  updated: number;
  config: OcrConfig;
}

export interface OcrPreviewBox {
  x: number;
  y: number;
  w: number;
  h: number;
  text: string;
  confidence: number;
}

export interface OcrPreviewBandResult {
  band: OcrBand;
  text: string;
  confidence: number;
  boxes: OcrPreviewBox[];
}

export interface OcrPreviewResponse {
  taskId: string;
  timeSec: number;
  frameWidth: number;
  frameHeight: number;
  text: string;
  languageScore: number | null;
  bands: OcrPreviewBandResult[];
}

export interface TaskFrameSnapshot {
  blobUrl: string;
  width: number;
  height: number;
  duration: number;
  frameTime: number;
}

export type SrtScoreFlag =
  | "low_ocr_confidence"
  | "unstable_text"
  | "unusual_characters"
  | "low_asr_confidence"
  | "maybe_no_speech"
  | "timing_suspect"
  | "empty"
  | "rechecked"
  | "edited";

export interface SrtQualitySummary {
  score: number;
  cueCount: number;
  lowCount: number;
  threshold: number;
  engine?: string | null;
}

export interface SrtScoreCue {
  index: number;
  start: number;
  end: number;
  text: string;
  score: number | null;
  flags: SrtScoreFlag[];
  edited: boolean;
}

export interface TaskSrtScoreResponse {
  taskId: string;
  available: boolean;
  engine: string | null;
  summary: SrtQualitySummary | null;
  cues: SrtScoreCue[];
}

export interface SpeakerCharacter {
  id: number;
  gender: "male" | "female" | null;
  genderConfidence: number;
  genderMethod: string;
  probMale: number | null;
  lineCount: number;
  durationMs: number;
  rare: boolean;
  cluster: number;
  borrowedFrom: number | null;
}

export interface TaskSpeakersResponse {
  taskId: string;
  analyzed: boolean;
  stale: boolean;
  reanalysisPending: boolean;
  genderEngine: string | null;
  notice: string | null;
  characters: SpeakerCharacter[];
  lineCount: number;
  unresolvedCount: number;
  knnResolvedCount: number;
  climaxCandidateCount: number;
  engines: {
    genderModelAvailable: boolean;
    genderModel: string;
    genderModelCached: boolean;
    campplusAvailable: boolean;
    genderFallback: string;
  };
}

export interface SpeakerReanalyzeResponse {
  taskId: string;
  queued: boolean;
  markets: string[];
}
