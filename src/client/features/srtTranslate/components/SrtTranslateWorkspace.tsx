import { useCallback, useEffect, useRef, useState } from "react";
import { ConfirmModal } from "../../../components/common/ConfirmModal.tsx";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { useTransVoiceActions, useTransVoiceState } from "../../../contexts/TransVoiceUploadContext.tsx";
import { listMarkets } from "../../../services/marketApi.ts";
import type { Market } from "../../../types/market.ts";
import type { TaskSrtCompareResponse } from "../../../types/transvoice.ts";
import { SrtCompareModal, type SrtCompareViewMode } from "../../transvoice/components/SrtCompareModal.tsx";
import { TranslationCostPanel } from "../../transvoice/components/TranslationCostPanel.tsx";
import * as api from "../services/srtJobsApi.ts";
import {
  applySrtJobEvent,
  applySrtJobEventToCompare,
  type RejectedSrtFile,
  type SrtJob,
} from "../srtJobs.ts";
import { SrtIntakePanel } from "./SrtIntakePanel.tsx";
import { SrtJobTable } from "./SrtJobTable.tsx";

interface OpenDetail {
  job: SrtJob;
  marketCode: string | null;
}

function errorText(err: unknown): string {
  return err instanceof Error && err.message ? err.message : "Đã có lỗi. Vui lòng thử lại.";
}

