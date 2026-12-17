import React from "react";
import type { CueFilterId } from "./narrationModel.ts";

interface NarrationCueToolbarProps {
  filterTabs: Array<{ id: CueFilterId; label: string }>;
  cueFilter: CueFilterId;
  setCueFilter: React.Dispatch<React.SetStateAction<CueFilterId>>;
  searchQuery: string;
  setSearchQuery: React.Dispatch<React.SetStateAction<string>>;
  setPage: React.Dispatch<React.SetStateAction<number>>;
}

export function NarrationCueToolbar({
  filterTabs,
  cueFilter,
  setCueFilter,
  searchQuery,
  setSearchQuery,
  setPage,
}: NarrationCueToolbarProps) {
  return (
    <div className="px-5 py-2.5 border-b border-subtle flex flex-wrap items-center justify-between gap-2.5 bg-surface shrink-0">
      <div className="flex flex-wrap items-center gap-1.5">
        {filterTabs.map((tab) => {
          const active = cueFilter === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setCueFilter(tab.id);
                setPage(1);
              }}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                active
                  ? "bg-accent text-white"
                  : "bg-canvas text-secondary hover:text-primary border border-subtle"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      <input
        type="search"
        aria-label="Tìm trong lời gốc hoặc lời dịch"
        value={searchQuery}
        onChange={(e) => {
          setSearchQuery(e.target.value);
          setPage(1);
        }}
        placeholder="Tìm lời gốc hoặc lời đọc..."
        className="w-full sm:w-60 px-3 py-1.5 rounded-lg bg-canvas border border-subtle focus:border-accent focus:outline-none text-xs text-primary placeholder:text-muted"
      />
    </div>
  );
}
