import {
  AVATAR_COLOR_PALETTE,
  getDeterministicAvatarColors,
  getInitials,
} from "../../utils/avatarUtils.ts";

export { AVATAR_COLOR_PALETTE, getDeterministicAvatarColors, getInitials };

export interface UserAvatarProps {
  fullName?: string;
  email?: string;
  seed?: string;
  size?: "sm" | "md" | "lg";
  className?: string;
}

const SIZE_CLASSES: Record<"sm" | "md" | "lg", string> = {
  sm: "w-7 h-7 text-[11px]",
  md: "w-9 h-9 text-xs",
  lg: "w-11 h-11 text-sm",
};

export function UserAvatar({
  fullName,
  email,
  seed,
  size = "md",
  className = "",
}: UserAvatarProps) {
  const initials = getInitials(fullName, email);
  const colors = getDeterministicAvatarColors(seed || email || fullName || "nozvi");
  const displayLabel = fullName?.trim() || email?.trim() || "Người dùng";

  return (
    <span
      role="img"
      aria-label={`Ảnh đại diện của ${displayLabel}`}
      className={`inline-flex items-center justify-center rounded-full border font-mono font-bold tracking-tight select-none flex-shrink-0 ${SIZE_CLASSES[size]} ${colors.bg} ${colors.text} ${colors.border} ${className}`.trim()}
    >
      {initials}
    </span>
  );
}
