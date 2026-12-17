interface StageProgressBarProps {
  ariaLabel: string;
  progressPct: number;
  status: string;
}

export function StageProgressBar({
  ariaLabel,
  progressPct,
  status,
}: StageProgressBarProps) {
  const clamped = Math.max(0, Math.min(100, progressPct));
  const barTone =
    status === "completed"
      ? "bg-emerald-500"
      : status === "failed"
      ? "bg-rose-500"
      : status === "cancelled"
      ? "bg-border-strong"
      : "bg-accent";

  return (
    <div className="flex items-center gap-2.5">
      <div
        role="progressbar"
        aria-label={ariaLabel}
        aria-valuenow={clamped}
        aria-valuemin={0}
        aria-valuemax={100}
        className="flex-1 h-2 rounded-full bg-elevated overflow-hidden"
      >
        <div
          className={`h-full rounded-full transition-all duration-300 ${barTone}`}
          style={{ width: `${clamped}%` }}
        />
      </div>
      <span className="font-mono text-[11px] text-secondary w-9 text-right">
        {clamped}%
      </span>
    </div>
  );
}
