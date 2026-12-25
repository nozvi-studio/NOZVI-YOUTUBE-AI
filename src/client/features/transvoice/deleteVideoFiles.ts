import type { VideoFile } from "../../services/transVoiceApi.ts";

const KIND_LABELS: Record<VideoFile["kind"], string> = {
  source: "Video gốc",
  srt: "Phụ đề gốc",
  translation: "Bản dịch",
  narration: "Giọng đọc",
  render: "Video đã render",
  stem: "Nhạc đã tách",
  other: "File khác",
};

export function fileKindLabel(file: Pick<VideoFile, "kind" | "marketCode">): string {
  const label = KIND_LABELS[file.kind];
  return file.marketCode ? `${label} ${file.marketCode}` : label;
}

export function formatFileSize(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = Math.max(0, bytes);
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1;
  return `${value.toFixed(digits).replace(".", ",")} ${units[unit]}`;
}

/**
 * Nothing ticked and everything ticked both mean the whole video. With `onlySelected`, set after
 * a failed attempt to delete some files, a retry can never grow into the whole video.
 */
export function describeDeleteAction(
  files: VideoFile[],
  selected: ReadonlySet<string>,
  { onlySelected = false }: { onlySelected?: boolean } = {}
): { mode: "all" | "some" | "none"; label: string } {
  const total = (list: VideoFile[]) =>
    formatFileSize(list.reduce((sum, file) => sum + file.sizeBytes, 0));
  const chosen = files.filter((file) => selected.has(file.name));
  if (onlySelected && chosen.length === 0) {
    return { mode: "none", label: "Chọn file cần xóa" };
  }
  if (files.length === 0) return { mode: "all", label: "Xóa video" };
  if (
    !onlySelected &&
    (chosen.length === 0 || chosen.length === files.length)
  ) {
    return { mode: "all", label: `Xóa toàn bộ video (${total(files)})` };
  }
  return {
    mode: "some",
    label: `Xóa ${chosen.length} file đã chọn (${total(chosen)})`,
  };
}