export function SrtTranslateWorkspace() {
  const { getAccessToken, isProfileVerified, showToast } = useAuth();
  const { isSseConnected } = useTransVoiceState();
  const { subscribeSrtJobUpdates } = useTransVoiceActions();

  const [jobs, setJobs] = useState<SrtJob[]>([]);
  const [markets, setMarkets] = useState<Market[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set());
  const [deleting, setDeleting] = useState<SrtJob | null>(null);

  const [detail, setDetail] = useState<OpenDetail | null>(null);
  const [viewMode, setViewMode] = useState<SrtCompareViewMode>("single");
  const [compare, setCompare] = useState<TaskSrtCompareResponse | null>(null);
  const [compareError, setCompareError] = useState("");
  const [isLoadingCompare, setIsLoadingCompare] = useState(false);
  const [compareVersion, setCompareVersion] = useState(0);

  const eventCount = useRef(0);
  const openJobId = useRef<string | null>(null);
  openJobId.current = detail?.job.id ?? null;

  const withToken = useCallback(
    async <T,>(call: (token: string) => Promise<T>): Promise<T> => {
      const token = await getAccessToken();
      if (!token) throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
      return call(token);
    },
    [getAccessToken]
  );

  const reload = useCallback(async () => {
    try {
      // A live update that arrives while the list loads is newer than the list: load again.
      for (let attempt = 0; attempt < 3; attempt += 1) {
        const before = eventCount.current;
        setJobs(await withToken(api.listSrtJobs));
        if (eventCount.current === before) break;
      }
    } catch (err) {
      showToast(errorText(err), "error");
    } finally {
      setIsLoading(false);
    }
  }, [showToast, withToken]);

  // Also covers updates missed while the live connection was down.
  useEffect(() => {
    if (isProfileVerified) void reload();
  }, [isProfileVerified, isSseConnected, reload]);

  useEffect(() => {
    if (!isProfileVerified) return;
    let active = true;
    withToken((token) => listMarkets(token, { isActive: true }))
      .then((items) => active && setMarkets(items))
      .catch((err) => active && showToast(errorText(err), "error"));
    return () => {
      active = false;
    };
  }, [isProfileVerified, showToast, withToken]);

  useEffect(
    () =>
      subscribeSrtJobUpdates((event) => {
        eventCount.current += 1;
        if (event === null) {
          void reload();
          return;
        }
        setJobs((prev) => applySrtJobEvent(prev, event));
        setCompare((prev) => prev && applySrtJobEventToCompare(prev, event));
        // Progress alone does not change the text on screen, and the file can be long.
        if (event.jobId === openJobId.current && event.status !== "translating") {
          setCompareVersion((n) => n + 1);
        }
      }),
    [reload, subscribeSrtJobUpdates]
  );

  const detailJobId = detail?.job.id ?? null;
  const detailMarket = detail?.marketCode ?? null;
  useEffect(() => {
    if (!detailJobId) return;
    let active = true;
    setIsLoadingCompare(true);
    withToken((token) => api.fetchSrtJobCompare(token, detailJobId, detailMarket, viewMode === "parallel"))
      .then((data) => {
        if (!active) return;
        setCompare(data);
        setCompareError("");
      })
      .catch((err) => active && setCompareError(errorText(err)))
      .finally(() => active && setIsLoadingCompare(false));
    return () => {
      active = false;
    };
  }, [compareVersion, detailJobId, detailMarket, viewMode, withToken]);

  /** Run one action on a job, with its buttons locked, then show the server's state. */
  const act = async (jobId: string, call: (token: string) => Promise<unknown>) => {
    setBusyIds((prev) => new Set(prev).add(jobId));
    try {
      await withToken(call);
    } catch (err) {
      showToast(errorText(err), "error");
    }
    await reload();
    setBusyIds((prev) => {
      const next = new Set(prev);
      next.delete(jobId);
      return next;
    });
  };

  const upload = async (files: File[]): Promise<RejectedSrtFile[]> => {
    try {
      const { rejected } = await withToken((token) => api.createSrtJobs(token, files));
      await reload();
      return rejected;
    } catch (err) {
      return files.map((file) => ({ fileName: file.name, reason: errorText(err) }));
    }
  };

  const download = async (job: SrtJob, marketCodes: Array<string | null>) => {
    try {
      for (const code of marketCodes) {
        await withToken((token) => api.downloadSrtJob(token, job, code));
      }
    } catch (err) {
      showToast(errorText(err), "error");
    }
  };

  const openDetail = (job: SrtJob, marketCode: string | null) => {
    setCompare(null);
    setCompareError("");
    setViewMode("single");
    setDetail({ job, marketCode });
  };

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary px-4 sm:px-5 py-4 space-y-4 w-full">
      <header className="border-b border-subtle pb-3">
        <h2 className="text-lg sm:text-xl font-bold text-primary tracking-tight">Dịch SRT</h2>
      </header>

      <TranslationCostPanel />

      <SrtIntakePanel onUpload={upload} />

      <SrtJobTable
        jobs={jobs}
        markets={markets}
        isLoading={isLoading}
        busyIds={busyIds}
        onOpen={openDetail}
        onDownload={(job, codes) => void download(job, codes)}
        onTranslate={(job, ids) => void act(job.id, (token) => api.translateSrtJob(token, job.id, ids))}
        onCancel={(job) => void act(job.id, (token) => api.cancelSrtJob(token, job.id))}
        onDelete={setDeleting}
      />

      <SrtCompareModal
        isOpen={detail !== null}
        fileName={detail?.job.fileName ?? null}
        data={compare}
        isLoading={isLoadingCompare && compare === null}
        errorMessage={compareError}
        isTranslatingAction={detail !== null && busyIds.has(detail.job.id)}
        viewMode={viewMode}
        onChangeViewMode={setViewMode}
        onClose={() => setDetail(null)}
        onRefresh={() => setCompareVersion((n) => n + 1)}
        onSelectMarketTab={(marketCode) => setDetail((prev) => prev && { ...prev, marketCode })}
        onTranslateNow={() => {
          const marketId = compare?.marketId;
          if (!detail) return;
          if (!marketId) {
            showToast("Chọn thị trường cho file này trong danh sách trước khi dịch.", "info");
            return;
          }
          void act(detail.job.id, (token) => api.translateSrtJob(token, detail.job.id, [marketId]));
        }}
        onDownloadOriginal={() => detail && void download(detail.job, [null])}
        onDownloadTranslated={(code) => {
          const marketCode = code || compare?.marketCode;
          if (detail && marketCode) void download(detail.job, [marketCode]);
        }}
      />

      <ConfirmModal
        isOpen={deleting !== null}
        title="Xóa file SRT"
        description={`Xóa "${deleting?.fileName ?? ""}" cùng mọi bản dịch của file này? Không khôi phục lại được.`}
        confirmLabel="Xóa"
        cancelLabel="Hủy bỏ"
        isDangerous
        onConfirm={() => {
          const job = deleting;
          setDeleting(null);
          if (job) void act(job.id, (token) => api.deleteSrtJob(token, job.id));
        }}
        onCancel={() => setDeleting(null)}
      />
    </div>
  );
}
