import React from "react";
import type {
  LocalDataFolderItem,
  LocalDataScanResponse,
} from "../../../types/transvoice.ts";
import { formatFileSize } from "../../../utils/transvoiceLabels.ts";
import {
  BADGE_ACCENT,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BTN_PRIMARY,
  BTN_SECONDARY,
} from "../../../components/ui/uiTokens.ts";

interface LocalDataScanCardProps {
  onScan: () => Promise<LocalDataScanResponse | null>;
}

const PREVIEW_LIMIT = 8;

function FolderStageChips({ folder }: { folder: LocalDataFolderItem }) {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {folder.hasOriginalSrt ? (
        <span className={BADGE_EMERALD}>Có SRT</span>
      ) : (
        <span className={BADGE_NEUTRAL}>Chưa có SRT</span>
      )}
      {folder.translatedMarkets.length > 0 && (
        <span className={BADGE_ACCENT} title="Phụ đề đã dịch">
          Dịch: {folder.translatedMarkets.join(", ")}
        </span>
      )}
      {folder.narrationMarkets.length > 0 && (
        <span className={BADGE_ACCENT} title="Giọng đọc đã tạo">
          TTS: {folder.narrationMarkets.join(", ")}
        </span>
      )}
      {folder.renderedMarkets.length > 0 && (
        <span className={BADGE_EMERALD} title="Video đã render">
          Video: {folder.renderedMarkets.join(", ")}
        </span>
      )}
    </div>
  );
}

export function LocalDataScanCard({ onScan }: LocalDataScanCardProps) {
  const [isScanning, setIsScanning] = React.useState(false);
  const [result, setResult] = React.useState<LocalDataScanResponse | null>(
    null
  );
  const [showAll, setShowAll] = React.useState(false);

  const handleScan = async () => {
    if (isScanning) return;
    setIsScanning(true);
    try {
      const next = await onScan();
      if (next) {
        setResult(next);
        setShowAll(false);
      }
    } finally {
      setIsScanning(false);
    }
  };

  const visibleFolders = result
    ? showAll
      ? result.folders
      : result.folders.slice(0, PREVIEW_LIMIT)
    : [];

  return (
    <div className="lg:col-span-12 bg-surface border border-subtle rounded-2xl p-3.5 sm:p-4 flex flex-col gap-2.5 shadow-xs">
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
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
            </svg>
          </div>
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-primary truncate">
              Video có sẵn trong folder dữ liệu trên máy
            </h3>
            {result && (
              <p className="text-[11px] text-secondary">
                Tìm thấy {result.totalFolders} folder video · Quét lúc{" "}
                {new Date(result.scannedAt).toLocaleTimeString("vi-VN")}
              </p>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={() => void handleScan()}
          disabled={isScanning}
          className={result ? BTN_SECONDARY : BTN_PRIMARY}
        >
          {isScanning ? "Đang quét..." : result ? "Quét lại" : "Quét folder"}
        </button>
      </div>

      {result && result.folders.length === 0 && (
        <p className="text-xs text-secondary">
          Chưa có folder video nào trong folder dữ liệu trên máy.
        </p>
      )}

      {visibleFolders.length > 0 && (
        <ul className="divide-y divide-subtle border border-subtle rounded-xl overflow-hidden">
          {visibleFolders.map((folder) => (
            <li
              key={folder.folderName}
              className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div className="min-w-0">
                <p
                  className="font-semibold text-primary truncate"
                  title={folder.fileName}
                >
                  {folder.fileName}
                </p>
                <p className="text-[11px] text-muted">
                  {folder.hasSourceVideo
                    ? formatFileSize(folder.fileSize)
                    : "Không có video gốc"}
                </p>
              </div>
              <FolderStageChips folder={folder} />
            </li>
          ))}
        </ul>
      )}

      {result && result.folders.length > PREVIEW_LIMIT && (
        <button
          type="button"
          onClick={() => setShowAll((v) => !v)}
          className="self-start text-[11px] font-semibold text-accent hover:underline"
        >
          {showAll
            ? "Thu gọn danh sách"
            : `Xem tất cả ${result.folders.length} folder`}
        </button>
      )}
    </div>
  );
}
