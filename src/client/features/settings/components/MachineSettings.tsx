import React from "react";
import { isMachineBusy, watchMachineStatus } from "../services/machineStatusPolling.ts";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { ApiHttpError, requestAuthorizedJson } from "../../../services/httpClient.ts";

const labels = {
  idle: "Sẵn sàng",
  queued: "Đang chờ máy rảnh",
  running: "Đang đo",
  cancelling: "Đang hủy",
  cancelled: "Đã hủy",
  completed: "Đã đo xong",
  failed: "Đo chưa hoàn tất",
};

const statusBadgeStyles: Record<keyof typeof labels, string> = {
  idle: "bg-elevated text-secondary border-subtle",
  queued: "bg-amber-50 text-amber-800 border-amber-200",
  running: "bg-selected text-accent border-indigo-200",
  cancelling: "bg-amber-50 text-amber-800 border-amber-200",
  cancelled: "bg-elevated text-secondary border-subtle",
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  failed: "bg-rose-50 text-rose-700 border-rose-200",
};

type Level = { count: number; seconds: number; speed: number; ramPercent: number };
type RenderEncoderBenchmark = {
  encoder: string;
  label: string;
  available: boolean;
  seconds?: number;
  speed?: number;
  ramPercent?: number;
  selected?: boolean;
  error?: string;
};
type RecommendedRender = {
  encoder: string;
  label: string;
  speed: number;
  concurrency: number;
};
type Test = {
  levels: Level[];
  testing?: number;
  probingEncoder?: string;
  error?: string;
  highest?: number;
  atLeast?: boolean;
  recommended?: number;
};
type Result = {
  cpu?: string;
  cores?: number;
  ramGiB?: number;
  model?: string;
  device?: string;
  precision?: string;
  ffmpeg?: string;
  ffprobe?: string;
  ffmpegSource?: "project" | "env" | "path";
  render?: string;
  renderEncoders?: RenderEncoderBenchmark[];
  recommendedRender?: RecommendedRender | null;
  error?: string;
  sampleSeconds?: number;
  tests?: { srt?: Test; render?: Test };
};
type Machine = {
  name: string | null;
  online: boolean;
  pairing: boolean;
  status: keyof typeof labels;
  renderEncoder?: string | null;
  result: Result | null;
};

function ramTextTone(ramPercent: number): string {
  if (ramPercent >= 90) return "text-rose-600 font-semibold";
  if (ramPercent >= 80) return "text-amber-700 font-semibold";
  return "text-secondary";
}

function AlertBox({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50/80 px-3.5 py-2.5 text-xs text-rose-700"
    >
      <svg
        className="w-4 h-4 shrink-0 mt-0.5 text-rose-600"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="9" />
        <line x1="12" y1="8" x2="12" y2="12" />
        <line x1="12" y1="16" x2="12.01" y2="16" />
      </svg>
      <span>{message}</span>
    </div>
  );
}

