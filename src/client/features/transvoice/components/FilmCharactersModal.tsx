import { useEffect, useRef, useState } from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  filmApi,
  mergeImported,
  mergeNewer,
  tableProblem,
} from "../../../services/filmApi.ts";
import { ApiHttpError } from "../../../services/httpClient.ts";
import type { Market } from "../../../types/market.ts";
import type { CharacterRow, CharacterTable, Film } from "../../../types/transvoice.ts";
import {
  BADGE_AMBER,
  BTN_DANGER,
  BTN_PRIMARY,
  BTN_SECONDARY,
  FILTER_PILL_ACTIVE,
  FILTER_PILL_INACTIVE,
  TABLE_HEAD_ROW,
} from "../../../components/ui/uiTokens.ts";

const EMPTY_ROW: CharacterRow = {
  source: "",
  target: "",
  gender: "unknown",
  address: "",
  isNew: false,
};
const UNSAVED = "Bảng có thay đổi chưa lưu. Bỏ các thay đổi này?";
const CELL_INPUT =
  "w-full h-8 px-2 rounded-lg bg-canvas border border-subtle text-xs text-primary focus:outline-none focus:ring-2 focus:ring-accent";

interface FilmCharactersModalProps {
  film: Film;
  /** The granted markets of the video, one table each. */
  markets: Market[];
  initialMarketId: string;
  onRenamed: (film: Film) => void;
  onClose: () => void;
}

