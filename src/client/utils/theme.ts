import { useCallback, useState } from "react";

// Light/dark appearance, stored per machine. src/client/index.html applies the same rule
// before the first paint so the page never flashes white.
export type ThemeMode = "dark" | "light";

export const THEME_STORAGE_KEY = "nozvi.theme";

interface ThemeRoot {
  classList: { toggle(token: string, force?: boolean): unknown };
  style: { colorScheme?: string };
}

function defaultStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function defaultRoot(): ThemeRoot | null {
  return typeof document === "undefined" ? null : document.documentElement;
}

export function readStoredTheme(
  storage: Pick<Storage, "getItem"> | null = defaultStorage()
): ThemeMode {
  try {
    return storage?.getItem(THEME_STORAGE_KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function applyTheme(mode: ThemeMode, root: ThemeRoot | null = defaultRoot()): void {
  if (!root) return;
  root.classList.toggle("dark", mode === "dark");
  root.style.colorScheme = mode;
}

export function saveTheme(
  mode: ThemeMode,
  storage: Pick<Storage, "setItem"> | null = defaultStorage()
): void {
  try {
    storage?.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // Storage blocked: the choice still applies for this session.
  }
}

export function useTheme(): [ThemeMode, (mode: ThemeMode) => void] {
  const [mode, setMode] = useState<ThemeMode>(() => readStoredTheme());
  const update = useCallback((next: ThemeMode) => {
    applyTheme(next);
    saveTheme(next);
    setMode(next);
  }, []);
  return [mode, update];
}
