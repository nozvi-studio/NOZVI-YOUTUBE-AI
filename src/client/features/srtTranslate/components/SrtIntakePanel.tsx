import { useRef, useState } from "react";
import { BTN_SECONDARY, TABLE_CARD } from "../../../components/ui/uiTokens.ts";
import { selectSrtFiles, type RejectedSrtFile } from "../srtJobs.ts";

interface SrtIntakePanelProps {
  /** Sends the files to the list and resolves to the ones that were refused. */
  onUpload: (files: File[]) => Promise<RejectedSrtFile[]>;
}

export function SrtIntakePanel({ onUpload }: SrtIntakePanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [rejected, setRejected] = useState<RejectedSrtFile[]>([]);
  const [isDragOver, setIsDragOver] = useState(false);
  const [isSending, setIsSending] = useState(false);

  const upload = async (list: FileList | null) => {
    if (isSending || !list?.length) return;
    const chosen = selectSrtFiles(Array.from(list));
    setRejected(chosen.rejected);
    if (chosen.accepted.length === 0) return;
    setIsSending(true);
    try {
      const refused = await onUpload(chosen.accepted);
      setRejected([...chosen.rejected, ...refused]);
    } finally {
      setIsSending(false);
    }
  };

  return (
    <section aria-label="Thêm file SRT" className={`${TABLE_CARD} p-4 sm:p-5 space-y-3`}>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragOver(false);
          void upload(e.dataTransfer.files);
        }}
        className={`border-2 border-dashed rounded-2xl px-4 py-6 flex flex-wrap items-center justify-center gap-3 transition-colors ${
          isDragOver ? "border-accent bg-selected/40" : "border-subtle hover:border-accent/60"
        }`}
      >
        <span className="text-sm font-bold text-primary">Kéo thả file SRT vào đây</span>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".srt"
          aria-label="Chọn file SRT từ máy"
          className="hidden"
          onChange={(e) => {
            void upload(e.target.files);
            // Lets the same file be chosen again.
            e.target.value = "";
          }}
        />
        <button
          type="button"
          disabled={isSending}
          onClick={() => inputRef.current?.click()}
          className={BTN_SECONDARY}
        >
          {isSending ? "Đang tải lên..." : "Chọn file từ máy"}
        </button>
      </div>

      {rejected.length > 0 && (
        <ul
          role="alert"
          className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-xl px-3 py-2 space-y-1"
        >
          {rejected.map((item, i) => (
            <li key={i} className="break-words">
              <span className="font-semibold">{item.fileName}</span>: {item.reason}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
