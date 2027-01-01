import {
  DEFAULT_RENDER_SUBTITLE_CONFIG,
  type RenderSubtitleConfig,
  type SubtitleMaskMode,
} from "../types/render.ts";
import { aspectFromValue, formatAspectShort } from "./renderAspectOptions.ts";

export const RENDER_SUBTITLE_STORAGE_KEY = "nozvi.render.subtitleConfig.v1";
const PENDING_SETTINGS_SECTION_KEY = "nozvi.settings.pendingSection.v1";

export const VIDEO_SPEED_MIN = 0.95;
export const VIDEO_SPEED_MAX = 1.1;
export const VIDEO_SPEED_OPTIONS: readonly number[] = [
  0.95, 0.97, 0.98, 1.0, 1.02, 1.03, 1.05, 1.07, 1.08, 1.1,
];

export function getVideoSpeedOptions(current: number): number[] {
  const rounded = Math.round(current * 100) / 100;
  if (VIDEO_SPEED_OPTIONS.some((v) => Math.abs(v - rounded) < 0.001)) {
    return [...VIDEO_SPEED_OPTIONS];
  }
  return [...VIDEO_SPEED_OPTIONS, rounded].sort((a, b) => a - b);
}

export function loadSavedSubtitleConfig(): RenderSubtitleConfig {
  try {
    const raw = window.localStorage.getItem(RENDER_SUBTITLE_STORAGE_KEY);
    if (!raw) return DEFAULT_RENDER_SUBTITLE_CONFIG;
    const parsed = JSON.parse(raw) as Partial<RenderSubtitleConfig>;
    return {
      enabled:
        typeof parsed.enabled === "boolean"
          ? parsed.enabled
          : DEFAULT_RENDER_SUBTITLE_CONFIG.enabled,
      maskMode:
        parsed.maskMode === "blur" ||
        parsed.maskMode === "box" ||
        parsed.maskMode === "none" ||
        parsed.maskMode === "inpaint"
          ? parsed.maskMode
          : DEFAULT_RENDER_SUBTITLE_CONFIG.maskMode,
      inpaintFallback:
        parsed.inpaintFallback === "blur" || parsed.inpaintFallback === "box"
          ? parsed.inpaintFallback
          : DEFAULT_RENDER_SUBTITLE_CONFIG.inpaintFallback,
      marginBottomPct:
        typeof parsed.marginBottomPct === "number" &&
        Number.isFinite(parsed.marginBottomPct)
          ? Math.max(0, Math.min(40, parsed.marginBottomPct))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.marginBottomPct,
      maskHeightPct:
        typeof parsed.maskHeightPct === "number" &&
        Number.isFinite(parsed.maskHeightPct)
          ? Math.max(4, Math.min(35, parsed.maskHeightPct))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.maskHeightPct,
      blurStrength:
        typeof parsed.blurStrength === "number" &&
        Number.isFinite(parsed.blurStrength)
          ? Math.max(2, Math.min(30, Math.round(parsed.blurStrength)))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.blurStrength,
      fontSize:
        typeof parsed.fontSize === "number" && Number.isFinite(parsed.fontSize)
          ? Math.max(0, Math.min(120, Math.round(parsed.fontSize)))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.fontSize,
      fontName:
        typeof parsed.fontName === "string" && parsed.fontName.trim().length > 0
          ? parsed.fontName.trim().slice(0, 80)
          : null,
      videoSpeed:
        typeof parsed.videoSpeed === "number" &&
        Number.isFinite(parsed.videoSpeed)
          ? Math.max(
              VIDEO_SPEED_MIN,
              Math.min(VIDEO_SPEED_MAX, parsed.videoSpeed)
            )
          : DEFAULT_RENDER_SUBTITLE_CONFIG.videoSpeed,
      aspectPreset:
        aspectFromValue(parsed.aspectPreset) ??
        DEFAULT_RENDER_SUBTITLE_CONFIG.aspectPreset,
      aspectFit:
        parsed.aspectFit === "pad" ||
        parsed.aspectFit === "crop" ||
        parsed.aspectFit === "blur_bg"
          ? parsed.aspectFit
          : DEFAULT_RENDER_SUBTITLE_CONFIG.aspectFit,
      separationMode:
        parsed.separationMode === "fast_2stem" ||
        parsed.separationMode === "cinematic_3stem"
          ? parsed.separationMode
          : DEFAULT_RENDER_SUBTITLE_CONFIG.separationMode,
      voiceGain:
        typeof parsed.voiceGain === "number" &&
        Number.isFinite(parsed.voiceGain)
          ? Math.max(0, Math.min(2, parsed.voiceGain))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.voiceGain,
      musicGain:
        typeof parsed.musicGain === "number" &&
        Number.isFinite(parsed.musicGain)
          ? Math.max(0, Math.min(2, parsed.musicGain))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.musicGain,
      musicDuckGain:
        typeof parsed.musicDuckGain === "number" &&
        Number.isFinite(parsed.musicDuckGain)
          ? Math.max(0, Math.min(1, parsed.musicDuckGain))
          : null,
      sfxGain:
        typeof parsed.sfxGain === "number" && Number.isFinite(parsed.sfxGain)
          ? Math.max(0, Math.min(2, parsed.sfxGain))
          : DEFAULT_RENDER_SUBTITLE_CONFIG.sfxGain,
      originalDialogueGainDb:
        typeof parsed.originalDialogueGainDb === "number" &&
        Number.isFinite(parsed.originalDialogueGainDb)
          ? Math.max(-40, Math.min(0, parsed.originalDialogueGainDb))
          : null,
      deepClean:
        typeof parsed.deepClean === "boolean"
          ? parsed.deepClean
          : DEFAULT_RENDER_SUBTITLE_CONFIG.deepClean,
    };
  } catch {
    return DEFAULT_RENDER_SUBTITLE_CONFIG;
  }
}

export function saveSubtitleConfig(next: RenderSubtitleConfig): void {
  try {
    window.localStorage.setItem(
      RENDER_SUBTITLE_STORAGE_KEY,
      JSON.stringify(next)
    );
  } catch {
    // Ignore storage quota issues
  }
}

function formatMaskShort(mode: SubtitleMaskMode): string {
  if (mode === "inpaint") return "Xóa AI";
  if (mode === "box") return "Dải đen";
  if (mode === "blur") return "Làm mờ";
  return "Tắt xóa chữ";
}

export function formatRenderConfigSummary(
  cfg: RenderSubtitleConfig
): string {
  const is3Stem = (cfg.separationMode ?? "fast_2stem") === "cinematic_3stem";
  const speed = (cfg.videoSpeed ?? 1.0).toFixed(2);
  return [
    is3Stem ? "Âm thanh: 3 lớp" : "Âm thanh: 2 lớp",
    `Khung: ${formatAspectShort(cfg.aspectPreset)}`,
    `Tốc độ: ${speed}x`,
    cfg.enabled
      ? `Phụ đề: Bật (${formatMaskShort(cfg.maskMode)})`
      : "Phụ đề: Tắt",
  ].join(" · ");
}

export function setPendingSettingsSection(sectionId: string): void {
  try {
    window.sessionStorage.setItem(PENDING_SETTINGS_SECTION_KEY, sectionId);
  } catch {
    // Ignore storage issues
  }
}

export function consumePendingSettingsSection(): string | null {
  try {
    const val = window.sessionStorage.getItem(PENDING_SETTINGS_SECTION_KEY);
    if (val) {
      window.sessionStorage.removeItem(PENDING_SETTINGS_SECTION_KEY);
      return val;
    }
    return null;
  } catch {
    return null;
  }
}
