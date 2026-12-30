import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  createGlossaryTerm,
  deleteGlossaryTerm,
  listGlossaryTerms,
  MarketHttpError,
  updateGlossaryTerm,
} from "../../../services/marketApi.ts";
import type { GlossaryTerm, Market } from "../../../types/market.ts";

interface GlossaryManagerPanelProps {
  getAccessToken: () => Promise<string | null>;
  markets: Market[];
  isAdmin: boolean;
}

export function GlossaryManagerPanel({
  getAccessToken,
  markets,
  isAdmin,
}: GlossaryManagerPanelProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [loadedTerms, setTerms] = useState<GlossaryTerm[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Filters
  const [scopeFilter, setScopeFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");

  // Create / Edit form
  const [editingId, setEditingId] = useState<string | null>(null);
  const [sourceTerm, setSourceTerm] = useState("");
  const [targetTerm, setTargetTerm] = useState("");
  const [marketId, setMarketId] = useState<string>("");
  const [note, setNote] = useState("");
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const marketMap = useMemo(
    () => new Map(markets.map((m) => [m.id, m])),
    [markets]
  );
  // Terms of a market that is not listed on this page are left out with it.
  const terms = useMemo(
    () => loadedTerms.filter((t) => t.marketId === null || marketMap.has(t.marketId)),
    [loadedTerms, marketMap]
  );

  const loadTerms = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      const rows = await listGlossaryTerms(token, { scope: "all" });
      setTerms(rows);
    } catch (err) {
      setError(
        err instanceof MarketHttpError
          ? err.detail
          : "Không thể tải bảng thuật ngữ dịch thuật."
      );
    } finally {
      setIsLoading(false);
    }
  }, [getAccessToken]);

  useEffect(() => {
    if (isOpen) {
      void loadTerms();
    }
  }, [isOpen, loadTerms]);

  const filteredTerms = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return terms.filter((t) => {
      if (scopeFilter === "global" && t.marketId !== null) return false;
      if (
        scopeFilter !== "all" &&
        scopeFilter !== "global" &&
        t.marketId !== scopeFilter
      ) {
        return false;
      }
      if (!q) return true;
      return (
        t.sourceTerm.toLowerCase().includes(q) ||
        t.targetTerm.toLowerCase().includes(q) ||
        t.note.toLowerCase().includes(q)
      );
    });
  }, [terms, scopeFilter, searchQuery]);

  const resetForm = () => {
    setEditingId(null);
    setSourceTerm("");
    setTargetTerm("");
    setMarketId("");
    setNote("");
    setCaseSensitive(false);
  };

  const handleEdit = (term: GlossaryTerm) => {
    setEditingId(term.id);
    setSourceTerm(term.sourceTerm);
    setTargetTerm(term.targetTerm);
    setMarketId(term.marketId ?? "");
    setNote(term.note);
    setCaseSensitive(term.caseSensitive);
    setError("");
    setNotice("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const src = sourceTerm.trim();
    const dst = targetTerm.trim();
    if (!src || !dst) {
      setError("Vui lòng nhập đầy đủ từ gốc và bản dịch bắt buộc.");
      return;
    }
    setIsSubmitting(true);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) {
        setError("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
        return;
      }
      if (editingId) {
        const updated = await updateGlossaryTerm(token, editingId, {
          marketId: marketId || null,
          sourceTerm: src,
          targetTerm: dst,
          note: note.trim(),
          caseSensitive,
        });
        setTerms((prev) =>
          prev.map((item) => (item.id === updated.id ? updated : item))
        );
        setNotice(`Đã cập nhật thuật ngữ "${updated.sourceTerm}".`);
      } else {
        const created = await createGlossaryTerm(token, {
          marketId: marketId || null,
          sourceTerm: src,
          targetTerm: dst,
          note: note.trim(),
          caseSensitive,
          isActive: true,
        });
        setTerms((prev) => [created, ...prev]);
        setNotice(`Đã thêm thuật ngữ "${created.sourceTerm}".`);
      }
      resetForm();
    } catch (err) {
      setError(
        err instanceof MarketHttpError
          ? err.detail
          : "Không thể lưu thuật ngữ."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleToggleActive = async (term: GlossaryTerm) => {
    setBusyId(term.id);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      const updated = await updateGlossaryTerm(token, term.id, {
        isActive: !term.isActive,
      });
      setTerms((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
    } catch (err) {
      setError(
        err instanceof MarketHttpError
          ? err.detail
          : "Không thể cập nhật trạng thái thuật ngữ."
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (term: GlossaryTerm) => {
    setBusyId(term.id);
    setError("");
    setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) return;
      await deleteGlossaryTerm(token, term.id);
      setTerms((prev) => prev.filter((item) => item.id !== term.id));
      if (editingId === term.id) resetForm();
      setNotice(`Đã xóa thuật ngữ "${term.sourceTerm}".`);
    } catch (err) {
      setError(
        err instanceof MarketHttpError
          ? err.detail
          : "Không thể xóa thuật ngữ."
      );
    } finally {
      setBusyId(null);
    }
  };

  const activeCount = useMemo(
    () => terms.filter((t) => t.isActive).length,
    [terms]
  );

  return (
    <section className="bg-surface border border-subtle rounded-2xl p-4 sm:p-5 shadow-card space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2">
            <h3 className="text-sm sm:text-base font-bold text-primary">
              Bảng thuật ngữ dịch thuật (Glossary)
            </h3>
            {isOpen && (
              <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-canvas border border-subtle text-secondary">
                {activeCount}/{terms.length} đang bật
              </span>
            )}
          </div>
          <p className="text-xs text-secondary">
            Cố định tên nhân vật, địa danh hoặc thuật ngữ chuyên biệt để đồng
            nhất xuyên suốt các tập phim. Quy tắc riêng theo thị trường sẽ ưu
            tiên ghi đè quy tắc toàn cục.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setIsOpen((prev) => !prev)}
          className="px-3.5 py-2 rounded-xl border border-subtle bg-canvas hover:bg-surface text-xs font-semibold text-primary transition-colors self-start sm:self-auto shrink-0"
        >
          {isOpen
            ? "Thu gọn bảng thuật ngữ"
            : isAdmin
              ? "Quản lý bảng thuật ngữ"
              : "Xem bảng thuật ngữ"}
        </button>
      </div>

      {isOpen && (
        <div className="space-y-4 pt-3 border-t border-subtle">
          {notice && (
            <div
              role="status"
              className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs font-medium flex items-center justify-between gap-2"
            >
              <span>{notice}</span>
              <button
                type="button"
                onClick={() => setNotice("")}
                className="font-semibold hover:underline shrink-0"
              >
                Đóng
              </button>
            </div>
          )}
          {error && (
            <div
              role="alert"
              className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium"
            >
              {error}
            </div>
          )}

          {/* Create / Edit form */}
          {isAdmin && (
            <form
              onSubmit={handleSubmit}
              className="p-3.5 rounded-xl bg-canvas border border-subtle space-y-3"
            >
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-bold text-primary">
                  {editingId ? "Chỉnh sửa thuật ngữ" : "Thêm thuật ngữ mới"}
                </p>
                {editingId && (
                  <button
                    type="button"
                    onClick={resetForm}
                    className="text-xs font-semibold text-secondary hover:text-primary"
                  >
                    Hủy chỉnh sửa
                  </button>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="space-y-1">
                  <label
                    htmlFor="glossary-source-term"
                    className="block text-[11px] font-semibold text-secondary"
                  >
                    Từ gốc (trong SRT gốc)
                  </label>
                  <input
                    id="glossary-source-term"
                    type="text"
                    maxLength={160}
                    value={sourceTerm}
                    onChange={(e) => setSourceTerm(e.target.value)}
                    placeholder="VD: 萧炎 hoặc Tiểu Viêm"
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  />
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="glossary-target-term"
                    className="block text-[11px] font-semibold text-secondary"
                  >
                    Bản dịch bắt buộc
                  </label>
                  <input
                    id="glossary-target-term"
                    type="text"
                    maxLength={240}
                    value={targetTerm}
                    onChange={(e) => setTargetTerm(e.target.value)}
                    placeholder="VD: Tiêu Viêm"
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  />
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="glossary-scope-select"
                    className="block text-[11px] font-semibold text-secondary"
                  >
                    Phạm vi áp dụng
                  </label>
                  <select
                    id="glossary-scope-select"
                    value={marketId}
                    onChange={(e) => setMarketId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  >
                    <option value="">Toàn cục (mọi thị trường)</option>
                    {markets.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.code} — {m.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="glossary-note"
                    className="block text-[11px] font-semibold text-secondary"
                  >
                    Ghi chú ngữ cảnh (tùy chọn)
                  </label>
                  <input
                    id="glossary-note"
                    type="text"
                    maxLength={300}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="VD: Tên nam chính, xưng hô huynh"
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-xs text-secondary cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={caseSensitive}
                    onChange={(e) => setCaseSensitive(e.target.checked)}
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>Phân biệt chữ hoa / chữ thường</span>
                </label>

                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors disabled:opacity-60"
                >
                  {isSubmitting
                    ? "Đang lưu..."
                    : editingId
                      ? "Cập nhật thuật ngữ"
                      : "Thêm thuật ngữ"}
                </button>
              </div>
            </form>
          )}

          {/* Filter & Search */}
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="Lọc phạm vi bảng thuật ngữ"
              value={scopeFilter}
              onChange={(e) => setScopeFilter(e.target.value)}
              className="px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-xs font-semibold text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            >
              <option value="all">Tất cả phạm vi ({terms.length})</option>
              <option value="global">Chỉ toàn cục</option>
              {markets.map((m) => (
                <option key={m.id} value={m.id}>
                  Thị trường {m.code} — {m.name}
                </option>
              ))}
            </select>

            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Tìm từ gốc, bản dịch hoặc ghi chú..."
              className="flex-1 min-w-[200px] px-3 py-1.5 rounded-xl bg-canvas border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            />

            <button
              type="button"
              onClick={() => void loadTerms()}
              disabled={isLoading}
              className="px-3 py-1.5 rounded-xl border border-subtle bg-canvas hover:bg-surface text-xs font-semibold text-secondary hover:text-primary transition-colors disabled:opacity-60"
            >
              {isLoading ? "Đang tải..." : "Làm mới"}
            </button>
          </div>

          {/* Terms Table */}
          {isLoading && terms.length === 0 ? (
            <p className="text-xs text-secondary py-4 text-center">
              Đang tải danh sách thuật ngữ...
            </p>
          ) : filteredTerms.length === 0 ? (
            <p className="text-xs text-secondary py-4 text-center">
              Chưa có thuật ngữ nào phù hợp bộ lọc hiện tại.
            </p>
          ) : (
            <div className="overflow-x-auto border border-subtle rounded-xl">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-canvas border-b border-subtle text-secondary">
                    <th className="px-3 py-2 font-semibold">Từ gốc</th>
                    <th className="px-3 py-2 font-semibold">Bản dịch bắt buộc</th>
                    <th className="px-3 py-2 font-semibold">Phạm vi</th>
                    <th className="px-3 py-2 font-semibold">Ghi chú</th>
                    <th className="px-3 py-2 font-semibold text-center">Trạng thái</th>
                    {isAdmin && (
                      <th className="px-3 py-2 font-semibold text-right">Thao tác</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-subtle">
                  {filteredTerms.map((term) => {
                    const market = term.marketId
                      ? marketMap.get(term.marketId)
                      : null;
                    const isBusy = busyId === term.id;
                    return (
                      <tr
                        key={term.id}
                        className={term.isActive ? "" : "opacity-60"}
                      >
                        <td className="px-3 py-2 font-mono font-semibold text-primary">
                          {term.sourceTerm}
                          {term.caseSensitive && (
                            <span
                              className="ml-1.5 px-1.5 py-0.5 rounded bg-canvas border border-subtle text-[10px] font-sans text-secondary"
                              title="Phân biệt chữ hoa/thường"
                            >
                              Aa
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 font-semibold text-primary">
                          {term.targetTerm}
                        </td>
                        <td className="px-3 py-2 text-secondary">
                          {market ? `${market.code} (${market.name})` : "Toàn cục"}
                        </td>
                        <td
                          className={`px-3 py-2 text-secondary max-w-[220px] ${
                            isAdmin ? "truncate" : "break-words"
                          }`}
                        >
                          {term.note || "—"}
                        </td>
                        <td className="px-3 py-2 text-center">
                          {isAdmin ? (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleToggleActive(term)}
                              className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border transition-colors ${
                                term.isActive
                                  ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                                  : "bg-canvas border-subtle text-secondary"
                              }`}
                            >
                              {term.isActive ? "Đang bật" : "Đang tắt"}
                            </button>
                          ) : term.isActive ? (
                            "Đang bật"
                          ) : (
                            "Đang tắt"
                          )}
                        </td>
                        {isAdmin && (
                          <td className="px-3 py-2 text-right whitespace-nowrap space-x-2">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleEdit(term)}
                              className="text-accent hover:underline font-semibold disabled:opacity-50"
                            >
                              Sửa
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleDelete(term)}
                              className="text-red-600 hover:underline font-semibold disabled:opacity-50"
                            >
                              Xóa
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
