export const DEFAULT_LIST_PAGE_SIZE = 20;

interface PaginationBarProps {
  page: number;
  pageSize?: number;
  totalItems: number;
  itemLabel?: string;
  onPageChange: (nextPage: number) => void;
}

export function PaginationBar({
  page,
  pageSize = DEFAULT_LIST_PAGE_SIZE,
  totalItems,
  itemLabel = "mục",
  onPageChange,
}: PaginationBarProps) {
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const startItem = totalItems === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const endItem = Math.min(totalItems, safePage * pageSize);

  return (
    <div className="px-4 sm:px-5 py-2.5 border-t border-subtle bg-canvas/50 flex flex-wrap items-center justify-between gap-2 text-xs text-secondary">
      <span>
        {totalItems === 0
          ? `0 ${itemLabel}`
          : `Hiển thị ${startItem}–${endItem} / ${totalItems} ${itemLabel}`}
      </span>
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
          className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer disabled:cursor-not-allowed"
        >
          Trước
        </button>
        <span className="px-2 font-mono text-primary">
          {safePage} / {totalPages}
        </span>
        <button
          type="button"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
          className="px-2.5 py-1 rounded-md bg-surface border border-subtle disabled:opacity-45 hover:bg-canvas text-primary font-medium cursor-pointer disabled:cursor-not-allowed"
        >
          Sau
        </button>
      </div>
    </div>
  );
}
