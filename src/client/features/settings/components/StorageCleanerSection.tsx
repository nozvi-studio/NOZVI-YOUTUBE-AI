import React, { useCallback, useEffect, useState } from "react";
import { ConfirmModal } from "../../../components/common/ConfirmModal.tsx";
import {
  clearStorageCache,
  deleteStorageTrashEntry,
  fetchStorageReport,
  fetchStorageRuntime,
  fetchStorageTrash,
  purgeStorageTrash,
  restoreStorageTrashEntry,
  runStorageCleanup,
  StorageHttpError,
  updateStoragePolicy,
} from "../services/storageApi.ts";
import type {
  StorageCleanupResult,
  StorageDiskPolicy,
  StorageReportResponse,
  StorageRuntimeStatusResponse,
  StorageTrashEntry,
} from "../types.ts";

interface StorageCleanerSectionProps {
  getAccessToken: () => Promise<string | null>;
  showToast: (message: string, type?: "success" | "error" | "info") => void;
}

function formatBytes(bytes: number): string {
  const safe = Math.max(0, Number(bytes) || 0);
  if (safe < 1024) return `${Math.round(safe)} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = safe / 1024;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  return `${value >= 100 ? value.toFixed(0) : value.toFixed(1)} ${units[unitIdx]}`;
}

export function StorageCleanerSection({
  getAccessToken,
  showToast,
}: StorageCleanerSectionProps) {
  const [report, setReport] = useState<StorageReportResponse | null>(null);
  const [runtimeStatus, setRuntimeStatus] =
    useState<StorageRuntimeStatusResponse | null>(null);
  const [isRefreshingRuntime, setIsRefreshingRuntime] = useState(false);
  const [trashEntries, setTrashEntries] = useState<StorageTrashEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  // Cleanup selection
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [useTrash, setUseTrash] = useState(true);
  const [ignoreAge, setIgnoreAge] = useState(false);
  const [isRunningCleanup, setIsRunningCleanup] = useState(false);
  const [isConfirmingCache, setIsConfirmingCache] = useState(false);
  const [isClearingCache, setIsClearingCache] = useState(false);
  const [lastCleanupResult, setLastCleanupResult] =
    useState<StorageCleanupResult | null>(null);

  // Policy draft
  const [policyDraft, setPolicyDraft] = useState<StorageDiskPolicy | null>(null);
  const [isSavingPolicy, setIsSavingPolicy] = useState(false);

  // Trash actions
  const [busyTrashId, setBusyTrashId] = useState<string | null>(null);
  const [isPurgingTrash, setIsPurgingTrash] = useState(false);

  const loadAll = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const [rep, trash, rt] = await Promise.all([
        fetchStorageReport(token),
        fetchStorageTrash(token),
        fetchStorageRuntime(token).catch(() => null),
      ]);
      setReport(rep);
      setTrashEntries(trash);
      if (rt) setRuntimeStatus(rt);
      setPolicyDraft(rep.policy);
      setSelectedCategories((prev) =>
        prev.length > 0
          ? prev
          : rep.categories.filter((c) => c.auto).map((c) => c.id)
      );
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể tải thông tin dung lượng lưu trữ."
      );
    } finally {
      setIsLoading(false);
    }
  }, [getAccessToken]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const toggleCategory = (catId: string) => {
    setSelectedCategories((prev) =>
      prev.includes(catId) ? prev.filter((id) => id !== catId) : [...prev, catId]
    );
  };

  const handleRefreshRuntime = async () => {
    setIsRefreshingRuntime(true);
    try {
      const token = await getAccessToken();
      if (!token) return;
      const rt = await fetchStorageRuntime(token, true);
      setRuntimeStatus(rt);
      showToast("Đã cập nhật tình trạng môi trường chạy.", "success");
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể kiểm tra lại môi trường chạy."
      );
    } finally {
      setIsRefreshingRuntime(false);
    }
  };

  const handleCleanup = async (dryRun: boolean) => {
    if (selectedCategories.length === 0) {
      showToast("Vui lòng chọn ít nhất một nhóm dữ liệu cần dọn.", "info");
      return;
    }
    setIsRunningCleanup(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const result = await runStorageCleanup(token, {
        categories: selectedCategories,
        dryRun,
        useTrash,
        ignoreAge,
      });
      setLastCleanupResult(result);
      if (dryRun) {
        showToast(
          `Xem trước: có thể thu hồi ${formatBytes(result.bytes)} (${result.items} mục).`,
          "info"
        );
      } else {
        showToast(
          `Đã dọn ${result.items} mục, giải phóng ${formatBytes(result.bytes)}.`,
          "success"
        );
        await loadAll();
      }
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể thực hiện dọn dẹp."
      );
    } finally {
      setIsRunningCleanup(false);
    }
  };

  const handleClearCache = async () => {
    setIsConfirmingCache(false);
    setIsClearingCache(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const result = await clearStorageCache(token);
      setLastCleanupResult(result);
      showToast(
        `Đã dọn cache: ${result.items} mục, giải phóng ${formatBytes(result.bytes)}.`,
        "success"
      );
      await loadAll();
    } catch (err) {
      setError(
        err instanceof StorageHttpError ? err.detail : "Không thể dọn cache."
      );
    } finally {
      setIsClearingCache(false);
    }
  };

  const handleSavePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!policyDraft) return;
    setIsSavingPolicy(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const updated = await updateStoragePolicy(token, policyDraft);
      setPolicyDraft(updated);
      setReport((prev) => (prev ? { ...prev, policy: updated } : prev));
      showToast("Đã lưu chính sách dọn dẹp ổ đĩa tự động.", "success");
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể lưu chính sách dọn dẹp."
      );
    } finally {
      setIsSavingPolicy(false);
    }
  };

  const handleRestoreTrash = async (entry: StorageTrashEntry) => {
    setBusyTrashId(entry.id);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      await restoreStorageTrashEntry(token, entry.id);
      showToast(`Đã khôi phục "${entry.label}".`, "success");
      await loadAll();
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể khôi phục mục từ thùng rác."
      );
    } finally {
      setBusyTrashId(null);
    }
  };

  const handleDeleteTrash = async (entry: StorageTrashEntry) => {
    setBusyTrashId(entry.id);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      await deleteStorageTrashEntry(token, entry.id);
      showToast(`Đã xóa vĩnh viễn "${entry.label}".`, "success");
      await loadAll();
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể xóa mục trong thùng rác."
      );
    } finally {
      setBusyTrashId(null);
    }
  };

  const handlePurgeAllTrash = async () => {
    if (trashEntries.length === 0) return;
    setIsPurgingTrash(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const res = await purgeStorageTrash(token);
      showToast(
        `Đã dọn sạch ${res.removed} mục trong thùng rác (${formatBytes(res.freedBytes)}).`,
        "success"
      );
      await loadAll();
    } catch (err) {
      setError(
        err instanceof StorageHttpError
          ? err.detail
          : "Không thể dọn sạch thùng rác."
      );
    } finally {
      setIsPurgingTrash(false);
    }
  };

  if (isLoading && !report) {
    return (
      <p className="text-xs text-secondary py-3">
        Đang quét dung lượng dữ liệu trung gian và thùng rác...
      </p>
    );
  }

  const usedPct =
    report && report.disk.totalBytes > 0
      ? Math.round((report.disk.usedBytes / report.disk.totalBytes) * 100)
      : 0;

  return (
    <div className="space-y-4">
      {error && (
        <div
          role="alert"
          className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium"
        >
          {error}
        </div>
      )}

      {runtimeStatus && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-bold text-primary">
              Tình trạng môi trường chạy
            </p>
            <button
              type="button"
              disabled={isRefreshingRuntime}
              onClick={() => void handleRefreshRuntime()}
              className="px-3 py-1 rounded-lg border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary transition-colors disabled:opacity-50"
            >
              {isRefreshingRuntime ? "Đang kiểm tra..." : "Kiểm tra lại"}
            </button>
          </div>

          <div className="overflow-x-auto border border-subtle rounded-xl bg-surface">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-canvas border-b border-subtle text-secondary">
                  <th className="px-3 py-2 font-semibold">Thành phần</th>
                  <th className="px-3 py-2 font-semibold">Trạng thái</th>
                  <th className="px-3 py-2 font-semibold">Chi tiết</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-subtle">
                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    Python &amp; Khởi tạo
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.python.inVenv
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-amber-50 border-amber-200 text-amber-800"
                      }`}
                    >
                      {runtimeStatus.python.inVenv
                        ? "Môi trường cô lập"
                        : "Python hệ thống"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary font-mono">
                    Python {runtimeStatus.python.version} ({runtimeStatus.os})
                    {runtimeStatus.bootstrap.present
                      ? ` · Bootstrap: ${
                          runtimeStatus.bootstrap.extras.length > 0
                            ? runtimeStatus.bootstrap.extras.join(", ")
                            : "cơ bản"
                        }`
                      : " · Chưa chạy script khởi tạo"}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    Phần cứng &amp; GPU
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.hardware.cudaAvailable
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-amber-50 border-amber-200 text-amber-800"
                      }`}
                    >
                      {runtimeStatus.hardware.cudaAvailable
                        ? "CUDA sẵn sàng"
                        : "Chạy CPU"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary">
                    {runtimeStatus.hardware.cpuCores} nhân CPU ·{" "}
                    {runtimeStatus.hardware.ramGiB} GB RAM
                    {runtimeStatus.hardware.gpuName
                      ? ` · ${runtimeStatus.hardware.gpuName} (${runtimeStatus.hardware.vramGiB} GB VRAM)`
                      : " · Không phát hiện GPU NVIDIA"}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    FFmpeg &amp; FFprobe
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.binaries.ffmpeg.available &&
                        runtimeStatus.binaries.ffprobe.available
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-red-50 border-red-200 text-red-800"
                      }`}
                    >
                      {runtimeStatus.binaries.ffmpeg.available &&
                      runtimeStatus.binaries.ffprobe.available
                        ? "Sẵn sàng"
                        : "Thiếu công cụ"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary font-mono truncate max-w-[320px]">
                    ffmpeg: {runtimeStatus.binaries.ffmpeg.available ? "OK" : "Thiếu"} ·
                    ffprobe: {runtimeStatus.binaries.ffprobe.available ? "OK" : "Thiếu"}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    OCR phụ đề cứng
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.services.ocr.available
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-canvas border-subtle text-secondary"
                      }`}
                    >
                      {runtimeStatus.services.ocr.available
                        ? runtimeStatus.services.ocr.gpu
                          ? "Sẵn sàng (GPU)"
                          : "Sẵn sàng (CPU)"
                        : "Chưa cài đặt"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary">
                    {runtimeStatus.services.ocr.available
                      ? "Hỗ trợ trích xuất phụ đề trực tiếp từ khung hình"
                      : "Cài thêm gói bổ trợ ocr để bật đọc chữ trên hình"}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    Tách âm thanh 3 lớp
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.services.sep3.available
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : runtimeStatus.services.sep3.configured
                            ? "bg-red-50 border-red-200 text-red-800"
                            : "bg-canvas border-subtle text-secondary"
                      }`}
                    >
                      {runtimeStatus.services.sep3.available
                        ? runtimeStatus.services.sep3.cuda
                          ? "Đang chạy (GPU)"
                          : "Đang chạy (CPU)"
                        : runtimeStatus.services.sep3.configured
                          ? "Chưa phản hồi"
                          : "Chưa cấu hình"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary">
                    {runtimeStatus.services.sep3.available
                      ? "Tách riêng Thoại, Nhạc nền và Hiệu ứng"
                      : "Tự động dùng chế độ nhanh 2 lớp khi dịch vụ 3 lớp chưa chạy"}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    Giọng đọc OmniVoice
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.services.omnivoice.available
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : runtimeStatus.services.omnivoice.configured
                            ? "bg-red-50 border-red-200 text-red-800"
                            : "bg-canvas border-subtle text-secondary"
                      }`}
                    >
                      {runtimeStatus.services.omnivoice.available
                        ? "Sẵn sàng"
                        : runtimeStatus.services.omnivoice.configured
                          ? "Chưa phản hồi"
                          : "Chưa cài đặt"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary">
                    Chế độ: {runtimeStatus.services.omnivoice.mode}
                    {runtimeStatus.services.omnivoice.device
                      ? ` (${runtimeStatus.services.omnivoice.device})`
                      : ""}
                  </td>
                </tr>

                <tr>
                  <td className="px-3 py-2 font-semibold text-primary">
                    Bộ font phụ đề đa ngôn ngữ
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                        runtimeStatus.fonts.total > 0 &&
                        runtimeStatus.fonts.installed === runtimeStatus.fonts.total
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-amber-50 border-amber-200 text-amber-800"
                      }`}
                    >
                      {runtimeStatus.fonts.installed}/{runtimeStatus.fonts.total} bộ font
                    </span>
                  </td>
                  <td className="px-3 py-2 text-secondary">
                    {runtimeStatus.fonts.missingFamilies.length === 0
                      ? "Đủ bộ font cho tất cả thị trường"
                      : `Thiếu: ${runtimeStatus.fonts.missingFamilies.join(", ")}`}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      )}

      {report && (
        <>
          {/* Disk Summary Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1">
              <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                Ổ đĩa hệ thống
              </p>
              <p className="text-sm font-mono font-bold text-primary">
                Còn trống {formatBytes(report.disk.freeBytes)}
              </p>
              <p className="text-[11px] text-secondary">
                Đã dùng {formatBytes(report.disk.usedBytes)} /{" "}
                {formatBytes(report.disk.totalBytes)} ({usedPct}%)
              </p>
            </div>

            <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1">
              <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                Dữ liệu trung gian có thể tạo lại
              </p>
              <p className="text-sm font-mono font-bold text-primary">
                {formatBytes(report.intermediateBytes)}
              </p>
              <p className="text-[11px] text-secondary">
                Bảo vệ tuyệt đối video thành phẩm &amp; file mới sửa dưới 1 giờ
              </p>
            </div>

            <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1">
              <p className="text-[10px] font-bold uppercase tracking-wider text-muted">
                Thùng rác
              </p>
              <p className="text-sm font-mono font-bold text-primary">
                {formatBytes(report.trash.bytes)} ({report.trash.entries} mục)
              </p>
              <button
                type="button"
                onClick={() => void loadAll()}
                disabled={isLoading}
                className="text-[11px] font-semibold text-accent hover:underline"
              >
                {isLoading ? "Đang quét..." : "Quét lại dung lượng"}
              </button>
            </div>
          </div>

          {/* Categories & Manual Cleanup */}
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-bold text-primary">
                Dọn dẹp dữ liệu trung gian theo nhóm
              </p>
              <button
                type="button"
                disabled={isClearingCache || isRunningCleanup}
                onClick={() => setIsConfirmingCache(true)}
                className="px-3.5 py-1.5 rounded-xl border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary transition-colors disabled:opacity-50"
              >
                {isClearingCache ? "Đang dọn cache..." : "Dọn cache"}
              </button>
            </div>
            <div className="overflow-x-auto border border-subtle rounded-xl bg-surface">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-canvas border-b border-subtle text-secondary">
                    <th className="px-3 py-2 w-10">Chọn</th>
                    <th className="px-3 py-2 font-semibold">Nhóm dữ liệu</th>
                    <th className="px-3 py-2 font-semibold text-right">Số mục</th>
                    <th className="px-3 py-2 font-semibold text-right">Tổng dung lượng</th>
                    <th className="px-3 py-2 font-semibold text-right">Có thể dọn</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-subtle">
                  {report.categories.map((cat) => (
                    <tr key={cat.id}>
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          aria-label={`Chọn dọn ${cat.label}`}
                          checked={selectedCategories.includes(cat.id)}
                          onChange={() => toggleCategory(cat.id)}
                          className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                        />
                      </td>
                      <td className="px-3 py-2 font-semibold text-primary">
                        {cat.label}
                      </td>
                      <td className="px-3 py-2 text-right font-mono text-secondary">
                        {cat.items}
                      </td>
                      <td className="px-3 py-2 text-right font-mono text-primary">
                        {formatBytes(cat.bytes)}
                      </td>
                      <td className="px-3 py-2 text-right font-mono text-emerald-700 font-semibold">
                        {formatBytes(cat.reclaimableBytes)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-4 text-xs text-secondary">
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={useTrash}
                    onChange={(e) => setUseTrash(e.target.checked)}
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>Chuyển vào thùng rác (có thể khôi phục)</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={ignoreAge}
                    onChange={(e) => setIgnoreAge(e.target.checked)}
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>Bỏ qua giới hạn tuổi lưu trữ</span>
                </label>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={isRunningCleanup}
                  onClick={() => void handleCleanup(true)}
                  className="px-3 py-1.5 rounded-xl border border-subtle bg-surface hover:bg-canvas text-xs font-semibold text-primary transition-colors disabled:opacity-50"
                >
                  Xem trước (Dry-run)
                </button>
                <button
                  type="button"
                  disabled={isRunningCleanup}
                  onClick={() => void handleCleanup(false)}
                  className="px-3.5 py-1.5 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  {isRunningCleanup ? "Đang dọn..." : "Dọn dẹp ngay"}
                </button>
              </div>
            </div>

            {lastCleanupResult && (
              <div
                role="status"
                className="p-2.5 rounded-xl bg-surface border border-subtle text-xs text-secondary"
              >
                <span className="font-semibold text-primary">
                  {lastCleanupResult.dryRun
                    ? "Kết quả xem trước: "
                    : "Kết quả dọn dẹp: "}
                </span>
                {lastCleanupResult.items} mục ({formatBytes(lastCleanupResult.bytes)}
                )
                {!lastCleanupResult.dryRun && (
                  <>
                    {" "}
                    · Chuyển thùng rác: {lastCleanupResult.trashed} · Xóa trực
                    tiếp: {lastCleanupResult.deleted}
                  </>
                )}
              </div>
            )}
          </div>

          {/* Auto-Cleanup Policy */}
          {policyDraft && (
            <form
              onSubmit={handleSavePolicy}
              className="p-3.5 rounded-xl bg-surface border border-subtle space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-bold text-primary">
                  Chính sách dọn dẹp tự động
                </p>
                <label className="inline-flex items-center gap-2 text-xs font-semibold text-primary cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={policyDraft.enabled}
                    onChange={(e) =>
                      setPolicyDraft({
                        ...policyDraft,
                        enabled: e.target.checked,
                      })
                    }
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>Bật dọn dẹp tự động định kỳ</span>
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <label className="space-y-1">
                  <span className="block font-semibold text-secondary">
                    Giữ file trung gian (giờ)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={8760}
                    value={policyDraft.retentionHours}
                    onChange={(e) =>
                      setPolicyDraft({
                        ...policyDraft,
                        retentionHours: Math.max(1, Number(e.target.value) || 72),
                      })
                    }
                    className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
                  />
                </label>

                <label className="space-y-1">
                  <span className="block font-semibold text-secondary">
                    Giữ thùng rác trước khi xóa hẳn (giờ)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={8760}
                    value={policyDraft.trashRetentionHours}
                    onChange={(e) =>
                      setPolicyDraft({
                        ...policyDraft,
                        trashRetentionHours: Math.max(
                          1,
                          Number(e.target.value) || 168
                        ),
                      })
                    }
                    className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
                  />
                </label>

                <label className="space-y-1">
                  <span className="block font-semibold text-secondary">
                    Ngưỡng tổng trung gian tối đa (GB)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={5000}
                    value={policyDraft.maxIntermediateGb}
                    onChange={(e) =>
                      setPolicyDraft({
                        ...policyDraft,
                        maxIntermediateGb: Math.max(
                          1,
                          Number(e.target.value) || 50
                        ),
                      })
                    }
                    className="w-full px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-primary"
                  />
                </label>
              </div>

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={isSavingPolicy}
                  className="px-3.5 py-1.5 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  {isSavingPolicy ? "Đang lưu..." : "Lưu chính sách"}
                </button>
              </div>
            </form>
          )}

          {/* Trash Table */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-bold text-primary">
                Thùng rác ({trashEntries.length} mục)
              </p>
              {trashEntries.length > 0 && (
                <button
                  type="button"
                  disabled={isPurgingTrash}
                  onClick={() => void handlePurgeAllTrash()}
                  className="px-3 py-1 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-xs font-semibold text-red-700 transition-colors disabled:opacity-50"
                >
                  {isPurgingTrash ? "Đang dọn..." : "Dọn sạch thùng rác"}
                </button>
              )}
            </div>

            {trashEntries.length === 0 ? (
              <p className="text-xs text-secondary py-2">
                Thùng rác hiện đang trống.
              </p>
            ) : (
              <div className="overflow-x-auto border border-subtle rounded-xl bg-surface">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-canvas border-b border-subtle text-secondary">
                      <th className="px-3 py-2 font-semibold">Mục</th>
                      <th className="px-3 py-2 font-semibold">Nhóm</th>
                      <th className="px-3 py-2 font-semibold text-right">Dung lượng</th>
                      <th className="px-3 py-2 font-semibold text-right">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle">
                    {trashEntries.map((entry) => {
                      const isBusy = busyTrashId === entry.id;
                      return (
                        <tr key={entry.id}>
                          <td
                            className="px-3 py-2 font-mono text-primary max-w-[260px] truncate"
                            title={entry.originalPath}
                          >
                            {entry.label}
                          </td>
                          <td className="px-3 py-2 text-secondary">
                            {entry.category}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-primary">
                            {formatBytes(entry.sizeBytes)}
                          </td>
                          <td className="px-3 py-2 text-right whitespace-nowrap space-x-2">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleRestoreTrash(entry)}
                              className="text-accent hover:underline font-semibold"
                            >
                              Khôi phục
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleDeleteTrash(entry)}
                              className="text-red-600 hover:underline font-semibold"
                            >
                              Xóa hẳn
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
      <ConfirmModal
        isOpen={isConfirmingCache}
        title="Dọn cache"
        description="Xóa file tạm và bộ nhớ đệm? Video, phụ đề, giọng đọc và nhạc đã tách vẫn giữ nguyên."
        confirmLabel="Dọn cache"
        onConfirm={() => void handleClearCache()}
        onCancel={() => setIsConfirmingCache(false)}
      />
    </div>
  );
}
