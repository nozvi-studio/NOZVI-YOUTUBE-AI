import type { DubTask, VideoSourceType } from "../../../../types/transvoice.ts";
import type { StatusFilterTab } from "../VideoListShared.tsx";

export type RenderFilterId =
  | "all"
  | "ready_for_render"
  | "processing"
  | "ready"
  | "failed";

export type SourceFilterId = "all" | VideoSourceType;

export const RENDER_FILTER_TABS: readonly StatusFilterTab<RenderFilterId>[] = [
  { key: "all", label: "Tất cả" },
  { key: "ready_for_render", label: "Sẵn sàng render" },
  { key: "processing", label: "Đang render" },
  { key: "ready", label: "Đã xuất video" },
  { key: "failed", label: "Lỗi" },
];

export const ACTIVE_RENDER_STATES = new Set(["queued", "separating", "mixing"]);
export const ACTIVE_SRT_STATUSES = new Set<DubTask["status"]>([
  "uploading",
  "queued",
  "downloading",
  "extracting",
  "transcribing",
  "uploading_output",
]);
