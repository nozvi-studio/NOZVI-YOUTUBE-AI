import type { SubtitleMaskMode } from "../types/render.ts";

export interface MaskModeOption {
  value: SubtitleMaskMode | "";
  label: string;
  disabled: boolean;
}

const MASK_MODE_ORDER: SubtitleMaskMode[] = ["blur", "box", "inpaint", "none"];

const MASK_MODE_LABELS: Record<SubtitleMaskMode, string> = {
  blur: "Làm mờ",
  box: "Dải đen",
  inpaint: "Xóa AI",
  none: "Không che",
};

export function formatMaskModeLabel(mode: SubtitleMaskMode): string {
  return MASK_MODE_LABELS[mode] ?? MASK_MODE_LABELS.blur;
}

/** Per-video mask choices: "" follows Settings, the rest override it for this video. */
export function buildMaskModeOptions(
  globalMode: SubtitleMaskMode,
  { inpaintAvailable, current }: { inpaintAvailable: boolean; current: SubtitleMaskMode | null }
): MaskModeOption[] {
  return [
    { value: "", label: `Theo Cài đặt (${formatMaskModeLabel(globalMode)})`, disabled: false },
    ...MASK_MODE_ORDER.map((mode) => ({
      value: mode,
      label: MASK_MODE_LABELS[mode],
      disabled: mode === "inpaint" && !inpaintAvailable && current !== "inpaint",
    })),
  ];
}

export function maskOverrideFromSelect(value: string): SubtitleMaskMode | null {
  return (MASK_MODE_ORDER as string[]).includes(value) ? (value as SubtitleMaskMode) : null;
}
