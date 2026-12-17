export interface AvatarColorToken {
  id: string;
  bg: string;
  text: string;
  border: string;
}

/**
 * Six Art Bible Warm Editorial Light Studio color pairs.
 * Each text/background pair maintains WCAG 2.2 AA contrast >= 4.5:1.
 */
export const AVATAR_COLOR_PALETTE: readonly AvatarColorToken[] = [
  {
    id: "indigo",
    bg: "bg-indigo-100",
    text: "text-indigo-800",
    border: "border-indigo-200",
  },
  {
    id: "emerald",
    bg: "bg-emerald-100",
    text: "text-emerald-800",
    border: "border-emerald-200",
  },
  {
    id: "amber",
    bg: "bg-amber-100",
    text: "text-amber-900",
    border: "border-amber-200",
  },
  {
    id: "slate",
    bg: "bg-slate-200",
    text: "text-slate-800",
    border: "border-slate-300",
  },
  {
    id: "rose",
    bg: "bg-rose-100",
    text: "text-rose-800",
    border: "border-rose-200",
  },
  {
    id: "teal",
    bg: "bg-teal-100",
    text: "text-teal-800",
    border: "border-teal-200",
  },
] as const;

export function getInitials(fullName?: string, email?: string): string {
  const cleanName = (fullName || "").trim();
  if (cleanName) {
    const parts = cleanName.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      const firstChar = Array.from(parts[0])[0] || "";
      const lastChar = Array.from(parts[parts.length - 1])[0] || "";
      return `${firstChar}${lastChar}`.toLocaleUpperCase("vi-VN");
    }
    if (parts.length === 1) {
      const chars = Array.from(parts[0]);
      return chars.slice(0, 2).join("").toLocaleUpperCase("vi-VN");
    }
  }

  const cleanEmail = (email || "").trim();
  if (cleanEmail) {
    const localPart = cleanEmail.split("@")[0] || cleanEmail;
    const chars = Array.from(localPart);
    if (chars.length > 0) {
      return chars.slice(0, 2).join("").toLocaleUpperCase("vi-VN");
    }
  }

  return "ND";
}

export function getDeterministicAvatarColors(seed: string): AvatarColorToken {
  const normalized = (seed || "nozvi").trim().toLowerCase() || "nozvi";
  let hash = 2166136261;
  for (let i = 0; i < normalized.length; i++) {
    hash ^= normalized.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const index = Math.abs(hash) % AVATAR_COLOR_PALETTE.length;
  return AVATAR_COLOR_PALETTE[index];
}
