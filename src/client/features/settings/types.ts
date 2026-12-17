export interface StorageDiskInfo {
  totalBytes: number;
  usedBytes: number;
  freeBytes: number;
}

export interface StorageCategorySummary {
  id: string;
  label: string;
  items: number;
  bytes: number;
  reclaimableBytes: number;
  auto: boolean;
}

export interface StorageTrashSummary {
  entries: number;
  bytes: number;
}

export interface StorageDiskPolicy {
  enabled: boolean;
  retentionHours: number;
  trashRetentionHours: number;
  maxIntermediateGb: number;
  autoCategories: string[];
}

export interface StorageReportResponse {
  generatedAt: string;
  disk: StorageDiskInfo;
  intermediateBytes: number;
  categories: StorageCategorySummary[];
  trash: StorageTrashSummary;
  policy: StorageDiskPolicy;
}

export interface StorageCleanupRequest {
  categories?: string[];
  dryRun?: boolean;
  useTrash?: boolean;
  ignoreAge?: boolean;
}

export interface StorageCleanupResult {
  dryRun: boolean;
  items: number;
  bytes: number;
  trashed: number;
  deleted: number;
  errors: string[];
  byCategory: Record<string, { items: number; bytes: number }>;
}

export interface StorageTrashEntry {
  id: string;
  category: string;
  label: string;
  originalPath: string;
  sizeBytes: number;
  isDir: boolean;
  trashedAt: string;
  reason: string;
}

export interface StorageTrashPurgeResult {
  removed: number;
  freedBytes: number;
}

export interface RuntimeBinaryStatus {
  available: boolean;
  source: string;
  path: string;
}

export interface StorageRuntimeStatusResponse {
  checkedAt: string;
  os: string;
  python: {
    version: string;
    inVenv: boolean;
    executable: string;
  };
  bootstrap: {
    present: boolean;
    generatedAt: string | null;
    pythonVersion: string | null;
    extras: string[];
    requirementsCount: number;
    hashCheckedAll: boolean;
  };
  hardware: {
    cpuCores: number;
    ramGiB: number;
    hasNvidiaGpu: boolean;
    gpuName: string | null;
    vramGiB: number;
    cudaAvailable: boolean;
    ortProviders: string[];
    tensorrtAvailable: boolean;
    supportsGpuInpaint: boolean;
    supportsGpu3Stem: boolean;
    supportsGpuOcr: boolean;
  };
  binaries: {
    ffmpeg: RuntimeBinaryStatus;
    ffprobe: RuntimeBinaryStatus;
  };
  services: {
    ocr: {
      available: boolean;
      gpu: boolean;
    };
    sep3: {
      configured: boolean;
      available: boolean;
      cuda: boolean;
    };
    omnivoice: {
      configured: boolean;
      available: boolean;
      mode: string;
      device: string | null;
    };
  };
  fonts: {
    installed: number;
    total: number;
    missingFamilies: string[];
  };
}
