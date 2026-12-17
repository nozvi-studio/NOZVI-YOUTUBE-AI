import React, { useState } from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  useTransVoiceActions,
  useTransVoiceState,
} from "../../../contexts/TransVoiceUploadContext.tsx";
import {
  ApiHttpError,
  requestAuthorizedJson,
} from "../../../services/httpClient.ts";
import type {
  DubTask,
  TaskSpeakersResponse,
} from "../../../types/transvoice.ts";
import {
  fetchTaskSpeakers,
  reanalyzeTaskSpeakers,
} from "../../../services/transVoiceApi.ts";
import {
  pending,
  time,
  type CueFilterId,
  type Line,
  type Review,
} from "../components/narration/narrationModel.ts";

export function useNarrationReview(
  task: DubTask,
  marketId: string,
  onClose: () => void,
  onStateChange?: () => void
) {
  const path = marketId ? `/api/v1/tts/${task.id}/${marketId}` : "";
  const { getAccessToken } = useAuth();
  const { isSseConnected } = useTransVoiceState();
  const { subscribeNarrationUpdates } = useTransVoiceActions();
  const isSseConnectedRef = React.useRef(isSseConnected);
  isSseConnectedRef.current = isSseConnected;
  const [review, setReview] = useState<Review>();
  const [loadingReview, setLoadingReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loadingAudioKey, setLoadingAudioKey] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [cueFilter, setCueFilter] = useState<CueFilterId>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [dirty, setDirty] = useState(false);
  const [reload, setReload] = useState(0);
  const [speakersInfo, setSpeakersInfo] = useState<TaskSpeakersResponse | null>(
    null
  );
  const [showSpeakersTable, setShowSpeakersTable] = useState(false);
  const [confirmReanalyzeSpeakers, setConfirmReanalyzeSpeakers] =
    useState(false);
  const [isReanalyzingSpeakers, setIsReanalyzingSpeakers] = useState(false);
  const [splitAt, setSplitAt] = useState<{
    index: number;
    ms: number;
    second: string;
  }>();
  const [sound, setSound] = useState<{
    url: string;
    final: boolean;
    label: string;
  }>();
  const playback = React.useRef<AbortController | null>(null);

  React.useEffect(() => () => playback.current?.abort(), []);
  React.useEffect(
    () => () => {
      if (sound) URL.revokeObjectURL(sound.url);
    },
    [sound]
  );

  const handleCloseClick = React.useCallback(() => {
    if (
      dirty &&
      !window.confirm("Bạn có thay đổi chưa lưu. Đóng cửa sổ này?")
    ) {
      return;
    }
    onClose();
  }, [dirty, onClose]);

  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        handleCloseClick();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleCloseClick]);

  const token = React.useCallback(async () => {
    const access = await getAccessToken();
    if (!access) throw new Error("Hãy đăng nhập lại.");
    return access;
  }, [getAccessToken]);

  React.useEffect(() => {
    if (!marketId) return;
    return subscribeNarrationUpdates((ev) => {
      if (ev.taskId !== task.id || ev.marketId !== marketId) return;
      const isPendingNext =
        ev.state === "preparing" ||
        ev.state === "queued" ||
        ev.state === "running";
      if (isPendingNext) {
        setReview((prev) =>
          prev
            ? {
                ...prev,
                state: ev.state,
                version: ev.version,
                message: ev.message ?? undefined,
                draft: {
                  ...prev.draft,
                  progress: ev.progress ?? prev.draft.progress,
                },
              }
            : prev
        );
      } else {
        // Settled to review / ready / failed: fetch full draft.lines once
        setReload((n) => n + 1);
      }
    });
  }, [marketId, subscribeNarrationUpdates, task.id]);

  React.useEffect(() => {
    if (!path) {
      setReview(undefined);
      return;
    }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    setLoadingReview(true);
    async function load() {
      try {
        const next = await requestAuthorizedJson<Review>(path, await token(), {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setReview(next);
        setError("");
        setLoadingReview(false);
        if (pending(next)) {
          // Only fall back to slow 15s polling when SSE is disconnected
          if (!isSseConnectedRef.current) {
            timer = setTimeout(load, 15000);
          }
        } else {
          onStateChange?.();
        }
      } catch {
        if (!controller.signal.aborted) {
          setError("Không thể tải bản đọc. Vui lòng tải lại.");
          setLoadingReview(false);
        }
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, token, reload, onStateChange, isSseConnected]);

  React.useEffect(() => {
    let cancelled = false;
    async function loadSpeakers() {
      try {
        const access = await token();
        const data = await fetchTaskSpeakers(access, task.id);
        if (!cancelled) setSpeakersInfo(data);
      } catch {
        // Non-blocking: speaker metadata may not exist before first prepare
      }
    }
    void loadSpeakers();
    return () => {
      cancelled = true;
    };
  }, [task.id, token, reload]);

  async function handleReanalyzeSpeakers() {
    setIsReanalyzingSpeakers(true);
    setError("");
    try {
      const access = await token();
      await reanalyzeTaskSpeakers(access, task.id);
      setConfirmReanalyzeSpeakers(false);
      setDirty(false);
      setReload((n) => n + 1);
      onStateChange?.();
    } catch (e) {
      setError(
        e instanceof ApiHttpError
          ? e.detail
          : "Không thể chạy lại phân tích người nói. Vui lòng thử lại."
      );
    } finally {
      setIsReanalyzingSpeakers(false);
    }
  }

  async function write(action: "prepare" | "save" | "generate") {
    if (!review || !path) return;
    if (
      action === "prepare" &&
      review.draft.lines?.length &&
      !window.confirm(
        "Phân tích lại sẽ thay thế phần rà soát của thị trường này. Tiếp tục?"
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      const preparing = action === "prepare";
      const next = await requestAuthorizedJson<Review>(
        preparing ? `${path}/prepare?version=${review.version}` : path,
        await token(),
        preparing
          ? { method: "POST" }
          : {
              method: "PUT",
              body: JSON.stringify({
                version: review.version,
                generate: action === "generate",
                voices: review.draft.voices,
                lines: (review.draft.lines ?? []).map((l) => ({
                  ...l,
                  climax: l.climaxManual ? Boolean(l.climax) : null,
                })),
              }),
            }
      );
      setSound(undefined);
      setReview(next);
      setDirty(false);
      setSplitAt(undefined);
      onStateChange?.();
      if (pending(next)) setReload((n) => n + 1);
    } catch (e) {
      setError(
        e instanceof ApiHttpError
          ? e.detail
          : "Không thể lưu bản đọc. Vui lòng thử lại."
      );
    } finally {
      setBusy(false);
    }
  }

  async function listen(line?: Pick<Line, "start" | "end">, audioKey = "final") {
    if (!path) return;
    setLoadingAudioKey(audioKey);
    playback.current?.abort();
    const controller = new AbortController();
    playback.current = controller;
    try {
      const suffix = line
        ? `/sample?start=${line.start}&end=${line.end}`
        : "/audio";
      const response = await fetch(path + suffix, {
        headers: { Authorization: `Bearer ${await token()}` },
        signal: controller.signal,
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new ApiHttpError(
          response.status,
          typeof body.detail === "string"
            ? body.detail
            : "Chưa thể mở âm thanh."
        );
      }
      const blob = await response.blob();
      if (controller.signal.aborted) return;
      setSound({
        url: URL.createObjectURL(blob),
        final: !line,
        label: line
          ? `Đoạn gốc ${time(line.start)} – ${time(line.end)}`
          : "Bản đọc hoàn chỉnh",
      });
      setError("");
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(
          e instanceof ApiHttpError ? e.detail : "Không thể phát âm thanh."
        );
      }
    } finally {
      setLoadingAudioKey(null);
    }
  }

  return {
    path,
    review,
    setReview,
    loadingReview,
    busy,
    setBusy,
    loadingAudioKey,
    error,
    setError,
    cueFilter,
    setCueFilter,
    searchQuery,
    setSearchQuery,
    page,
    setPage,
    dirty,
    setDirty,
    setReload,
    speakersInfo,
    showSpeakersTable,
    setShowSpeakersTable,
    confirmReanalyzeSpeakers,
    setConfirmReanalyzeSpeakers,
    isReanalyzingSpeakers,
    splitAt,
    setSplitAt,
    sound,
    setSound,
    handleCloseClick,
    token,
    handleReanalyzeSpeakers,
    write,
    listen,
  };
}
