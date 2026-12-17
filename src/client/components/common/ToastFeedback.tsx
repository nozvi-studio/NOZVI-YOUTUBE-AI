import type { ToastState } from "../../contexts/AuthContext.tsx";

interface ToastFeedbackProps {
  toast: ToastState | null;
  onClose: () => void;
}

export function ToastFeedback({ toast, onClose }: ToastFeedbackProps) {
  if (!toast) return null;

  const typeStyles = {
    success: "bg-emerald-50 border-emerald-200 text-emerald-800",
    error: "bg-rose-50 border-rose-200 text-rose-800",
    info: "bg-amber-50 border-amber-200 text-amber-800",
  }[toast.type];

  const dotStyles = {
    success: "bg-emerald-500",
    error: "bg-rose-500",
    info: "bg-amber-500",
  }[toast.type];

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed bottom-5 right-5 z-50 flex items-center gap-3 px-4 py-3 rounded-xl border shadow-card transition-all duration-200 animate-in fade-in slide-in-from-bottom-2 max-w-md bg-surface border-line-subtle"
    >
      <span className={`inline-block w-2.5 h-2.5 rounded-full ${dotStyles} flex-shrink-0`} />
      <p className={`text-xs sm:text-sm font-medium ${typeStyles} bg-transparent flex-1`}>
        {toast.message}
      </p>
      <button
        type="button"
        onClick={onClose}
        className="text-muted hover:text-primary text-xs font-semibold px-1 py-0.5 rounded hover:bg-canvas transition-colors"
        aria-label="Đóng thông báo"
      >
        Đóng
      </button>
    </div>
  );
}
