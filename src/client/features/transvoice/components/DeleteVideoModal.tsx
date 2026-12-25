import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { useTransVoiceActions } from "../../../contexts/TransVoiceUploadContext.tsx";
import {
  TransVoiceHttpError,
  videoFilesApi,
  type VideoFile,
} from "../../../services/transVoiceApi.ts";
import type { DubTask } from "../../../types/transvoice.ts";
import {
  describeDeleteAction,
  fileKindLabel,
  formatFileSize,
} from "../deleteVideoFiles.ts";

interface DeleteVideoModalProps {
  task: DubTask | null;
  onClose: () => void;
}

export function DeleteVideoModal({ task, onClose }: DeleteVideoModalProps) {
  return task ? <DeleteVideoDialog key={task.id} task={task} onClose={onClose} /> : null;
}

function DeleteVideoDialog({ task, onClose }: { task: DubTask; onClose: () => void }) {
  const { getAccessToken, showToast } = useAuth();
  const { deleteTask, refreshState } = useTransVoiceActions();
  // null while loading or after a failed load: deleting stays locked until the list is known.
  const [files, setFiles] = React.useState<VideoFile[] | null>(null);
  const [selected, setSelected] = React.useState<ReadonlySet<string>>(new Set());
  const [onlySelected, setOnlySelected] = React.useState(false);
  const [error, setError] = React.useState("");
  const [isDeleting, setIsDeleting] = React.useState(false);
  const dialogRef = React.useRef<HTMLDivElement>(null);

  const loadFiles = React.useCallback(async () => {
    setFiles(null);
    try {
      const token = await getAccessToken();
      if (!token) {
        setError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      setFiles((await videoFilesApi.listTaskFiles(token, task.id)).files);
    } catch (err) {
      setError(
        err instanceof TransVoiceHttpError
          ? err.detail
          : "Không thể tải danh sách file của video."
      );
    }
  }, [getAccessToken, task.id]);

  React.useEffect(() => {
    void loadFiles();
  }, [loadFiles]);

  React.useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  React.useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isDeleting) onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isDeleting, onClose]);

  const toggle = (name: string) => {
    setOnlySelected(false);
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(name)) next.add(name);
      return next;
    });
  };

  const action = describeDeleteAction(files ?? [], selected, { onlySelected });
  const losesSource =
    action.mode === "some" &&
    (files ?? []).some((file) => file.kind === "source" && selected.has(file.name));

  const handleDelete = async () => {
    if (!files || action.mode === "none") return;
    setIsDeleting(true);
    setError("");
    try {
      if (action.mode === "all") {
        if (await deleteTask(task.id)) onClose();
        return;
      }
      setOnlySelected(true);
      const token = await getAccessToken();
      if (!token) {
        setError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const names = files.filter((f) => selected.has(f.name)).map((f) => f.name);
      const result = await videoFilesApi.deleteTaskFiles(token, task.id, names);
      void refreshState();
      if (result.failed.length > 0) {
        await loadFiles();
        setError(
          `Chưa xóa được ${result.failed.join(", ")} vì file đang được mở. Hãy đóng chương trình đang dùng file rồi thử lại.`
        );
        return;
      }
      showToast(
        `Đã xóa ${result.deleted.length} file, giải phóng ${formatFileSize(result.freedBytes)}.`,
        "success"
      );
      onClose();
    } catch (err) {
      const isHttpError = err instanceof TransVoiceHttpError;
      if (isHttpError && err.status === 409) await loadFiles();
      setError(isHttpError ? err.detail : "Không thể xóa file đã chọn.");
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 !m-0 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="delete-video-title"
      onClick={() => {
        if (!isDeleting) onClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="w-full max-w-xl max-h-[85vh] flex flex-col gap-4 bg-surface rounded-2xl border border-subtle shadow-card p-6 focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="space-y-1.5">
          <h3
            id="delete-video-title"
            className="text-base sm:text-lg font-bold text-primary tracking-tight font-serif"
          >
            Xóa video
          </h3>
          <p className="text-xs sm:text-sm text-secondary break-words">
            {task.fileName}
          </p>
          <p className="text-xs sm:text-sm text-secondary leading-relaxed">
            Chọn file cần xóa. Không chọn file nào thì xóa toàn bộ video. File đã
            xóa không khôi phục được.
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium break-words"
          >
            {error}
          </div>
        )}

        {files === null ? (
          error ? (
            <button
              type="button"
              onClick={() => {
                setError("");
                void loadFiles();
              }}
              className="self-start px-3 py-1.5 rounded-lg border border-subtle text-primary hover:bg-canvas text-xs font-semibold transition-colors focus:outline-none focus:ring-2 focus:ring-accent"
            >
              Tải lại danh sách
            </button>
          ) : (
            <p role="status" className="text-xs text-secondary">
              Đang tải danh sách file...
            </p>
          )
        ) : files.length === 0 ? (
          <p className="text-xs text-secondary">
            Không còn file nào trong thư mục của video này.
          </p>
        ) : (
          <ul className="min-h-0 overflow-y-auto rounded-xl border border-subtle divide-y divide-subtle">
            {files.map((file) => (
              <li key={file.name}>
                <label className="flex items-center gap-3 px-3 py-2.5 cursor-pointer hover:bg-canvas">
                  <input
                    type="checkbox"
                    checked={selected.has(file.name)}
                    disabled={isDeleting}
                    onChange={() => toggle(file.name)}
                    className="w-4 h-4 shrink-0 rounded accent-indigo-600"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs sm:text-sm font-semibold text-primary">
                      {fileKindLabel(file)}
                    </span>
                    <span className="block text-xs text-secondary break-all">
                      {file.name}
                    </span>
                  </span>
                  <span className="shrink-0 text-xs font-mono text-secondary">
                    {formatFileSize(file.sizeBytes)}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}

        {losesSource && (
          <p
            role="status"
            className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs font-medium"
          >
            Xóa video gốc thì không tách lại phụ đề hoặc render lại video này được
            nữa.
          </p>
        )}

        <div className="flex flex-wrap items-center justify-end gap-3">
          <button
            type="button"
            disabled={isDeleting}
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-subtle text-secondary hover:text-primary hover:bg-canvas text-xs sm:text-sm font-semibold transition-colors focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-50"
          >
            Hủy bỏ
          </button>
          <button
            type="button"
            disabled={files === null || action.mode === "none" || isDeleting}
            onClick={() => void handleDelete()}
            className="px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs sm:text-sm font-semibold shadow-sm transition-colors focus:outline-none focus:ring-2 focus:ring-rose-400 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isDeleting ? "Đang xóa..." : files === null ? "Xóa" : action.label}
          </button>
        </div>
      </div>
    </div>
  );
}
