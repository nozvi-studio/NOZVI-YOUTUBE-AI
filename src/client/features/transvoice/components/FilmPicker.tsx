import { useState } from "react";
import type { Film } from "../../../types/transvoice.ts";

const NEW_FILM = "new";

export interface FilmControls {
  films: Film[];
  /** Returns null when it failed; the reason is already shown. */
  onCreate: (name: string) => Promise<Film | null>;
  onOpenCharacters: (filmId: string, marketIds: string[], marketId?: string) => void;
}

interface FilmPickerProps {
  filmId: string | null;
  controls: FilmControls;
  /** Markets whose character tables can be opened from here. */
  marketIds?: string[];
  disabled?: boolean;
  onChange: (filmId: string | null) => void;
}

export function FilmPicker({ filmId, controls, marketIds = [], disabled = false, onChange }: FilmPickerProps) {
  const [newName, setNewName] = useState<string | null>(null);
  const [isCreating, setIsCreating] = useState(false);

  const create = async () => {
    const name = (newName ?? "").trim();
    if (!name || isCreating) return;
    setIsCreating(true);
    const film = await controls.onCreate(name);
    setIsCreating(false);
    if (film) {
      setNewName(null);
      onChange(film.id);
    }
  };

  if (newName !== null) {
    return (
      <div className="flex items-center gap-1">
        <input
          autoFocus
          type="text"
          aria-label="Tên bộ phim mới"
          placeholder="Tên bộ phim"
          maxLength={120}
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void create();
            if (e.key === "Escape") setNewName(null);
          }}
          className="flex-1 min-w-0 h-7 px-2 rounded-lg bg-canvas border border-accent text-[11px] text-primary focus:outline-none"
        />
        <button
          type="button"
          disabled={!newName.trim() || isCreating}
          onClick={() => void create()}
          className="text-[11px] font-semibold text-accent hover:underline disabled:opacity-50 cursor-pointer"
        >
          Thêm
        </button>
        <button
          type="button"
          onClick={() => setNewName(null)}
          className="text-[11px] text-secondary hover:underline cursor-pointer"
        >
          Hủy
        </button>
      </div>
    );
  }

  const isListed = controls.films.some((film) => film.id === filmId);
  return (
    <div className="flex items-center gap-1.5">
      <select
        aria-label="Bộ phim"
        value={filmId ?? ""}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value === NEW_FILM) setNewName("");
          else onChange(e.target.value || null);
        }}
        className="flex-1 min-w-0 h-7 px-1.5 rounded-lg bg-canvas border border-subtle text-[11px] text-primary disabled:opacity-50"
      >
        <option value="">Không theo bộ phim</option>
        {filmId && !isListed && <option value={filmId}>Đang tải tên...</option>}
        {controls.films.map((film) => (
          <option key={film.id} value={film.id}>
            {film.name}
          </option>
        ))}
        <option value={NEW_FILM}>Thêm bộ phim...</option>
      </select>
      {filmId && marketIds.length > 0 && (
        <button
          type="button"
          onClick={() => controls.onOpenCharacters(filmId, marketIds)}
          className="shrink-0 text-[11px] font-semibold text-accent hover:underline cursor-pointer"
        >
          Nhân vật
        </button>
      )}
    </div>
  );
}
