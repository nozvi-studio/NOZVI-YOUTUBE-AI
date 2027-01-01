/**
 * Shared Tailwind UI tokens for TransVoice Pipeline tables, buttons, badges,
 * and toolbars so Steps 1-4 maintain identical heights and visual rhythm.
 */

export const BTN_BASE =
  "h-8 px-3 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap transition-colors disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer";

export const BTN_PRIMARY = `${BTN_BASE} bg-accent hover:bg-accent-hover text-white shadow-xs`;
export const BTN_SUCCESS = `${BTN_BASE} bg-emerald-600 hover:bg-emerald-500 text-white shadow-xs`;
export const BTN_SUCCESS_SOFT = `${BTN_BASE} bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200`;
export const BTN_ACCENT_SOFT = `${BTN_BASE} bg-selected hover:bg-indigo-100 text-accent border border-indigo-200`;
export const BTN_SECONDARY = `${BTN_BASE} bg-canvas hover:bg-elevated text-primary border border-subtle`;
export const BTN_GHOST = `${BTN_BASE} bg-surface hover:bg-canvas text-secondary hover:text-primary border border-subtle`;
export const BTN_DANGER = `${BTN_BASE} bg-surface hover:bg-rose-50 text-rose-700 border border-subtle hover:border-rose-200`;

export const BADGE_BASE =
  "h-6 px-2.5 rounded-full text-[11px] font-semibold inline-flex items-center justify-center whitespace-nowrap leading-none border";

export const BADGE_EMERALD = `${BADGE_BASE} bg-emerald-50 text-emerald-700 border-emerald-200`;
export const BADGE_AMBER = `${BADGE_BASE} bg-amber-50 text-amber-800 border-amber-200`;
export const BADGE_ACCENT = `${BADGE_BASE} bg-selected text-accent border-indigo-200`;
export const BADGE_ROSE = `${BADGE_BASE} bg-rose-50 text-rose-700 border-rose-200`;
export const BADGE_NEUTRAL = `${BADGE_BASE} bg-canvas text-secondary border-subtle`;

export const FILTER_PILL_BASE =
  "h-8 px-3 rounded-lg text-xs font-medium inline-flex items-center justify-center whitespace-nowrap transition-colors cursor-pointer";

export const FILTER_PILL_ACTIVE = `${FILTER_PILL_BASE} bg-accent text-white`;
export const FILTER_PILL_INACTIVE = `${FILTER_PILL_BASE} bg-canvas text-secondary hover:text-primary border border-subtle`;

export const TOOLBAR_CONTROL =
  "h-8 px-3 rounded-lg bg-canvas border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent";

export const TABLE_CARD =
  "bg-surface border border-subtle rounded-2xl overflow-hidden shadow-xs";

export const TABLE_CARD_HEADER =
  "px-5 py-3.5 border-b border-subtle bg-canvas/50 flex flex-wrap items-center justify-between gap-3";

export const TABLE_TOOLBAR =
  "px-5 py-2.5 border-b border-subtle flex flex-wrap items-center justify-between gap-2.5 bg-surface";

export const TABLE_HEAD_ROW =
  "border-b border-subtle text-[11px] uppercase tracking-wider text-muted bg-canvas/30";

export const VIDEO_TABLE_CLASS =
  "w-full min-w-[960px] table-fixed text-left border-collapse";

// `status` has no width: it takes what the other columns leave. `actions` holds three buttons
// of fixed size, so a percentage would cut the last one on small windows.
export const VIDEO_TABLE_COLS = {
  video: "w-[21%]",
  source: "w-[15%]",
  steps: "w-[16%]",
  status: "",
  actions: "w-[290px]",
} as const;

/** Step 4: the steps column also holds the named per-video choices. */
export const RENDER_TABLE_COLS = {
  ...VIDEO_TABLE_COLS,
  video: "w-[18%]",
  source: "w-[14%]",
  steps: "w-[248px]",
} as const;

export const BTN_ACTION_RUN = "min-w-[84px]";
export const BTN_ACTION_DETAIL = "min-w-[92px]";
export const BTN_ACTION_DELETE = "min-w-[52px]";

export const PROGRESS_TRACK =
  "h-1.5 rounded-full bg-elevated overflow-hidden";

export const ERROR_TEXT_SM =
  "text-[11px] text-rose-700 leading-snug line-clamp-2";

export const EMPTY_STATE_CARD =
  "bg-surface border border-subtle rounded-2xl p-8 text-center space-y-3 shadow-xs";
