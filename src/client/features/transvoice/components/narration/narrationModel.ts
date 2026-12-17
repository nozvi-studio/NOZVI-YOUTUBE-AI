export type Voice = "male" | "female";
export type QcReason =
  | "empty"
  | "internal_silence"
  | "shrill"
  | "pitch_mismatch"
  | "voice_drift";
export type LineQc = {
  status: "ok" | "recovered" | "flagged";
  reason?: QcReason | null;
  finalReason?: QcReason | null;
  retried?: boolean;
  deess?: boolean;
  maxInternalSilenceMs?: number;
  highBandRatio?: number | null;
  medianF0Hz?: number | null;
  speakerSimilarity?: number | null;
  climax?: boolean;
  climaxRelaxed?: string | null;
};
export type Line = {
  index?: number;
  group: number;
  start: number;
  end: number;
  original: string;
  text: string;
  warnings: string[];
  speaker: number;
  confirmed: boolean;
  qc?: LineQc;
  climax?: boolean;
  climaxScore?: number;
  climaxManual?: boolean;
  character?: number | null;
  roleSource?: string | null;
};
export type Draft = {
  provider?: string;
  speakers?: { id: number; start: number; end: number }[];
  speakerCount?: number | null;
  lines?: Line[];
  voices?: Record<number, Voice>;
  notice?: string;
  genderEngine?: string | null;
  climax?: {
    enabled?: boolean;
    threshold?: number;
  };
  qcSummary?: { checked: number; recovered: number; flagged: number };
  progress?: {
    completed: number;
    total: number;
    percent: number;
    stage: string;
  };
};
export type Review = {
  state: "new" | "preparing" | "review" | "queued" | "running" | "ready" | "failed";
  version: number;
  draft: Draft;
  message?: string;
};

export type CueFilterId =
  | "all"
  | "review"
  | "qc"
  | "climax"
  | "male"
  | "female"
  | "unknown";

export const CUE_PAGE_SIZE = 30;
export const UNKNOWN_WARNING = "Cần nghe lại để chọn giọng đọc";
export const UNCLEAR_SPEAKER_WARNING = "Chưa xác định rõ người nói";

export function describeQcReason(reason: QcReason | null | undefined, qc: LineQc) {
  switch (reason) {
    case "empty":
      return "không có âm thanh";
    case "internal_silence":
      return qc.maxInternalSilenceMs
        ? `khoảng lặng dài giữa câu (${(qc.maxInternalSilenceMs / 1000).toFixed(1)}s)`
        : "khoảng lặng dài giữa câu";
    case "shrill":
      return "giọng bị chói";
    case "pitch_mismatch":
      return typeof qc.medianF0Hz === "number"
        ? `cao độ không khớp giọng đã chọn (${Math.round(qc.medianF0Hz)} Hz)`
        : "cao độ không khớp giọng đã chọn";
    case "voice_drift":
      return typeof qc.speakerSimilarity === "number"
        ? `giọng lệch so với giọng mẫu (độ giống ${Math.round(qc.speakerSimilarity * 100)}%)`
        : "giọng lệch so với giọng mẫu";
    default:
      return "chất lượng âm thanh chưa đạt";
  }
}

export function describeLineQc(qc: LineQc | undefined) {
  if (!qc || qc.status === "ok") return null;
  if (qc.status === "recovered") {
    if (qc.climaxRelaxed) {
      return {
        tone: "recovered" as const,
        text: "Đã chấp nhận độ chói hoặc cao độ cao do câu ở chế độ cao trào.",
      };
    }
    return {
      tone: "recovered" as const,
      text: `Đã tự tạo lại do ${describeQcReason(qc.reason, qc)}, bản mới đạt yêu cầu.`,
    };
  }
  const reasonText = describeQcReason(qc.finalReason ?? qc.reason, qc);
  return {
    tone: "flagged" as const,
    text: qc.retried
      ? `Đã thử tạo lại nhưng vẫn ${reasonText}. Hãy nghe lại câu này.`
      : `Cảnh báo chất lượng: ${reasonText}. Hãy nghe lại câu này.`,
  };
}

export const time = (ms: number) => new Date(ms).toISOString().slice(11, 23);
export const pending = (r: Review) =>
  r.state === "preparing" || r.state === "queued" || r.state === "running";
export const cleanLineWarnings = (speaker: number, warnings: string[]) =>
  speaker === 1 || speaker === 2
    ? warnings.filter(
        (w) => w !== UNKNOWN_WARNING && w !== UNCLEAR_SPEAKER_WARNING
      )
    : warnings;
export const needsReview = (line: Line) => {
  const effectiveWarnings = cleanLineWarnings(line.speaker, line.warnings);
  return (effectiveWarnings.length > 0 && !line.confirmed) || line.speaker === 0;
};

export function getReviewStateBadge(state: Review["state"]) {
  if (state === "ready") {
    return {
      label: "Đã có bản đọc",
      cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    };
  }
  if (state === "review") {
    return {
      label: "Cần duyệt giọng",
      cls: "bg-amber-50 text-amber-800 border-amber-200",
    };
  }
  if (state === "preparing") {
    return {
      label: "Đang chuẩn bị",
      cls: "bg-indigo-50 text-indigo-700 border-indigo-200",
    };
  }
  if (state === "queued" || state === "running") {
    return {
      label: state === "running" ? "Đang tổng hợp giọng đọc" : "Đang tạo bản đọc",
      cls: "bg-blue-50 text-blue-700 border-blue-200",
    };
  }
  if (state === "failed") {
    return {
      label: "Lỗi bản đọc",
      cls: "bg-rose-50 text-rose-700 border-rose-200",
    };
  }
  return {
    label: "Chưa tạo bản đọc",
    cls: "bg-slate-100 text-slate-600 border-slate-200",
  };
}
