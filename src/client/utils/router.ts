export type WorkspaceView =
  | "research"
  | "transvoice"
  | "srt-translate"
  | "markets"
  | "logs"
  | "settings";

export type PipelineStepId = 1 | 2 | 3 | 4;

export interface ParsedAppRoute {
  workspace: WorkspaceView;
  pipelineStep: PipelineStepId;
}

const STEP_TO_PATH: Record<PipelineStepId, string> = {
  1: "/srt",
  2: "/translate",
  3: "/tts",
  4: "/render",
};

const PATH_TO_ROUTE: Record<string, ParsedAppRoute> = {
  "/": { workspace: "transvoice", pipelineStep: 1 },
  "/research": { workspace: "research", pipelineStep: 1 },
  "/srt": { workspace: "transvoice", pipelineStep: 1 },
  "/translate": { workspace: "transvoice", pipelineStep: 2 },
  "/translate-srt": { workspace: "srt-translate", pipelineStep: 1 },
  "/tts": { workspace: "transvoice", pipelineStep: 3 },
  "/render": { workspace: "transvoice", pipelineStep: 4 },
  "/transvoice": { workspace: "transvoice", pipelineStep: 1 },
  "/markets": { workspace: "markets", pipelineStep: 1 },
  "/logs": { workspace: "logs", pipelineStep: 1 },
  "/settings": { workspace: "settings", pipelineStep: 1 },
};

export function buildRoutePath(
  workspace: WorkspaceView,
  pipelineStep: PipelineStepId = 1
): string {
  if (workspace === "transvoice") {
    return STEP_TO_PATH[pipelineStep] || "/srt";
  }
  if (workspace === "srt-translate") return "/translate-srt";
  if (workspace === "markets") return "/markets";
  if (workspace === "logs") return "/logs";
  if (workspace === "settings") return "/settings";
  return "/research";
}

export function parseAppRoute(
  pathname: string,
  search = ""
): ParsedAppRoute {
  const cleanPath =
    (pathname || "/").replace(/\/+$/, "").toLowerCase() || "/";

  const params = new URLSearchParams(search || "");
  const queryWorkspace = params.get("workspace");
  if (
    params.has("drive_connected") ||
    params.has("drive_error") ||
    queryWorkspace === "transvoice"
  ) {
    return { workspace: "transvoice", pipelineStep: 1 };
  }
  if (
    queryWorkspace === "research" ||
    queryWorkspace === "srt-translate" ||
    queryWorkspace === "markets" ||
    queryWorkspace === "logs" ||
    queryWorkspace === "settings"
  ) {
    return { workspace: queryWorkspace, pipelineStep: 1 };
  }

  return PATH_TO_ROUTE[cleanPath] || { workspace: "research", pipelineStep: 1 };
}
