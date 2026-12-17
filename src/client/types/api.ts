export interface VideoItem {
  videoId: string;
  title: string;
  thumbnailUrl: string;
  publishedAt: string;
  durationSeconds: number;
  durationLabel: string;
  viewCount: number;
  likeCount?: number;
  commentCount?: number;
  engagementCount?: number;
  engagementRate?: number;
  elapsedHours: number;
  viewVelocity: number;
  defaultLanguage?: string;
  videoUrl: string;
}

export interface ChannelScanResult {
  inputUrl: string;
  channelId: string | null;
  channelTitle: string;
  scannedCount?: number;
  videos: VideoItem[];
  error: string | null;
}

export interface TranscriptSegment {
  start: number;
  timestamp: string;
  text: string;
}

export interface TranscriptResponse {
  videoId: string;
  language: string;
  languageCode: string;
  isGenerated: boolean;
  source?: "youtube-captions" | "groq-whisper";
  plainText: string;
  segments: TranscriptSegment[];
}

export interface ApiStatusResponse {
  hasEnvApiKey: boolean;
  hasGroqApiKey: boolean;
}

export type VideoSortMode = "velocity" | "views" | "engagement" | "newest";
export type ScriptDisplayMode = "plain" | "timestamp";
export type ScriptSearchMode = "highlight" | "filter";
export type ScriptFontSize = "sm" | "base" | "lg";

export type UserRole = "admin" | "member";

export interface UserProfile {
  id: string;
  email: string;
  fullName: string;
  role: UserRole;
  isActive: boolean;
  createdAt: string;
}

export interface ProfileApiError extends Error {
  status: number;
  detail: string;
}
