interface DriveFolderLinkButtonProps {
  href: string;
  label?: string;
  ariaLabel?: string;
  title?: string;
  variant?: "batch" | "task";
}

export function DriveFolderLinkButton({
  href,
  label = "Mở Google Drive",
  ariaLabel,
  title = "Mở folder đích trên Google Drive",
  variant = "task",
}: DriveFolderLinkButtonProps) {
  const className =
    variant === "batch"
      ? "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-surface hover:bg-elevated border border-subtle text-xs font-semibold text-primary transition-colors"
      : "inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-[11px] font-semibold text-emerald-700 transition-colors";

  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={ariaLabel}
      title={variant === "task" ? title : undefined}
      className={className}
    >
      <span>{label}</span>
      <svg
        aria-hidden="true"
        className="w-3.5 h-3.5"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
        <polyline points="15 3 21 3 21 9" />
        <line x1="10" y1="14" x2="21" y2="3" />
      </svg>
    </a>
  );
}
