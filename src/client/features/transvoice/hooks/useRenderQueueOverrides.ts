import { useCallback, useEffect, useMemo } from "react";
import type { Dispatch, SetStateAction } from "react";
import {
  deleteTaskRenderOverrides,
  fetchRenderCapabilities,
  updateTaskRenderOverrides,
} from "../../../services/renderApi.ts";
import type {
  RenderCapabilitiesResponse,
  TaskRenderOverrides,
} from "../../../types/render.ts";
import type { DubTask } from "../../../types/transvoice.ts";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BADGE_ROSE,
} from "../../../components/ui/uiTokens.ts";

interface UseRenderQueueOverridesArgs {
  getAccessToken?: () => Promise<string | null>;
  capabilities: RenderCapabilitiesResponse | null;
  setCapabilities: Dispatch<SetStateAction<RenderCapabilitiesResponse | null>>;
  localOverridesByTask: Record<string, TaskRenderOverrides | null>;
  setLocalOverridesByTask: Dispatch<
    SetStateAction<Record<string, TaskRenderOverrides | null>>
  >;
  setSavingOverrideTaskIds: Dispatch<SetStateAction<Record<string, boolean>>>;
  setOverrideError: Dispatch<SetStateAction<string>>;
}

export function useRenderQueueOverrides({
  getAccessToken,
  capabilities,
  setCapabilities,
  localOverridesByTask,
  setLocalOverridesByTask,
  setSavingOverrideTaskIds,
  setOverrideError,
}: UseRenderQueueOverridesArgs) {
  useEffect(() => {
    if (!getAccessToken) return;
    let active = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const caps = await fetchRenderCapabilities(token);
        if (active) setCapabilities(caps);
      } catch {
        // Capability probe is advisory: keep controls usable when it fails.
      }
    })();
    return () => {
      active = false;
    };
  }, [getAccessToken]);

  const inpaintStatus = useMemo(() => {
    if (!capabilities) return null;
    if (!capabilities.inpaintConfigured) {
      return {
        selectable: false,
        badgeLabel: "Chưa cấu hình",
        badgeClass: BADGE_NEUTRAL,
        warning:
          "Chưa cấu hình dịch vụ xóa phụ đề AI. Hệ thống sẽ dùng kiểu che dự phòng.",
      };
    }
    if (!capabilities.inpaintAvailable) {
      return {
        selectable: false,
        badgeLabel: "Chưa chạy",
        badgeClass: BADGE_ROSE,
        warning:
          "Dịch vụ xóa phụ đề AI hiện chưa phản hồi. Khi render sẽ tự chuyển sang kiểu che dự phòng.",
      };
    }
    if (!capabilities.inpaintGpuReady) {
      return {
        selectable: true,
        badgeLabel: "Thiếu VRAM",
        badgeClass: BADGE_AMBER,
        warning: `VRAM trống (${capabilities.inpaintFreeVramGb ?? 0} GB) thấp hơn mức tối thiểu (${capabilities.inpaintMinVramGb ?? 7.5} GB). Khi render có thể chuyển sang kiểu che dự phòng.`,
      };
    }
    return {
      selectable: true,
      badgeLabel: "Sẵn sàng (GPU)",
      badgeClass: BADGE_EMERALD,
      warning: "",
    };
  }, [capabilities]);

  const getTaskEffectiveOverrides = useCallback(
    (task: DubTask): TaskRenderOverrides | null => {
      if (Object.prototype.hasOwnProperty.call(localOverridesByTask, task.id)) {
        return localOverridesByTask[task.id];
      }
      return task.renderOverrides ?? null;
    },
    [localOverridesByTask]
  );

  const saveTaskOverrides = useCallback(
    async (task: DubTask, next: TaskRenderOverrides) => {
      if (!getAccessToken) return;
      const cleaned: TaskRenderOverrides = {
        aspectPreset: next.aspectPreset ?? null,
        aspectFit: next.aspectFit ?? null,
        maskMode: next.maskMode ?? null,
      };
      const isEmpty =
        !cleaned.aspectPreset && !cleaned.aspectFit && !cleaned.maskMode;
      const previous = getTaskEffectiveOverrides(task);
      setOverrideError("");
      setLocalOverridesByTask((prev) => ({
        ...prev,
        [task.id]: isEmpty ? null : cleaned,
      }));
      setSavingOverrideTaskIds((prev) => ({ ...prev, [task.id]: true }));
      try {
        const token = await getAccessToken();
        if (!token) throw new Error("Phiên đăng nhập đã hết hạn.");
        const res = isEmpty
          ? await deleteTaskRenderOverrides(token, task.id)
          : await updateTaskRenderOverrides(token, task.id, cleaned);
        setLocalOverridesByTask((prev) => ({
          ...prev,
          [task.id]: res.hasOverrides ? res.overrides : null,
        }));
      } catch (err) {
        setLocalOverridesByTask((prev) => ({
          ...prev,
          [task.id]: previous,
        }));
        setOverrideError(
          err instanceof Error
            ? err.message
            : "Không thể lưu cấu hình riêng cho video."
        );
      } finally {
        setSavingOverrideTaskIds((prev) => ({ ...prev, [task.id]: false }));
      }
    },
    [getAccessToken, getTaskEffectiveOverrides]
  );

  const sep3Status = useMemo(() => {
    if (!capabilities) return null;
    if (!capabilities.sep3Configured) {
      return {
        selectable: false,
        badgeLabel: "Chưa cài đặt",
        badgeClass: BADGE_NEUTRAL,
        warning:
          "Máy chưa cài bộ tách 3 lớp. Video sẽ được xử lý bằng chế độ nhanh 2 lớp.",
      };
    }
    if (!capabilities.sep3Available) {
      return {
        selectable: true,
        badgeLabel: "Chưa chạy",
        badgeClass: BADGE_ROSE,
        warning:
          "Bộ tách 3 lớp hiện chưa phản hồi. Nếu vẫn chưa chạy khi render, hệ thống tự chuyển sang chế độ nhanh 2 lớp.",
      };
    }
    return {
      selectable: true,
      badgeLabel: capabilities.sep3Cuda ? "Sẵn sàng (GPU)" : "Sẵn sàng (CPU)",
      badgeClass: capabilities.sep3Cuda ? BADGE_EMERALD : BADGE_AMBER,
      warning: capabilities.sep3Cuda
        ? ""
        : "Bộ tách 3 lớp đang chạy bằng CPU nên sẽ chậm hơn đáng kể.",
    };
  }, [capabilities]);

  return { inpaintStatus, getTaskEffectiveOverrides, saveTaskOverrides, sep3Status };
}
