import type { CharacterRow, CharacterTable, Film } from "../types/transvoice.ts";
import {
  ApiHttpError,
  buildAuthorizedHeaders,
  parseErrorDetail,
  requestAuthorizedJson,
} from "./httpClient.ts";

const FILMS = "/api/v1/films";
const MAX_ROWS = 300;
const MAX_NAME_LENGTH = 120;
const MAX_ADDRESS_LENGTH = 300;

function tablePath(filmId: string, marketId: string): string {
  return `${FILMS}/${encodeURIComponent(filmId)}/characters/${encodeURIComponent(marketId)}`;
}

export const filmApi = {
  list: (token: string) =>
    requestAuthorizedJson<Film[]>(FILMS, token, {}, "Không thể tải danh sách bộ phim."),

  create: (token: string, name: string) =>
    requestAuthorizedJson<Film>(
      FILMS,
      token,
      { method: "POST", body: JSON.stringify({ name }) },
      "Không thể thêm bộ phim. Tên dài tối đa 120 ký tự."
    ),

  rename: (token: string, filmId: string, name: string) =>
    requestAuthorizedJson<Film>(
      `${FILMS}/${encodeURIComponent(filmId)}`,
      token,
      { method: "PATCH", body: JSON.stringify({ name }) },
      "Không thể đổi tên bộ phim. Tên dài tối đa 120 ký tự."
    ),

  getTable: (token: string, filmId: string, marketId: string) =>
    requestAuthorizedJson<CharacterTable>(
      tablePath(filmId, marketId),
      token,
      {},
      "Không thể tải bảng nhân vật."
    ),

  saveTable: (
    token: string,
    filmId: string,
    marketId: string,
    payload: { version: number; rows: CharacterRow[]; approve: boolean }
  ) =>
    requestAuthorizedJson<CharacterTable>(
      tablePath(filmId, marketId),
      token,
      { method: "PUT", body: JSON.stringify(payload) },
      "Không thể lưu bảng nhân vật."
    ),

  async readFile(token: string, filmId: string, marketId: string, file: File): Promise<CharacterRow[]> {
    const form = new FormData();
    form.append("file", file);
    const response = await fetch(`${tablePath(filmId, marketId)}/import`, {
      method: "POST",
      headers: buildAuthorizedHeaders(token),
      body: form,
    });
    if (!response.ok) {
      throw new ApiHttpError(
        response.status,
        await parseErrorDetail(response, "Không thể đọc file này.")
      );
    }
    return ((await response.json()) as { rows: CharacterRow[] }).rows;
  },
};

const keyOf = (row: CharacterRow) => row.source.trim().toLowerCase();

/** The file wins for a name that is already in the table. Rows it does not have stay. */
export function mergeImported(rows: CharacterRow[], imported: CharacterRow[]): CharacterRow[] {
  const merged = new Map(rows.map((row) => [keyOf(row), row]));
  for (const row of imported) merged.set(keyOf(row), row);
  return [...merged.values()];
}

/**
 * The table changed on the server while it was edited here: keep every edit, and add only
 * the names that were not there when it was loaded. A name in `loaded` that is missing from
 * `edited` was removed on purpose.
 */
export function mergeNewer(
  edited: CharacterRow[],
  loaded: CharacterRow[],
  server: CharacterRow[]
): CharacterRow[] {
  const known = new Set([...loaded, ...edited].map(keyOf));
  return [...edited, ...server.filter((row) => !known.has(keyOf(row)))];
}

/** Why the table cannot be saved yet, or null. */
export function tableProblem(rows: CharacterRow[]): string | null {
  if (rows.length > MAX_ROWS) return `Mỗi bảng có tối đa ${MAX_ROWS} dòng.`;
  const seen = new Set<string>();
  for (const [index, row] of rows.entries()) {
    const source = row.source.trim();
    const target = row.target.trim();
    if (!source) return `Dòng ${index + 1} chưa có tên gốc.`;
    if (!target) return `Dòng ${index + 1} chưa có tên dịch.`;
    if (Math.max(source.length, target.length) > MAX_NAME_LENGTH) {
      return `Tên ở dòng ${index + 1} dài quá ${MAX_NAME_LENGTH} ký tự.`;
    }
    if (row.address.trim().length > MAX_ADDRESS_LENGTH) {
      return `Phần xưng hô ở dòng ${index + 1} dài quá ${MAX_ADDRESS_LENGTH} ký tự.`;
    }
    if (seen.has(keyOf(row))) return `Tên gốc "${source}" có hai dòng.`;
    seen.add(keyOf(row));
  }
  return null;
}
