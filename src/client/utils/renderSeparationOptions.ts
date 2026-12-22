import type { SeparationMode } from "../types/render.ts";

export interface SeparationOption {
  value: SeparationMode | "";
  label: string;
  disabled: boolean;
}

const SEPARATION_ORDER: SeparationMode[] = ["fast_2stem", "cinematic_3stem"];

const SEPARATION_LABELS: Record<SeparationMode, string> = {
  fast_2stem: "2 lớp",
  cinematic_3stem: "3 lớp",
};

/** Per-video separation choices: "" follows Settings, the rest override it for this video. */
export function buildSeparationOptions(
  globalMode: SeparationMode,
  { sep3Selectable, current }: { sep3Selectable: boolean; current: SeparationMode | null }
): SeparationOption[] {
  const globalLabel = SEPARATION_LABELS[globalMode] ?? SEPARATION_LABELS.fast_2stem;
  return [
    { value: "", label: `Theo Cài đặt (${globalLabel})`, disabled: false },
    ...SEPARATION_ORDER.map((mode) => ({
      value: mode,
      label: SEPARATION_LABELS[mode],
      // Keep a 3-stem choice already saved on the video visible even when the service is down.
      disabled: mode === "cinematic_3stem" && !sep3Selectable && current !== "cinematic_3stem",
    })),
  ];
}

export function separationOverrideFromSelect(value: string): SeparationMode | null {
  return (SEPARATION_ORDER as string[]).includes(value) ? (value as SeparationMode) : null;
}