function TestResult({
  title,
  test,
  condition,
  measuring,
}: {
  title: string;
  test: Test;
  condition?: string;
  measuring: boolean;
}) {
  return (
    <div className="rounded-xl border border-subtle bg-canvas/60 p-4 flex flex-col gap-3">
      <div className="space-y-1.5">
        <h4 className="text-sm font-bold text-primary">{title}</h4>
        {condition && (
          <p className="font-mono text-[11px] text-secondary bg-surface border border-subtle/80 rounded-lg px-2.5 py-1.5 break-words">
            {condition}
          </p>
        )}
      </div>

      {measuring && test.probingEncoder && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-indigo-200 bg-selected px-3 py-2 text-xs font-medium text-accent"
        >
          <span className="w-2 h-2 rounded-full bg-accent animate-pulse shrink-0" />
          <span>Đang kiểm tra bộ mã hóa {test.probingEncoder}…</span>
        </div>
      )}

      {measuring && test.testing && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-indigo-200 bg-selected px-3 py-2 text-xs font-medium text-accent"
        >
          <span className="w-2 h-2 rounded-full bg-accent animate-pulse shrink-0" />
          <span>Đang thử {test.testing} video đồng thời…</span>
        </div>
      )}

      {test.highest !== undefined && (
        <div className="grid grid-cols-2 gap-2.5">
          <div className="rounded-lg border border-indigo-200/80 bg-selected/60 px-3 py-2.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-accent">
              Khuyên dùng
            </div>
            <div className="mt-1 flex items-baseline gap-1">
              <span className="font-mono tabular-nums text-base font-bold text-accent">
                {test.recommended ?? test.highest} video
              </span>
              <span className="text-[11px] text-secondary">đồng thời</span>
            </div>
          </div>

          <div className="rounded-lg border border-subtle bg-surface px-3 py-2.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-muted">
              Mức đã đo
            </div>
            <div className="mt-1 flex items-baseline gap-1">
              <span className="font-mono tabular-nums text-base font-bold text-primary">
                {test.atLeast ? `Ít nhất ${test.highest}` : test.highest} video
              </span>
            </div>
          </div>
        </div>
      )}

      {test.error && <AlertBox message={test.error} />}

      {test.levels.length > 0 && (
        <details className="group rounded-lg border border-subtle bg-surface overflow-hidden">
          <summary className="flex items-center justify-between gap-2 px-3 py-2 text-xs font-semibold text-primary cursor-pointer select-none hover:bg-canvas/80 transition-colors list-none [&::-webkit-details-marker]:hidden">
            <span className="inline-flex items-center gap-1.5">
              <svg
                className="w-3.5 h-3.5 text-muted transition-transform duration-150 group-open:rotate-90"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <polyline points="9 6 15 12 9 18" />
              </svg>
              Chi tiết từng mức
            </span>
            <span className="text-[11px] font-mono tabular-nums font-normal text-muted">
              {test.levels.length} mức
            </span>
          </summary>

          <div className="border-t border-subtle">
            <table className="w-full text-left border-collapse text-[11px] sm:text-xs">
              <thead>
                <tr className="bg-canvas/70 text-[10px] font-bold uppercase tracking-wider text-muted border-b border-subtle">
                  <th scope="col" className="py-2 pl-3 pr-2 whitespace-nowrap">
                    Mức tải
                  </th>
                  <th scope="col" className="py-2 px-2 text-right whitespace-nowrap">
                    Thời gian
                  </th>
                  <th scope="col" className="py-2 px-2 text-right whitespace-nowrap">
                    Tốc độ
                    <span className="block text-[9px] font-normal normal-case tracking-normal text-muted">
                      phút/phút
                    </span>
                  </th>
                  <th scope="col" className="py-2 pl-2 pr-3 text-right whitespace-nowrap">
                    RAM máy
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-subtle/70">
                {test.levels.map((level) => {
                  const isRecommended = test.recommended === level.count;
                  return (
                    <tr
                      key={level.count}
                      className={isRecommended ? "bg-selected/40" : "hover:bg-canvas/50"}
                    >
                      <td className="py-2 pl-3 pr-2 whitespace-nowrap align-middle">
                        <div className="font-mono tabular-nums font-semibold text-primary leading-tight">
                          {level.count} video
                        </div>
                        {isRecommended && (
                          <div className="mt-0.5 text-[10px] font-semibold text-accent leading-tight">
                            Khuyên dùng
                          </div>
                        )}
                      </td>
                      <td className="py-2 px-2 text-right whitespace-nowrap font-mono tabular-nums text-secondary">
                        {level.seconds} giây
                      </td>
                      <td className="py-2 px-2 text-right whitespace-nowrap font-mono tabular-nums text-primary font-medium">
                        {level.speed}
                      </td>
                      <td
                        className={`py-2 pl-2 pr-3 text-right whitespace-nowrap font-mono tabular-nums ${ramTextTone(level.ramPercent)}`}
                      >
                        {level.ramPercent}%
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}

export function MachineSettings() {
  const { getAccessToken } = useAuth();
  const [machine, setMachine] = React.useState<Machine | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [savingEncoder, setSavingEncoder] = React.useState<string | null>(null);
  const [error, setError] = React.useState("");
  const [loadError, setLoadError] = React.useState(false);
  const [refresh, setRefresh] = React.useState(0);

  React.useEffect(() => {
    return watchMachineStatus(async (signal) => {
      try {
        const token = await getAccessToken();
        if (!token) throw new Error();
        const next = await requestAuthorizedJson<Machine>("/api/v1/machine", token, {
          signal,
        });
        if (!signal.aborted) {
          setMachine(next);
          setLoadError(false);
        }
        return next.status;
      } catch {
        if (!signal.aborted) setLoadError(true);
      }
    });
  }, [getAccessToken, refresh]);

  async function action(name: "start" | "cancel") {
    setBusy(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      let status: Machine["status"];
      if (name === "start") {
        const { code } = await requestAuthorizedJson<{ code: string }>(
          "/api/v1/machine/pair",
          token,
          { method: "POST" },
          "Không thể gửi yêu cầu kiểm tra."
        );
        const response = await fetch("http://127.0.0.1:17843/benchmark", {
          method: "POST",
          credentials: "omit",
          redirect: "error",
          referrerPolicy: "no-referrer",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code }),
          signal: AbortSignal.timeout(15000),
        });
        const body = await response.json();
        if (!response.ok) {
          throw new ApiHttpError(
            response.status,
            typeof body.detail === "string" ? body.detail : "Không thể bắt đầu kiểm tra."
          );
        }
        status = body.status;
      } else {
        const response = await requestAuthorizedJson<{ status: Machine["status"] }>(
          "/api/v1/machine/cancel",
          token,
          { method: "POST" },
          "Không thể hủy kiểm tra."
        );
        status = response.status;
      }
      setMachine((current) => current && { ...current, status });
      setRefresh((value) => value + 1);
    } catch (err) {
      setError(
        err instanceof ApiHttpError
          ? err.detail
          : "Không thể kết nối. Hãy kiểm tra trình xử lý video trên máy và cho phép trình duyệt truy cập mạng cục bộ."
      );
    } finally {
      setBusy(false);
    }
  }

  async function applyRenderEncoder(encoder: string) {
    setSavingEncoder(encoder);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error();
      const updated = await requestAuthorizedJson<{ renderEncoder: string | null }>(
        "/api/v1/machine/render-config",
        token,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ encoder }),
        },
        "Không thể lưu bộ mã hóa xuất video."
      );
      setMachine((current) =>
        current ? { ...current, renderEncoder: updated.renderEncoder } : current
      );
    } catch (err) {
      setError(
        err instanceof ApiHttpError
          ? err.detail
          : "Không thể lưu bộ mã hóa xuất video cho máy này."
      );
    } finally {
      setSavingEncoder(null);
    }
  }

  const active = Boolean(machine && isMachineBusy(machine.status));
  const result = machine?.result;
  const measuring = Boolean(machine?.online && machine.status === "running");
  const hasHardwareMeta = Boolean(
    result && (result.cpu || result.ramGiB !== undefined || result.ffmpeg || result.sampleSeconds)
  );
  const hasTests = Boolean(result?.tests?.srt || result?.tests?.render);

  return (
    <section className="bg-surface border border-subtle rounded-2xl p-5 sm:p-6 shadow-card space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1.5 min-w-0">
          <h3 className="text-sm sm:text-base font-bold text-primary">Kiểm tra máy của tôi</h3>

          {machine ? (
            <div role="status" className="flex flex-wrap items-center gap-2 text-xs">
              {machine.name && (
                <span className="inline-flex items-center gap-1.5 font-medium text-primary">
                  <svg
                    className="w-3.5 h-3.5 text-muted shrink-0"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <rect x="3" y="4" width="18" height="12" rx="2" />
                    <line x1="8" y1="20" x2="16" y2="20" />
                    <line x1="12" y1="16" x2="12" y2="20" />
                  </svg>
                  <span>{machine.name}</span>
                </span>
              )}

              {machine.name && (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    machine.online
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-elevated text-secondary border-subtle"
                  }`}
                >
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      machine.online ? "bg-emerald-500" : "bg-muted"
                    }`}
                  />
                  {machine.online ? "Đang kết nối" : "Mất kết nối"}
                </span>
              )}

              {machine.name && (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusBadgeStyles[machine.status]}`}
                >
                  {machine.status === "running" && (
                    <span className="w-1.5 h-1.5 rounded-full bg-accent animate-pulse" />
                  )}
                  {labels[machine.status]}
                </span>
              )}
            </div>
          ) : (
            !loadError && (
              <p role="status" className="text-xs text-secondary">
                Đang tải thông tin máy…
              </p>
            )
          )}
        </div>

        {machine && (
          <div className="shrink-0">
            {active ? (
              <button
                type="button"
                disabled={busy || machine.status === "cancelling"}
                onClick={() => void action("cancel")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-surface hover:bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-600 hover:text-rose-700 transition-colors disabled:opacity-50"
              >
                <svg
                  className="w-3.5 h-3.5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <rect x="6" y="6" width="12" height="12" rx="1.5" />
                </svg>
                {machine.status === "cancelling" ? "Đang hủy…" : "Hủy kiểm tra"}
              </button>
            ) : (
              <button
                type="button"
                disabled={busy || loadError}
                onClick={() => void action("start")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-accent hover:bg-accent-hover text-white px-4 py-2 text-xs font-semibold transition-colors shadow-xs disabled:opacity-50"
              >
                <svg
                  className="w-3.5 h-3.5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polygon points="6 4 20 12 6 20 6 4" />
                </svg>
                {busy ? "Đang kết nối…" : "Chạy kiểm tra"}
              </button>
            )}
          </div>
        )}
      </div>

      {loadError && <AlertBox message="Không thể tải trạng thái máy. Đang thử kết nối lại." />}
      {error && <AlertBox message={error} />}

      {result && (
        <div className="space-y-4">
          {hasHardwareMeta && (
            <div className="rounded-xl border border-subtle bg-canvas p-3.5 space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {result.cpu && (
                  <div className="min-w-0 space-y-0.5">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted">
                      Bộ xử lý (CPU)
                    </div>
                    <div className="text-xs font-semibold text-primary break-words">
                      {result.cpu}
                    </div>
                    {result.cores !== undefined && (
                      <div className="text-[11px] font-mono tabular-nums text-secondary">
                        {result.cores} luồng xử lý
                      </div>
                    )}
                  </div>
                )}

                {result.ramGiB !== undefined && (
                  <div className="space-y-0.5">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted">
                      Bộ nhớ RAM
                    </div>
                    <div className="text-sm font-mono tabular-nums font-bold text-primary">
                      {result.ramGiB} GiB
                    </div>
                  </div>
                )}

                {result.sampleSeconds !== undefined && (
                  <div className="space-y-0.5">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted">
                      Mẫu đo chuẩn
                    </div>
                    <div className="text-sm font-mono tabular-nums font-bold text-primary">
                      {result.sampleSeconds} giây
                    </div>
                  </div>
                )}
              </div>

              {(result.ffmpeg || result.ffprobe) && (
                <div className="border-t border-subtle/80 pt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-secondary">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">
                    Công cụ media
                    {result.ffmpegSource === "project" ? " (Thư mục dự án)" : ""}
                  </span>
                  {result.ffmpeg && <span className="font-mono">{result.ffmpeg}</span>}
                  {result.ffprobe && <span className="font-mono">{result.ffprobe}</span>}
                </div>
              )}
            </div>
          )}

          {result.renderEncoders && result.renderEncoders.length > 0 && (
            <div className="rounded-xl border border-subtle bg-canvas/60 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-bold text-primary">
                  So sánh bộ mã hóa xuất video
                </h4>
                {result.recommendedRender && (
                  <span className="inline-flex items-center rounded-full border border-indigo-200 bg-selected px-2.5 py-0.5 text-[11px] font-semibold text-accent">
                    Đề xuất: {result.recommendedRender.label}
                  </span>
                )}
              </div>

              <div className="divide-y divide-subtle/70 rounded-lg border border-subtle bg-surface overflow-hidden">
                {result.renderEncoders.map((item) => {
                  const isApplied = machine?.renderEncoder === item.encoder;
                  const isSaving = savingEncoder === item.encoder;
                  return (
                    <div
                      key={item.encoder}
                      className={`flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 text-xs ${
                        item.selected ? "bg-selected/35" : ""
                      }`}
                    >
                      <div className="min-w-0 flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-primary">{item.label}</span>
                        {item.selected && (
                          <span className="inline-flex items-center rounded-full border border-indigo-200 bg-selected px-2 py-0.5 text-[10px] font-semibold text-accent">
                            Nhanh nhất
                          </span>
                        )}
                        {!item.available && (
                          <span className="text-[11px] text-muted">Không hỗ trợ trên máy này</span>
                        )}
                      </div>

                      <div className="flex items-center gap-3">
                        {item.available && item.speed !== undefined && (
                          <div className="flex items-center gap-3 font-mono tabular-nums text-[11px] text-secondary">
                            <span className="font-semibold text-primary">
                              {item.speed} phút/phút
                            </span>
                            {item.seconds !== undefined && <span>{item.seconds} giây</span>}
                            {item.ramPercent !== undefined && (
                              <span className={ramTextTone(item.ramPercent)}>
                                RAM {item.ramPercent}%
                              </span>
                            )}
                          </div>
                        )}

                        {item.available && (
                          <button
                            type="button"
                            disabled={isApplied || savingEncoder !== null || active}
                            onClick={() => void applyRenderEncoder(item.encoder)}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors disabled:opacity-60 ${
                              isApplied
                                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                : "border-subtle bg-surface hover:bg-canvas text-primary"
                            }`}
                          >
                            {isApplied
                              ? "Đang áp dụng"
                              : isSaving
                                ? "Đang lưu…"
                                : "Áp dụng"}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {hasTests && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {result.tests?.srt && (
                <TestResult
                  title="Tách SRT"
                  test={result.tests.srt}
                  measuring={measuring}
                  condition={`faster-whisper · ${result.model} · ${result.device} · ${result.precision}`}
                />
              )}
              {result.tests?.render && (
                <TestResult
                  title="Xuất video có phụ đề"
                  test={result.tests.render}
                  measuring={measuring}
                  condition={result.render}
                />
              )}
            </div>
          )}

          {result.error && <AlertBox message={result.error} />}
        </div>
      )}
    </section>
  );
}
