import React from "react";
import type { LocalDataScanResponse } from "../../../types/transvoice.ts";
import { LocalDataScanCard } from "./LocalDataScanCard.tsx";
import { BTN_PRIMARY, BTN_SECONDARY, TOOLBAR_CONTROL } from "../../../components/ui/uiTokens.ts";

interface IntakeSourceCardsProps {
  fileInputRef: React.RefObject<HTMLInputElement | null>;
  isDragOver: boolean;
  isDriveConnected: boolean;
  hasDriveReadScope: boolean;
  driveLinkUrl: string;
  isScanningLink: boolean;
  onDriveLinkUrlChange: (url: string) => void;
  onScanDriveLink: () => void;
  onReconnectDrive: () => void;
  onOpenDrivePicker: () => void;
  onOpenLocalPicker: () => void;
  onFileInputChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onDragOver: (e: React.DragEvent<HTMLDivElement>) => void;
  onDragLeave: () => void;
  onDrop: (e: React.DragEvent<HTMLDivElement>) => void;
  onScanLocalData?: () => Promise<LocalDataScanResponse | null>;
}

export function IntakeSourceCards({
  fileInputRef,
  isDragOver,
  isDriveConnected,
  hasDriveReadScope,
  driveLinkUrl,
  isScanningLink,
  onDriveLinkUrlChange,
  onScanDriveLink,
  onReconnectDrive,
  onOpenDrivePicker,
  onOpenLocalPicker,
  onFileInputChange,
  onDragOver,
  onDragLeave,
  onDrop,
  onScanLocalData,
}: IntakeSourceCardsProps) {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
      {/* Primary Source: Google Drive Video File Picker + Link Scanner */}
      <div className="lg:col-span-7 bg-surface border border-subtle hover:border-accent/60 rounded-2xl p-3.5 sm:p-4 flex flex-col justify-center gap-2.5 shadow-xs transition-colors">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-accent/10 text-accent flex items-center justify-center shrink-0">
              <svg
                aria-hidden="true"
                className="w-4 h-4"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <rect x="2" y="4" width="20" height="16" rx="2" />
                <polygon points="10 9 15 12 10 15 10 9" />
              </svg>
            </div>
            <h3 className="text-sm font-bold text-primary truncate">
              Chọn file từ Google Drive
            </h3>
          </div>
          <button
            type="button"
            onClick={onOpenDrivePicker}
            className={BTN_SECONDARY}
          >
            Chọn từ Drive
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            onScanDriveLink();
          }}
          className="w-full space-y-2"
        >
          <div className="flex items-center gap-2">
            <input
              type="url"
              value={driveLinkUrl}
              disabled={isScanningLink}
              onChange={(e) => onDriveLinkUrlChange(e.target.value)}
              placeholder="https://drive.google.com/drive/folders/..."
              aria-label="Link folder hoặc file Google Drive"
              className={`${TOOLBAR_CONTROL} flex-1 min-w-0 placeholder:text-muted`}
            />
            <button
              type="submit"
              disabled={isScanningLink || !driveLinkUrl.trim()}
              className={BTN_PRIMARY}
            >
              {isScanningLink ? "Đang quét..." : "Quét video"}
            </button>
          </div>
          {isDriveConnected && !hasDriveReadScope && (
            <div className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-left text-[11px] text-amber-900">
              <span>Cần cấp quyền đọc folder để quét link Google Drive.</span>
              <button
                type="button"
                onClick={onReconnectDrive}
                className="font-semibold text-accent hover:underline shrink-0"
              >
                Kết nối lại
              </button>
            </div>
          )}
        </form>
      </div>

      {/* Secondary Source: Local Resumable Upload Dropzone */}
      <div
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        className={`lg:col-span-5 bg-surface border-2 border-dashed rounded-2xl p-3.5 sm:p-4 flex items-center justify-between gap-3 transition-colors ${
          isDragOver
            ? "border-accent bg-selected/40"
            : "border-subtle hover:border-accent/60"
        }`}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-lg bg-accent/10 text-accent flex items-center justify-center shrink-0">
            <svg
              aria-hidden="true"
              className="w-4 h-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
          </div>
          <h3 className="text-sm font-bold text-primary truncate">
            Kéo thả file video MP4 vào đây
          </h3>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept="video/mp4,video/x-matroska,video/webm,video/quicktime,.mp4,.mkv,.webm,.mov"
          onChange={onFileInputChange}
          aria-label="Tải file video từ máy tính"
          className="hidden"
        />
        <button
          type="button"
          onClick={onOpenLocalPicker}
          className={BTN_SECONDARY}
        >
          Chọn file từ máy
        </button>
      </div>

      {onScanLocalData && <LocalDataScanCard onScan={onScanLocalData} />}
    </div>
  );
}
