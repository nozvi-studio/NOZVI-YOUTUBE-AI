import React from "react";
import {
  cleanLineWarnings,
  describeLineQc,
  needsReview,
  time,
  UNKNOWN_WARNING,
  type Draft,
  type Line,
} from "./narrationModel.ts";

export type NarrationSplitAt = {
  index: number;
  ms: number;
  second: string;
};

interface NarrationCueRowProps {
  l: Line;
  i: number;
  lines: Line[];
  locked: boolean;
  isEffectiveClimax: (line: Line) => boolean;
  updateLine: (i: number, changes: Partial<Line>) => void;
  update: (changes: Partial<Draft>) => void;
  loadingAudioKey: string | null;
  listen: (
    line?: Pick<Line, "start" | "end">,
    audioKey?: string
  ) => Promise<void>;
  splitAt: NarrationSplitAt | undefined;
  setSplitAt: React.Dispatch<React.SetStateAction<NarrationSplitAt | undefined>>;
}

export function NarrationCueRow({
  l,
  i,
  lines,
  locked,
  isEffectiveClimax,
  updateLine,
  update,
  loadingAudioKey,
  listen,
  splitAt,
  setSplitAt,
}: NarrationCueRowProps) {
  const rowNeedsReview = needsReview(l);
  const audioKey = `${l.group}-${l.start}-${i}`;
  const effectiveWarnings = cleanLineWarnings(
    l.speaker,
    l.warnings
  );
  const displayWarnings =
    l.speaker === 0
      ? effectiveWarnings.filter(
          (w) => w !== UNKNOWN_WARNING
        )
      : effectiveWarnings;
  return (
    <tr
      className={
        rowNeedsReview
          ? "bg-amber-50/40 align-top"
          : "hover:bg-canvas/40 align-top"
      }
    >
      <td className="py-3 px-4 text-center font-mono text-muted tabular-nums">
        {l.index || i + 1}
      </td>
      <td className="py-3 px-3 font-mono text-[11px] text-secondary whitespace-nowrap tabular-nums">
        <div>{time(l.start)}</div>
        <div className="text-muted">{time(l.end)}</div>
        <div className="text-[10px] font-semibold text-primary mt-0.5">
          {((l.end - l.start) / 1000).toFixed(2)}s
        </div>
      </td>
      <td className="py-3 px-3 text-primary whitespace-pre-wrap break-words leading-relaxed">
        <div className="flex flex-wrap items-center gap-1.5 mb-1">
          <span
            className={`text-[11px] font-semibold ${
              l.speaker === 1 || l.speaker === 2
                ? "text-primary"
                : "text-amber-800"
            }`}
          >
            {l.speaker === 1
              ? "Giọng nam"
              : l.speaker === 2
                ? "Giọng nữ"
                : "Cần nghe lại"}
          </span>
          {typeof l.character === "number" && l.character > 0 && (
            <span className="px-1.5 py-0.2 rounded bg-canvas border border-subtle text-[10px] font-medium text-secondary">
              NV #{l.character}
            </span>
          )}
          {l.roleSource === "knn" && (
            <span className="px-1.5 py-0.2 rounded bg-sky-50 border border-sky-200 text-[10px] font-medium text-sky-700">
              KNN
            </span>
          )}
          {(typeof l.climaxScore === "number" && l.climaxScore >= 0.4) ||
          isEffectiveClimax(l) ? (
            <span
              className={`px-1.5 py-0.2 rounded border text-[10px] font-medium ${
                isEffectiveClimax(l)
                  ? "bg-rose-50 border-rose-200 text-rose-700"
                  : "bg-canvas border-subtle text-muted"
              }`}
            >
              Cao trào {Math.round((l.climaxScore ?? 0) * 100)}%
            </span>
          ) : null}
        </div>
        <p className="text-secondary">
          {l.original || (
            <span className="italic text-muted">
              Không có lời gốc
            </span>
          )}
        </p>
        {displayWarnings.length > 0 && (
          <p className="text-[11px] text-amber-800 mt-1">
            {displayWarnings.join(" · ")}
          </p>
        )}
      </td>
      <td className="py-3 px-3 space-y-2">
        <textarea
          aria-label={`Lời đọc câu ${l.index || i + 1}`}
          rows={2}
          disabled={locked}
          value={l.text}
          onChange={(e) =>
            updateLine(i, {
              text: e.target.value,
              confirmed: false,
            })
          }
          className="w-full rounded-lg border border-subtle bg-canvas px-2.5 py-1.5 text-xs text-primary focus:border-accent focus:outline-none resize-y"
        />
        {(() => {
          const qcInfo = describeLineQc(l.qc);
          if (!qcInfo) return null;
          return (
            <p
              className={`text-[11px] ${
                qcInfo.tone === "flagged"
                  ? "text-rose-700 font-semibold"
                  : "text-emerald-700"
              }`}
            >
              {qcInfo.text}
            </p>
          );
        })()}
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Chọn giọng đọc câu ${l.index || i + 1}`}
            disabled={locked}
            value={l.speaker}
            onChange={(e) =>
              updateLine(i, {
                speaker: Number(e.target.value),
                confirmed: false,
              })
            }
            className="px-2.5 py-1 rounded-lg bg-canvas border border-subtle text-xs text-primary focus:border-accent focus:outline-none"
          >
            <option value={0}>Chưa xác định</option>
            <option value={1}>Giọng nam</option>
            <option value={2}>Giọng nữ</option>
          </select>

          <select
            aria-label={`Chế độ cao trào câu ${l.index || i + 1}`}
            disabled={locked}
            value={
              l.climaxManual
                ? l.climax
                  ? "on"
                  : "off"
                : "auto"
            }
            onChange={(e) => {
              const mode = e.target.value;
              if (mode === "auto") {
                updateLine(i, {
                  climaxManual: false,
                  climax: undefined,
                });
              } else {
                updateLine(i, {
                  climaxManual: true,
                  climax: mode === "on",
                });
              }
            }}
            className="px-2 py-1 rounded-lg bg-canvas border border-subtle text-xs text-primary focus:border-accent focus:outline-none"
          >
            <option value="auto">
              Cao trào: Tự động
              {isEffectiveClimax({
                ...l,
                climaxManual: false,
              })
                ? " (Bật)"
                : ""}
            </option>
            <option value="on">Cao trào: Bật</option>
            <option value="off">Cao trào: Tắt</option>
          </select>

          <button
            type="button"
            disabled={loadingAudioKey === audioKey}
            onClick={() => void listen(l, audioKey)}
            className="px-2.5 py-1 rounded-lg bg-surface hover:bg-canvas border border-subtle text-xs font-medium text-primary transition-colors disabled:opacity-50"
          >
            {loadingAudioKey === audioKey
              ? "Đang tải..."
              : "Nghe đoạn gốc"}
          </button>

          <button
            type="button"
            disabled={locked}
            onClick={() =>
              setSplitAt({
                index: i,
                ms: Math.floor((l.start + l.end) / 2),
                second: "",
              })
            }
            className="px-2.5 py-1 rounded-lg bg-surface hover:bg-canvas border border-subtle text-xs font-medium text-secondary hover:text-primary transition-colors disabled:opacity-50"
          >
            Tách câu
          </button>

          {effectiveWarnings.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-amber-800 font-medium cursor-pointer select-none whitespace-nowrap">
              <input
                type="checkbox"
                disabled={locked}
                checked={l.confirmed}
                onChange={(e) =>
                  updateLine(i, {
                    confirmed: e.target.checked,
                  })
                }
                className="w-3.5 h-3.5 rounded border-amber-300 text-accent focus:ring-accent"
              />
              <span>Đã nghe và xác nhận</span>
            </label>
          )}
        </div>

        {splitAt?.index === i && (
          <div className="p-3 rounded-xl bg-canvas border border-subtle space-y-2 mt-2">
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-xs font-medium text-primary">
                Mốc tách (giây){" "}
                <input
                  type="number"
                  step="0.001"
                  value={splitAt.ms / 1000}
                  onChange={(e) =>
                    setSplitAt({
                      ...splitAt,
                      ms: Math.round(
                        Number(e.target.value) * 1000
                      ),
                    })
                  }
                  className="w-28 ml-1 px-2 py-1 rounded-lg border border-subtle bg-surface font-mono text-xs text-primary"
                />
              </label>
            </div>
            <textarea
              rows={2}
              placeholder="Nhập lời đọc cho phần sau..."
              value={splitAt.second}
              onChange={(e) =>
                setSplitAt({
                  ...splitAt,
                  second: e.target.value,
                })
              }
              className="w-full rounded-lg border border-subtle bg-surface px-2.5 py-1.5 text-xs text-primary focus:border-accent focus:outline-none"
            />
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={
                  !(
                    l.start < splitAt.ms &&
                    splitAt.ms < l.end &&
                    splitAt.second.trim()
                  )
                }
                onClick={() => {
                  const next = [...lines];
                  next.splice(
                    i,
                    1,
                    {
                      ...l,
                      end: splitAt.ms,
                      confirmed: false,
                    },
                    {
                      ...l,
                      start: splitAt.ms,
                      text: splitAt.second,
                      confirmed: false,
                    }
                  );
                  update({ lines: next });
                  setSplitAt(undefined);
                }}
                className="px-3 py-1 rounded-lg bg-accent hover:bg-accent-hover text-white text-xs font-semibold disabled:opacity-50"
              >
                Áp dụng mốc tách
              </button>
              <button
                type="button"
                onClick={() => setSplitAt(undefined)}
                className="px-3 py-1 rounded-lg bg-surface border border-subtle text-xs text-secondary hover:text-primary"
              >
                Hủy tách
              </button>
            </div>
          </div>
        )}
      </td>
    </tr>
  );
}
