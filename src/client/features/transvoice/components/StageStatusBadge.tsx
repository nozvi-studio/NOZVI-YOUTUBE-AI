import { BADGE_BASE } from "../../../components/ui/uiTokens.ts";

interface StageStatusBadgeProps {
  status: string;
  label: string;
}

export function getStatusPillClasses(status: string): string {
  switch (status) {
    case "completed":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "failed":
    case "partial_failed":
      return "bg-rose-50 text-rose-700 border-rose-200";
    case "cancelled":
      return "bg-elevated text-secondary border-subtle";
    case "queued":
    case "pending":
      return "bg-amber-50 text-amber-800 border-amber-200";
    default:
      return "bg-selected text-accent border-indigo-200";
  }
}

export function StageStatusBadge({ status, label }: StageStatusBadgeProps) {
  return (
    <span className={`${BADGE_BASE} ${getStatusPillClasses(status)}`}>
      {label}
    </span>
  );
}
