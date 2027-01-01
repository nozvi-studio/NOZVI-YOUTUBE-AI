import type { AspectPreset } from "../types/render.ts";

export interface AspectOption {
  value: AspectPreset;
  label: string;
}

/** Every output frame the app offers; the sizes live in the backend (`ASPECT_PRESET_DIMENSIONS`). */
export const ASPECT_OPTIONS: readonly AspectOption[] = [
  { value: "original", label: "Giữ nguyên gốc" },
  { value: "16:9", label: "16:9 · ngang (YouTube)" },
  { value: "9:16", label: "9:16 · dọc (Shorts, TikTok, Reels)" },
  { value: "4:3", label: "4:3 · ngang" },
  { value: "3:4", label: "3:4 · dọc" },
  { value: "1:1", label: "1:1 · vuông" },
  { value: "4:5", label: "4:5 · dọc (Facebook, Instagram)" },
  { value: "21:9", label: "21:9 · màn ảnh rộng" },
];

export function aspectFromValue(value: unknown): AspectPreset | null {
  return ASPECT_OPTIONS.find((option) => option.value === value)?.value ?? null;
}

export function formatAspectShort(preset: AspectPreset | null | undefined): string {
  return !preset || preset === "original" ? "Gốc" : preset;
}
