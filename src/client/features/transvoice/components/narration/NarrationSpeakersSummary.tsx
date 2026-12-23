import React from "react";
import type { TaskSpeakersResponse } from "../../../../types/transvoice.ts";

interface NarrationSpeakersSummaryProps {
  speakersInfo: TaskSpeakersResponse;
  busy: boolean;
  showSpeakersTable: boolean;
  setShowSpeakersTable: React.Dispatch<React.SetStateAction<boolean>>;
  confirmReanalyzeSpeakers: boolean;
  setConfirmReanalyzeSpeakers: React.Dispatch<React.SetStateAction<boolean>>;
  isReanalyzingSpeakers: boolean;
  handleReanalyzeSpeakers: () => Promise<void>;
}

export function NarrationSpeakersSummary({
  speakersInfo,
  busy,
  showSpeakersTable,
  setShowSpeakersTable,
  confirmReanalyzeSpeakers,
  setConfirmReanalyzeSpeakers,
  isReanalyzingSpeakers,
  handleReanalyzeSpeakers,
}: NarrationSpeakersSummaryProps) {
  return (
    <div className="px-5 py-2 border-b border-subtle bg-canvas/50 shrink-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-primary">
            Nhân vật &amp; Giới tính:
          </span>
          <span className="px-2 py-0.5 rounded-full bg-surface border border-subtle text-[11px] font-medium text-primary">
            {speakersInfo.genderEngine === "speechbrain-ecapa"
              ? "ECAPA-TDNN"
              : speakersInfo.genderEngine === "f0"
                ? "Phân tích cao độ F0"
                : speakersInfo.genderEngine || "Đang phân tích"}
          </span>
          <span className="text-secondary">
            {speakersInfo.characters.length} nhân vật
            {speakersInfo.knnResolvedCount > 0
              ? ` · ${speakersInfo.knnResolvedCount} câu gán KNN`
              : ""}
            {speakersInfo.climaxCandidateCount > 0
              ? ` · ${speakersInfo.climaxCandidateCount} câu cao trào`
              : ""}
          </span>
          {speakersInfo.stale && (
            <span className="px-2 py-0.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 text-[11px] font-medium">
              Phân tích cũ (cần chạy lại với ECAPA-TDNN)
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {speakersInfo.characters.length > 0 && (
            <button
              type="button"
              onClick={() => setShowSpeakersTable((prev) => !prev)}
              className="px-2.5 py-1 rounded-lg bg-surface hover:bg-canvas border border-subtle text-[11px] font-medium text-primary transition-colors cursor-pointer"
            >
              {showSpeakersTable
                ? "Ẩn bảng nhân vật"
                : `Xem ${speakersInfo.characters.length} nhân vật`}
            </button>
          )}

          {!confirmReanalyzeSpeakers ? (
            <button
              type="button"
              disabled={busy || isReanalyzingSpeakers}
              onClick={() => setConfirmReanalyzeSpeakers(true)}
              className="px-2.5 py-1 rounded-lg bg-surface hover:bg-canvas border border-subtle text-[11px] font-medium text-primary transition-colors disabled:opacity-50 cursor-pointer"
            >
              {isReanalyzingSpeakers
                ? "Đang phân tích lại..."
                : "Phân tích lại người nói"}
            </button>
          ) : (
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] text-amber-800">
                Đặt lại bản rà soát các thị trường?
              </span>
              <button
                type="button"
                disabled={isReanalyzingSpeakers}
                onClick={() => void handleReanalyzeSpeakers()}
                className="px-2 py-0.5 rounded bg-amber-600 hover:bg-amber-500 text-white text-[11px] font-semibold cursor-pointer"
              >
                Xác nhận
              </button>
              <button
                type="button"
                disabled={isReanalyzingSpeakers}
                onClick={() => setConfirmReanalyzeSpeakers(false)}
                className="px-2 py-0.5 rounded border border-subtle bg-surface text-[11px] text-secondary cursor-pointer"
              >
                Hủy
              </button>
            </div>
          )}
        </div>
      </div>

      {showSpeakersTable && speakersInfo.characters.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-subtle bg-surface">
          <table className="w-full text-left text-[11px] border-collapse">
            <thead className="bg-canvas border-b border-subtle text-muted uppercase">
              <tr>
                <th className="py-1.5 px-3 font-semibold">Nhân vật</th>
                <th className="py-1.5 px-3 font-semibold">Giới tính</th>
                <th className="py-1.5 px-3 font-semibold">Độ tin cậy</th>
                <th className="py-1.5 px-3 font-semibold">Xác suất nam</th>
                <th className="py-1.5 px-3 font-semibold">Phương pháp</th>
                <th className="py-1.5 px-3 font-semibold">Nhóm / Mượn</th>
                <th className="py-1.5 px-3 font-semibold text-right">
                  Số câu
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle">
              {speakersInfo.characters.map((ch) => (
                <tr key={ch.id}>
                  <td className="py-1.5 px-3 font-semibold text-primary">
                    NV #{ch.id}
                  </td>
                  <td className="py-1.5 px-3">
                    {ch.gender === "male"
                      ? "Nam"
                      : ch.gender === "female"
                        ? "Nữ"
                        : "Chưa rõ"}
                  </td>
                  <td className="py-1.5 px-3 font-mono tabular-nums">
                    {typeof ch.genderConfidence === "number"
                      ? `${Math.round(ch.genderConfidence * 100)}%`
                      : "—"}
                  </td>
                  <td className="py-1.5 px-3 font-mono tabular-nums">
                    {typeof ch.probMale === "number"
                      ? `${Math.round(ch.probMale * 100)}%`
                      : "—"}
                  </td>
                  <td className="py-1.5 px-3 text-secondary">
                    {ch.genderMethod || "—"}
                  </td>
                  <td className="py-1.5 px-3 text-secondary">
                    {ch.borrowedFrom != null
                      ? `Mượn từ NV #${ch.borrowedFrom}`
                      : ch.cluster != null
                        ? `Cụm #${ch.cluster}`
                        : "—"}
                  </td>
                  <td className="py-1.5 px-3 text-right font-mono tabular-nums">
                    {ch.lineCount}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
