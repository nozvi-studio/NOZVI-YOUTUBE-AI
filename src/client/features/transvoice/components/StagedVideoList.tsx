import type {
  DriveSelectedVideo,
  OcrBand,
  PipelineStepKey,
} from "../../../types/transvoice.ts";
import { formatFileSize } from "../../../utils/transvoiceLabels.ts";

export type StagedItem =
  | {
      key: string;
      source: "gdrive";
      video: DriveSelectedVideo;
      fileName: string;
      fileSize: number;
      pipelineSteps?: PipelineStepKey[];
      targetMarketId?: string | null;
      targetMarketIds?: string[];
      ocrBand?: OcrBand | null;
      filmId?: string | null;
    }
  | {
      key: string;
      source: "upload";
      file: File;
      fileName: string;
      fileSize: number;
      pipelineSteps?: PipelineStepKey[];
      targetMarketId?: string | null;
      targetMarketIds?: string[];
      ocrBand?: OcrBand | null;
      filmId?: string | null;
    };

interface StagedVideoListProps {
  stagedSource: "gdrive" | "upload" | null;
  stagedItems: StagedItem[];
  canSubmit: boolean;
  isSubmitting: boolean;
  onRemoveItem: (itemKey: string) => void;
  onAddMoreDriveFiles: () => void;
  onResetDraft: () => void;
  onSubmit: () => void;
}

export function StagedVideoList({
  stagedSource,
  stagedItems,
  canSubmit,
  isSubmitting,
  onRemoveItem,
  onAddMoreDriveFiles,
  onResetDraft,
  onSubmit,
}: StagedVideoListProps) {
  if (stagedItems.length === 0) {
    return null;
  }

  return (
    <section
      aria-label="Cấu hình lô video chuẩn bị gửi"
      className="bg-surface border border-subtle rounded-2xl p-5 sm:p-6 space-y-5 shadow-xs"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-subtle pb-4">
        <div className="space-y-0.5">
          <h3 className="text-sm font-bold text-primary">
            Danh sách chuẩn bị gửi ({stagedItems.length} video)
          </h3>
          <p className="text-xs text-muted">
            Nguồn: {stagedSource === "gdrive" ? "Google Drive" : "Tải từ máy tính"}
          </p>
        </div>
        <div className="flex items-center gap-3 self-start sm:self-auto">
          {stagedSource === "gdrive" && (
            <button
              type="button"
              onClick={onAddMoreDriveFiles}
              className="px-3 py-1.5 rounded-lg bg-canvas hover:bg-elevated border border-subtle text-xs font-semibold text-primary transition-colors"
            >
              Chọn thêm file
            </button>
          )}
          <button
            type="button"
            onClick={onResetDraft}
            className="text-xs font-semibold text-secondary hover:text-rose-700"
          >
            Xóa danh sách
          </button>
        </div>
      </div>

      {/* Staged File List */}
      <div className="overflow-x-auto border border-subtle rounded-xl">
        <table className="w-full text-left border-collapse">
          <tbody className="divide-y divide-subtle">
            {stagedItems.map((item) => (
              <tr key={item.key} className="bg-canvas/40">
                <td className="px-4 py-3 min-w-0">
                  <p className="text-xs font-semibold text-primary truncate">
                    {item.fileName}
                  </p>
                  <p className="text-[11px] font-mono text-muted">
                    {formatFileSize(item.fileSize)}
                  </p>
                </td>
                <td className="px-4 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => onRemoveItem(item.key)}
                    className="px-2 py-1 rounded-md text-[11px] font-semibold text-secondary hover:text-rose-700 hover:bg-rose-50"
                  >
                    Bỏ
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-end">
        <button
          type="button"
          disabled={!canSubmit}
          onClick={onSubmit}
          className="px-5 py-2.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors shadow-xs disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isSubmitting ? "Đang gửi lô xử lý..." : "Bắt đầu xử lý lô"}
        </button>
      </div>
    </section>
  );
}
