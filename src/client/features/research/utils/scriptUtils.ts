import type {
  VideoItem,
  VideoSortMode,
  TranscriptResponse,
  ScriptDisplayMode,
  ScriptSearchMode,
} from "../../../types/api.ts";

export function parseChannelsInput(raw: string): string[] {
  return String(raw || "")
    .split(/[\r\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function appendChannelPreset(currentRaw: string, preset: string): string {
  const cleanPreset = preset.trim();
  if (!cleanPreset) return currentRaw;
  const existing = parseChannelsInput(currentRaw);
  const normalizedTarget = cleanPreset.toLowerCase();
  const alreadyExists = existing.some((item) => {
    const lower = item.toLowerCase();
    return lower === normalizedTarget || lower.endsWith(`/${normalizedTarget}`);
  });
  if (alreadyExists) {
    return currentRaw.trim();
  }
  if (!currentRaw.trim()) {
    return cleanPreset;
  }
  return `${currentRaw.trim()}, ${cleanPreset}`;
}

export function sortVideos(
  videos: readonly VideoItem[],
  mode: VideoSortMode
): VideoItem[] {
  const copy = [...(videos || [])];
  if (mode === "views") {
    return copy.sort((a, b) => (b.viewCount || 0) - (a.viewCount || 0));
  }
  if (mode === "engagement") {
    return copy.sort((a, b) => {
      const aEng =
        a.engagementCount !== undefined
          ? a.engagementCount
          : (a.likeCount || 0) + (a.commentCount || 0);
      const bEng =
        b.engagementCount !== undefined
          ? b.engagementCount
          : (b.likeCount || 0) + (b.commentCount || 0);
      if (bEng !== aEng) return bEng - aEng;
      const rateDiff = (b.engagementRate || 0) - (a.engagementRate || 0);
      if (rateDiff !== 0) return rateDiff;
      return (b.viewCount || 0) - (a.viewCount || 0);
    });
  }
  if (mode === "newest") {
    return copy.sort(
      (a, b) =>
        new Date(b.publishedAt || 0).getTime() -
        new Date(a.publishedAt || 0).getTime()
    );
  }
  return copy.sort((a, b) => (b.viewVelocity || 0) - (a.viewVelocity || 0));
}

export function selectTopVideos(
  videos: readonly VideoItem[],
  options: {
    sortMode: VideoSortMode;
    topLimit: number;
    excludedVideoIds?: readonly string[];
  }
): VideoItem[] {
  const excludedSet = new Set(options.excludedVideoIds || []);
  const remaining = (videos || []).filter((v) => !excludedSet.has(v.videoId));
  const sorted = sortVideos(remaining, options.sortMode);
  const safeLimit = Math.min(
    200,
    Math.max(1, Math.floor(Number(options.topLimit) || 10))
  );
  return sorted.slice(0, safeLimit);
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function splitTextByHighlight(
  text: string,
  query: string
): Array<{ text: string; match: boolean }> {
  const source = String(text || "");
  const cleanQuery = String(query || "").trim();
  if (!cleanQuery || !source) {
    return [{ text: source, match: false }];
  }

  const escaped = escapeRegExp(cleanQuery);
  const regex = new RegExp(`(${escaped})`, "gi");
  const rawParts = source.split(regex);
  const result: Array<{ text: string; match: boolean }> = [];

  for (const part of rawParts) {
    if (!part) continue;
    const isMatch = part.toLowerCase() === cleanQuery.toLowerCase();
    result.push({ text: part, match: isMatch });
  }

  return result.length > 0 ? result : [{ text: source, match: false }];
}

export function computeScriptStats(transcript: TranscriptResponse | null): {
  wordCount: number;
  segmentCount: number;
  readingMinutes: number;
} {
  if (!transcript) {
    return { wordCount: 0, segmentCount: 0, readingMinutes: 0 };
  }
  const fullText =
    transcript.plainText ||
    (transcript.segments || []).map((s) => s.text).join(" ");
  const words = fullText
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const wordCount = words.length;
  const segmentCount = Array.isArray(transcript.segments)
    ? transcript.segments.length
    : 0;
  const readingMinutes = wordCount > 0 ? Math.max(1, Math.ceil(wordCount / 200)) : 0;

  return { wordCount, segmentCount, readingMinutes };
}

export function buildFormattedScriptText(
  transcript: TranscriptResponse | null,
  displayMode: ScriptDisplayMode,
  searchQuery: string,
  searchMode: ScriptSearchMode
): string {
  if (!transcript) return "";
  const query = String(searchQuery || "").trim().toLowerCase();
  const segments = Array.isArray(transcript.segments) ? transcript.segments : [];
  const shouldFilter = Boolean(query && searchMode === "filter");

  if (displayMode === "plain") {
    if (!shouldFilter) {
      return (
        transcript.plainText ||
        segments.map((s) => s.text).join(" ")
      );
    }
    const matching = segments.filter((s) =>
      s.text.toLowerCase().includes(query)
    );
    return matching.map((s) => s.text).join(" ");
  }

  const visibleSegments = shouldFilter
    ? segments.filter((s) => s.text.toLowerCase().includes(query))
    : segments;

  if (visibleSegments.length === 0 && !shouldFilter && transcript.plainText) {
    return transcript.plainText;
  }

  return visibleSegments.map((s) => `[${s.timestamp}] ${s.text}`).join("\n");
}

export function buildYouTubeTimestampUrl(
  videoId: string,
  startSeconds: number
): string {
  const safeSeconds = Math.max(0, Math.floor(Number(startSeconds) || 0));
  return `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}&t=${safeSeconds}s`;
}
