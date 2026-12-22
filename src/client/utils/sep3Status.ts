import type { RenderCapabilitiesResponse } from "../types/render.ts";

export type Sep3State =
  | "not_installed"
  | "not_running"
  | "no_ai"
  | "ready_gpu"
  | "ready_cpu";

export interface Sep3StatusDescription {
  state: Sep3State;
  selectable: boolean;
  badgeLabel: string;
  warning: string;
}

type Sep3Caps = Pick<
  RenderCapabilitiesResponse,
  "sep3Configured" | "sep3Available" | "sep3Cuda" | "sep3AiReady"
>;

export function describeSep3Status(caps: Sep3Caps): Sep3StatusDescription {
  if (!caps.sep3Configured) {
    return {
      state: "not_installed",
      selectable: false,
      badgeLabel: "Chưa cài đặt",
      warning:
        "Máy chưa cài bộ tách 3 lớp. Video sẽ được xử lý bằng chế độ nhanh 2 lớp.",
    };
  }
  if (!caps.sep3Available) {
    return {
      state: "not_running",
      selectable: true,
      badgeLabel: "Chưa chạy",
      warning:
        "Bộ tách 3 lớp hiện chưa phản hồi. Nếu vẫn chưa chạy khi render, hệ thống tự chuyển sang chế độ nhanh 2 lớp.",
    };
  }
  if (!caps.sep3AiReady) {
    return {
      state: "no_ai",
      selectable: true,
      badgeLabel: "Thiếu AI",
      warning:
        "Bộ tách 3 lớp chưa có AI gỡ lời thoại. Video sẽ được xử lý bằng chế độ 2 lớp.",
    };
  }
  if (caps.sep3Cuda) {
    return {
      state: "ready_gpu",
      selectable: true,
      badgeLabel: "Sẵn sàng (GPU)",
      warning: "",
    };
  }
  return {
    state: "ready_cpu",
    selectable: true,
    badgeLabel: "Sẵn sàng (CPU)",
    warning: "Bộ tách 3 lớp đang chạy bằng CPU nên sẽ chậm hơn đáng kể.",
  };
}
