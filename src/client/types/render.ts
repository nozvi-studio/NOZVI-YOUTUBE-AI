export type RenderJobState =
  | "queued"
  | "separating"
  | "mixing"
  | "ready"
  | "failed";

export type SubtitleMaskMode = "blur" | "box" | "none" | "inpaint";
export type InpaintFallbackMode = "blur" | "box";
export type AspectPreset =
  | "original"
  | "16:9"
  | "9:16"
  | "4:3"
  | "3:4"
  | "1:1"
  | "4:5"
  | "21:9";
export type AspectFit = "pad" | "crop" | "blur_bg";
export type SeparationMode = "fast_2stem" | "cinematic_3stem";

export interface RenderSubtitleConfig {
  enabled: boolean;
  maskMode: SubtitleMaskMode;
  inpaintFallback?: InpaintFallbackMode;
  marginBottomPct: number;
  maskHeightPct: number;
  blurStrength: number;
  fontSize: number;
  fontName?: string | null;
  videoSpeed?: number;
  aspectPreset?: AspectPreset;
  aspectFit?: AspectFit;
  separationMode?: SeparationMode;
  voiceGain?: number;
  musicGain?: number;
  musicDuckGain?: number | null;
  sfxGain?: number;
  originalDialogueGainDb?: number | null;
  deepClean?: boolean;
}

export const DEFAULT_RENDER_SUBTITLE_CONFIG: RenderSubtitleConfig = {
  enabled: true,
  maskMode: "blur",
  inpaintFallback: "blur",
  marginBottomPct: 6,
  maskHeightPct: 14,
  blurStrength: 14,
  fontSize: 0,
  fontName: null,
  videoSpeed: 1.0,
  aspectPreset: "original",
  aspectFit: "pad",
  separationMode: "fast_2stem",
  voiceGain: 1.0,
  musicGain: 0.75,
  musicDuckGain: null,
  sfxGain: 0.85,
  originalDialogueGainDb: null,
  deepClean: false,
};

export interface TaskRenderOverrides {
  aspectPreset?: AspectPreset | null;
  aspectFit?: AspectFit | null;
  maskMode?: SubtitleMaskMode | null;
  separationMode?: SeparationMode | null;
}

export interface TaskRenderOverridesResponse {
  taskId: string;
  overrides: TaskRenderOverrides;
  hasOverrides: boolean;
}

export interface QuickRenderPreviewMeta {
  maskMode: string | null;
  maskStatus: string | null;
  dialogueSource: string | null;
  aspect: string | null;
}

export interface QuickRenderPreviewResult {
  blob: Blob;
  meta: QuickRenderPreviewMeta;
}

export interface RenderFontCoverageItem {
  family: string;
  languages: string[];
  installed: boolean;
  fileName: string;
}

export interface RenderCapabilitiesResponse {
  bundledFonts: string[];
  fontCoverage?: RenderFontCoverageItem[];
  sep3Configured: boolean;
  sep3Available: boolean;
  sep3Cuda: boolean;
  sep3AiReady?: boolean;
  sep3DeepClean?: boolean;
  sep3DialogueStem?: boolean;
  supportsGpuInpaint?: boolean;
  inpaintConfigured?: boolean;
  inpaintAvailable?: boolean;
  inpaintGpuReady?: boolean;
  inpaintCuda?: boolean;
  inpaintFreeVramGb?: number;
  inpaintMinVramGb?: number;
  inpaintEngines?: string[];
}

export interface RenderJobSummary {
  taskId: string;
  marketId: string;
  state: RenderJobState;
  progressPct: number;
  stage?: string | null;
  outputPath?: string | null;
  fileSize?: number | null;
  message?: string | null;
  hasInstrumental?: boolean;
  subtitleConfig?: RenderSubtitleConfig | null;
  taskOverrides?: TaskRenderOverrides | null;
  effectiveSubtitleConfig?: RenderSubtitleConfig | null;
  updatedAt?: string | null;
}

export interface RenderJobsMapResponse {
  jobs: Record<string, RenderJobSummary>;
}
