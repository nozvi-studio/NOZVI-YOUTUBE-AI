import { useCallback, useRef } from "react";

export function useTransVoiceEventListeners() {
  const narrationListenersRef = useRef<
    Set<(event: import("../../types/transvoice.ts").NarrationUpdateEvent) => void>
  >(new Set());
  const renderListenersRef = useRef<
    Set<(event: import("../../types/transvoice.ts").RenderUpdateEvent) => void>
  >(new Set());
  const logListenersRef = useRef<Set<() => void>>(new Set());
  const monitoringListenersRef = useRef<Set<() => void>>(new Set());

  const subscribeNarrationUpdates = useCallback(
    (
      listener: (
        event: import("../../types/transvoice.ts").NarrationUpdateEvent
      ) => void
    ) => {
      narrationListenersRef.current.add(listener);
      return () => {
        narrationListenersRef.current.delete(listener);
      };
    },
    []
  );

  const subscribeRenderUpdates = useCallback(
    (
      listener: (
        event: import("../../types/transvoice.ts").RenderUpdateEvent
      ) => void
    ) => {
      renderListenersRef.current.add(listener);
      return () => {
        renderListenersRef.current.delete(listener);
      };
    },
    []
  );

  const subscribeLogUpdates = useCallback((listener: () => void) => {
    logListenersRef.current.add(listener);
    return () => {
      logListenersRef.current.delete(listener);
    };
  }, []);

  const subscribeMonitoringSignals = useCallback((listener: () => void) => {
    monitoringListenersRef.current.add(listener);
    return () => {
      monitoringListenersRef.current.delete(listener);
    };
  }, []);

  return {
    narrationListenersRef,
    renderListenersRef,
    logListenersRef,
    monitoringListenersRef,
    subscribeNarrationUpdates,
    subscribeRenderUpdates,
    subscribeLogUpdates,
    subscribeMonitoringSignals,
  };
}