export function FilmCharactersModal({
  film,
  markets,
  initialMarketId,
  onRenamed,
  onClose,
}: FilmCharactersModalProps) {
  const { getAccessToken, showToast } = useAuth();
  const [marketId, setMarketId] = useState(initialMarketId);
  // As it is on the server; null while it is loaded.
  const [table, setTable] = useState<CharacterTable | null>(null);
  const [rows, setRows] = useState<CharacterRow[]>([]);
  const [error, setError] = useState("");
  const [isBusy, setIsBusy] = useState(false);
  const [newName, setNewName] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const isChanged = table !== null && JSON.stringify(rows) !== JSON.stringify(table.rows);
  const problem = tableProblem(rows);

  /** Runs one request; every failure ends as a message in the window. */
  const run = async (work: (token: string) => Promise<void>) => {
    setIsBusy(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
      await work(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể kết nối. Vui lòng thử lại.");
    } finally {
      setIsBusy(false);
    }
  };

  const show = (next: CharacterTable) => {
    setTable(next);
    setRows(next.rows);
  };

  useEffect(() => {
    let isCurrent = true;
    setTable(null);
    setRows([]);
    void run(async (token) => {
      const loaded = await filmApi.getTable(token, film.id, marketId);
      if (isCurrent) show(loaded);
    });
    return () => {
      isCurrent = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [film.id, marketId]);

  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  const mayDiscard = () => !isChanged || window.confirm(UNSAVED);
  const close = () => {
    if (!isBusy && mayDiscard()) onClose();
  };
  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const edit = (index: number, change: Partial<CharacterRow>) =>
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...change } : row)));

  const save = (approve: boolean) =>
    run(async (token) => {
      if (!table) return;
      try {
        const saved = await filmApi.saveTable(token, film.id, marketId, {
          version: table.version,
          rows,
          approve,
        });
        show(saved);
        if (saved.unsavedFiles.length > 0) {
          setError(
            `Đã lưu bảng nhưng chưa ghi được file ${saved.unsavedFiles.join(", ")}. Hãy đóng file nếu đang mở bằng Excel.`
          );
        }
        showToast(
          approve && saved.waitingCount > 0
            ? `Đã duyệt bảng. ${saved.waitingCount} video đang chờ sẽ được dịch.`
            : "Đã lưu bảng nhân vật.",
          "success"
        );
      } catch (err) {
        if (!(err instanceof ApiHttpError) || err.status !== 409) throw err;
        const server = await filmApi.getTable(token, film.id, marketId);
        setRows(mergeNewer(rows, table.rows, server.rows));
        setTable(server);
        setError(
          "Bảng vừa có thay đổi từ nơi khác. Các sửa đổi của bạn vẫn còn, hãy xem lại rồi lưu."
        );
      }
    });

  const importFile = (file: File) =>
    run(async (token) => {
      const imported = await filmApi.readFile(token, film.id, marketId, file);
      setRows((prev) => mergeImported(prev, imported));
    });

  const rename = () =>
    run(async (token) => {
      const name = (newName ?? "").trim();
      if (name && name !== film.name) onRenamed(await filmApi.rename(token, film.id, name));
      setNewName(null);
    });

  const isLocked = isBusy || table === null;
  const isWaiting = table?.status === "review";

  return (
    <div
      className="fixed inset-0 z-50 !m-0 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="film-characters-title"
      onClick={close}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="w-full max-w-5xl max-h-[90vh] flex flex-col gap-4 bg-surface rounded-2xl border border-subtle shadow-card p-6 focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h3
              id="film-characters-title"
              className="text-base sm:text-lg font-bold text-primary tracking-tight font-serif"
            >
              Bảng nhân vật
            </h3>
            {newName === null ? (
              <p className="text-xs sm:text-sm text-secondary break-words">
                {film.name}{" "}
                <button
                  type="button"
                  onClick={() => setNewName(film.name)}
                  className="text-xs font-semibold text-accent hover:underline cursor-pointer"
                >
                  Đổi tên
                </button>
              </p>
            ) : (
              <div className="flex items-center gap-1.5 mt-1">
                <input
                  autoFocus
                  type="text"
                  aria-label="Tên bộ phim"
                  maxLength={120}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void rename();
                    if (e.key === "Escape") {
                      e.stopPropagation();
                      e.nativeEvent.stopImmediatePropagation();
                      setNewName(null);
                    }
                  }}
                  className={CELL_INPUT}
                />
                <button
                  type="button"
                  disabled={isBusy || !newName.trim()}
                  onClick={() => void rename()}
                  className={BTN_PRIMARY}
                >
                  Lưu tên
                </button>
                <button type="button" onClick={() => setNewName(null)} className={BTN_SECONDARY}>
                  Hủy
                </button>
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {markets.map((market) => (
              <button
                key={market.id}
                type="button"
                aria-pressed={market.id === marketId}
                disabled={isBusy}
                onClick={() => {
                  if (market.id !== marketId && mayDiscard()) setMarketId(market.id);
                }}
                className={market.id === marketId ? FILTER_PILL_ACTIVE : FILTER_PILL_INACTIVE}
              >
                [{market.code}] {market.name}
              </button>
            ))}
          </div>
        </div>

        {isWaiting && table.waitingCount > 0 && (
          <p className="text-xs sm:text-sm text-amber-800">
            {table.waitingCount} video đang chờ bạn duyệt bảng này.
          </p>
        )}

        <fieldset
          disabled={isBusy}
          className="flex-1 min-h-0 min-w-0 overflow-auto border border-subtle rounded-xl"
        >
          <table className="w-full min-w-[720px] table-fixed text-left border-collapse">
            <colgroup>
              <col className="w-[22%]" />
              <col className="w-[24%]" />
              <col className="w-[14%]" />
              <col />
              <col className="w-[84px]" />
            </colgroup>
            <thead className="sticky top-0 z-10 bg-surface">
              <tr className={TABLE_HEAD_ROW}>
                {["Tên gốc", "Tên dịch", "Giới tính", "Xưng hô", ""].map((title) => (
                  <th key={title} scope="col" className="py-2 px-2 font-semibold">
                    {title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-subtle text-xs">
              {rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-secondary">
                    {table ? "Bảng chưa có nhân vật nào." : isBusy ? "Đang tải bảng..." : ""}
                  </td>
                </tr>
              )}
              {rows.map((row, index) => (
                <tr key={index}>
                  <td className="p-1.5">
                    <div className="flex items-center gap-1.5">
                      <input
                        aria-label={`Tên gốc dòng ${index + 1}`}
                        value={row.source}
                        onChange={(e) => edit(index, { source: e.target.value })}
                        className={CELL_INPUT}
                      />
                      {row.isNew && <span className={BADGE_AMBER}>Mới</span>}
                    </div>
                  </td>
                  <td className="p-1.5">
                    <input
                      aria-label={`Tên dịch dòng ${index + 1}`}
                      value={row.target}
                      onChange={(e) => edit(index, { target: e.target.value })}
                      className={CELL_INPUT}
                    />
                  </td>
                  <td className="p-1.5">
                    <select
                      aria-label={`Giới tính dòng ${index + 1}`}
                      value={row.gender}
                      onChange={(e) =>
                        edit(index, { gender: e.target.value as CharacterRow["gender"] })
                      }
                      className={CELL_INPUT}
                    >
                      <option value="unknown">Chưa rõ</option>
                      <option value="male">Nam</option>
                      <option value="female">Nữ</option>
                    </select>
                  </td>
                  <td className="p-1.5">
                    <input
                      aria-label={`Xưng hô dòng ${index + 1}`}
                      value={row.address}
                      title={row.address}
                      onChange={(e) => edit(index, { address: e.target.value })}
                      className={CELL_INPUT}
                    />
                  </td>
                  <td className="p-1.5 text-right">
                    <button
                      type="button"
                      aria-label={`Xóa dòng ${index + 1}`}
                      onClick={() => setRows((prev) => prev.filter((_, i) => i !== index))}
                      className={BTN_DANGER}
                    >
                      Xóa
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </fieldset>

        {(error || (isChanged && problem)) && (
          <p role="alert" className="text-xs sm:text-sm text-rose-700">
            {error || problem}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex gap-2">
            <button
              type="button"
              disabled={isLocked}
              onClick={() => setRows((prev) => [...prev, EMPTY_ROW])}
              className={BTN_SECONDARY}
            >
              Thêm dòng
            </button>
            <button
              type="button"
              disabled={isLocked}
              onClick={() => fileRef.current?.click()}
              className={BTN_SECONDARY}
            >
              Nhập bảng
            </button>
            <input
              ref={fileRef}
              type="file"
              accept=".csv"
              aria-label="Chọn file bảng nhân vật"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void importFile(file);
              }}
            />
          </div>
          <div className="flex gap-2">
            <button type="button" disabled={isBusy} onClick={close} className={BTN_SECONDARY}>
              Đóng
            </button>
            <button
              type="button"
              disabled={isLocked || problem !== null}
              onClick={() => void save(false)}
              className={isWaiting ? BTN_SECONDARY : BTN_PRIMARY}
            >
              Lưu
            </button>
            {isWaiting && (
              <button
                type="button"
                disabled={isLocked || problem !== null}
                onClick={() => void save(true)}
                className={BTN_PRIMARY}
              >
                {table.waitingCount > 0 ? "Duyệt và dịch" : "Duyệt bảng"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
