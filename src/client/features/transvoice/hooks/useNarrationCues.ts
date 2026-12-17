import React, { useMemo } from "react";
import type { Market } from "../../../types/market.ts";
import {
  CUE_PAGE_SIZE,
  cleanLineWarnings,
  getReviewStateBadge,
  needsReview,
  type CueFilterId,
  type Draft,
  type Line,
  type Review,
} from "../components/narration/narrationModel.ts";
import type { NarrationSound } from "../components/narration/NarrationAlerts.tsx";

interface UseNarrationCuesArgs {
  marketId: string;
  activeMarkets: Market[];
  review: Review | undefined;
  setReview: React.Dispatch<React.SetStateAction<Review | undefined>>;
  setDirty: React.Dispatch<React.SetStateAction<boolean>>;
  sound: NarrationSound | undefined;
  setSound: React.Dispatch<React.SetStateAction<NarrationSound | undefined>>;
  cueFilter: CueFilterId;
  setCueFilter: React.Dispatch<React.SetStateAction<CueFilterId>>;
  searchQuery: string;
  page: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
}

export function useNarrationCues({
  marketId,
  activeMarkets,
  review,
  setReview,
  setDirty,
  sound,
  setSound,
  cueFilter,
  setCueFilter,
  searchQuery,
  page,
  setPage,
}: UseNarrationCuesArgs) {
  const lines = review?.draft.lines ?? [];
  const voices = review?.draft.voices ?? {};

  function update(changes: Partial<Draft>) {
    setReview((r) => r && { ...r, draft: { ...r.draft, ...changes } });
    setDirty(true);
    if (sound?.final) setSound(undefined);
  }

  function updateLine(i: number, changes: Partial<Line>) {
    update({
      lines: lines.map((l, idx) => {
        if (idx !== i) return l;
        const nextSpeaker = changes.speaker ?? l.speaker;
        return {
          ...l,
          ...changes,
          warnings: cleanLineWarnings(nextSpeaker, changes.warnings ?? l.warnings),
        };
      }),
    });
  }

  const selectedMarket = activeMarkets.find((m) => m.id === marketId) ?? null;
  const climaxEnabled = Boolean(
    selectedMarket?.ttsClimaxConfig?.enabled ?? review?.draft?.climax?.enabled
  );
  const climaxThreshold =
    selectedMarket?.ttsClimaxConfig?.threshold ??
    review?.draft?.climax?.threshold ??
    0.58;

  const isEffectiveClimax = React.useCallback(
    (line: Line) =>
      line.climaxManual
        ? Boolean(line.climax)
        : Boolean(climaxEnabled && (line.climaxScore ?? 0) >= climaxThreshold),
    [climaxEnabled, climaxThreshold]
  );

  const counts = useMemo(() => {
    let reviewCount = 0;
    let maleCount = 0;
    let femaleCount = 0;
    let unknownCount = 0;
    let qcCount = 0;
    let climaxCount = 0;
    for (const line of lines) {
      if (needsReview(line)) reviewCount += 1;
      if (line.qc && line.qc.status !== "ok") qcCount += 1;
      if (isEffectiveClimax(line)) climaxCount += 1;
      if (line.speaker === 1) maleCount += 1;
      else if (line.speaker === 2) femaleCount += 1;
      else unknownCount += 1;
    }
    return {
      reviewCount,
      maleCount,
      femaleCount,
      unknownCount,
      qcCount,
      climaxCount,
    };
  }, [lines, isEffectiveClimax]);

  function handleAutoAssignUnknown() {
    if (!lines.length || counts.unknownCount === 0) return;
    const resolvedIndices: number[] = [];
    let maleTotal = 0;
    let femaleTotal = 0;
    lines.forEach((l, idx) => {
      if (l.speaker === 1) {
        resolvedIndices.push(idx);
        maleTotal += 1;
      } else if (l.speaker === 2) {
        resolvedIndices.push(idx);
        femaleTotal += 1;
      }
    });
    const fallbackSpeaker = femaleTotal > maleTotal ? 2 : 1;
    let cursor = 0;
    const nextLines = lines.map((line, idx) => {
      if (line.speaker === 1 || line.speaker === 2) return line;
      while (
        cursor + 1 < resolvedIndices.length &&
        resolvedIndices[cursor + 1] < idx
      ) {
        cursor += 1;
      }
      let assigned = fallbackSpeaker;
      if (resolvedIndices.length > 0) {
        const prevIdx =
          resolvedIndices[cursor] < idx ? resolvedIndices[cursor] : -1;
        const nextIdx =
          prevIdx === -1
            ? resolvedIndices[0]
            : cursor + 1 < resolvedIndices.length
              ? resolvedIndices[cursor + 1]
              : -1;
        if (prevIdx !== -1 && nextIdx !== -1) {
          const prevGap = Math.max(0, line.start - lines[prevIdx].end);
          const nextGap = Math.max(0, lines[nextIdx].start - line.end);
          assigned =
            prevGap <= nextGap
              ? lines[prevIdx].speaker
              : lines[nextIdx].speaker;
        } else if (prevIdx !== -1) {
          assigned = lines[prevIdx].speaker;
        } else if (nextIdx !== -1) {
          assigned = lines[nextIdx].speaker;
        }
      }
      return {
        ...line,
        speaker: assigned,
        warnings: cleanLineWarnings(assigned, line.warnings),
        confirmed: true,
      };
    });
    update({ lines: nextLines });
    if (cueFilter === "unknown") {
      setCueFilter("all");
      setPage(1);
    }
  }

  const filteredEntries = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return lines
      .map((line, index) => ({ line, index }))
      .filter(({ line }) => {
        if (cueFilter === "review" && !needsReview(line)) return false;
        if (cueFilter === "qc" && (!line.qc || line.qc.status === "ok")) {
          return false;
        }
        if (cueFilter === "climax" && !isEffectiveClimax(line)) {
          return false;
        }
        if (cueFilter === "male" && line.speaker !== 1) return false;
        if (cueFilter === "female" && line.speaker !== 2) return false;
        if (cueFilter === "unknown" && line.speaker !== 0) return false;
        if (
          q &&
          !line.original.toLowerCase().includes(q) &&
          !line.text.toLowerCase().includes(q)
        ) {
          return false;
        }
        return true;
      });
  }, [lines, cueFilter, searchQuery, isEffectiveClimax]);

  const totalPages = Math.max(
    1,
    Math.ceil(filteredEntries.length / CUE_PAGE_SIZE)
  );
  const safePage = Math.min(page, totalPages);
  const paginatedEntries = useMemo(() => {
    const start = (safePage - 1) * CUE_PAGE_SIZE;
    return filteredEntries.slice(start, start + CUE_PAGE_SIZE);
  }, [filteredEntries, safePage]);

  const blocked = lines.some(
    (l) =>
      needsReview(l) ||
      (!l.text.trim() && !l.confirmed) ||
      !voices[l.speaker]
  );

  const stateBadge = review ? getReviewStateBadge(review.state) : null;

  const filterTabs: Array<{ id: CueFilterId; label: string }> = [
    { id: "all", label: `Tất cả (${lines.length})` },
    { id: "review", label: `Cần nghe lại (${counts.reviewCount})` },
    ...(counts.qcCount > 0
      ? [
          {
            id: "qc" as const,
            label: `Kiểm tra chất lượng (${counts.qcCount})`,
          },
        ]
      : []),
    ...(counts.climaxCount > 0 || climaxEnabled
      ? [
          {
            id: "climax" as const,
            label: `Cao trào (${counts.climaxCount})`,
          },
        ]
      : []),
    { id: "male", label: `Giọng nam (${counts.maleCount})` },
    { id: "female", label: `Giọng nữ (${counts.femaleCount})` },
    { id: "unknown", label: `Chưa xác định (${counts.unknownCount})` },
  ];

  return {
    lines,
    update,
    updateLine,
    selectedMarket,
    isEffectiveClimax,
    counts,
    handleAutoAssignUnknown,
    filteredEntries,
    safePage,
    paginatedEntries,
    blocked,
    stateBadge,
    filterTabs,
  };
}
