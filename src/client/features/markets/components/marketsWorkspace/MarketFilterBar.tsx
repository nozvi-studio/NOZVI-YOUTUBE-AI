import type { MarketsWorkspaceViewModel } from "./types.ts";

type MarketFilterBarProps = Pick<MarketsWorkspaceViewModel, "markets" | "searchQuery" | "setSearchQuery" | "statusFilter" | "setStatusFilter" | "activeCount">;

export function MarketFilterBar({
  markets,
  searchQuery,
  setSearchQuery,
  statusFilter,
  setStatusFilter,
  activeCount,
}: MarketFilterBarProps) {
  return (
    <div className="bg-surface border border-subtle rounded-2xl p-4 shadow-card flex flex-col md:flex-row md:items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setStatusFilter("all")}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
            statusFilter === "all"
              ? "bg-accent text-white"
              : "bg-canvas text-secondary hover:text-primary border border-subtle"
          }`}
        >
          Tất cả ({markets.length})
        </button>
        <button
          type="button"
          onClick={() => setStatusFilter("active")}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
            statusFilter === "active"
              ? "bg-accent text-white"
              : "bg-canvas text-secondary hover:text-primary border border-subtle"
          }`}
        >
          Đang dùng ({activeCount})
        </button>
        <button
          type="button"
          onClick={() => setStatusFilter("inactive")}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
            statusFilter === "inactive"
              ? "bg-accent text-white"
              : "bg-canvas text-secondary hover:text-primary border border-subtle"
          }`}
        >
          Tạm tắt ({markets.length - activeCount})
        </button>
      </div>

      <div className="relative w-full md:w-72">
        <input
          type="search"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Tìm theo mã, tên, ngôn ngữ, giọng đọc..."
          className="w-full px-3.5 py-2 rounded-xl bg-canvas border border-subtle text-xs sm:text-sm text-primary placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-accent"
        />
      </div>
    </div>
  );
}
