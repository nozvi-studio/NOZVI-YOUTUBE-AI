import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { Market } from "../../../types/market.ts";
import {
  clearSelection,
  MARKET_NOT_GRANTED,
  selectableMarkets,
} from "../../../utils/marketAccess.ts";

interface MarketCheckboxGroupProps {
  markets: Market[];
  selectedIds: string[];
  disabled?: boolean;
  onChange: (nextIds: string[]) => void;
  ariaLabel?: string;
}

export function MarketCheckboxGroup({
  markets,
  selectedIds,
  disabled = false,
  onChange,
  ariaLabel = "Chọn các thị trường mục tiêu",
}: MarketCheckboxGroupProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [menuPos, setMenuPos] = useState<{
    top: number;
    left: number;
    width: number;
    openUp: boolean;
  } | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const selectedMarkets = useMemo(
    () => markets.filter((m) => selectedIds.includes(m.id)),
    [markets, selectedIds]
  );

  const listedMarkets = useMemo(
    () => selectableMarkets(markets, selectedIds),
    [markets, selectedIds]
  );

  const filteredMarkets = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return listedMarkets;
    return listedMarkets.filter(
      (m) =>
        m.code.toLowerCase().includes(q) ||
        m.name.toLowerCase().includes(q) ||
        m.targetLanguage.toLowerCase().includes(q)
    );
  }, [listedMarkets, search]);

  useEffect(() => {
    if (!open) return;
    const updatePosition = () => {
      const btn = triggerRef.current;
      if (!btn) return;
      const rect = btn.getBoundingClientRect();
      const menuWidth = Math.max(240, rect.width);
      const estimatedHeight = 290;
      const spaceBelow = window.innerHeight - rect.bottom;
      const openUp = spaceBelow < estimatedHeight && rect.top > estimatedHeight;
      const left = Math.min(
        Math.max(8, rect.left),
        Math.max(8, window.innerWidth - menuWidth - 8)
      );
      setMenuPos({
        top: openUp ? rect.top - 6 : rect.bottom + 6,
        left,
        width: menuWidth,
        openUp,
      });
    };

    updatePosition();
    const raf = window.requestAnimationFrame(() => {
      searchInputRef.current?.focus();
    });

    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        (triggerRef.current?.contains(target) || menuRef.current?.contains(target))
      ) {
        return;
      }
      setOpen(false);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
      }
    };

    const handleScrollOrResize = (e: Event) => {
      if (e.type === "scroll" && menuRef.current?.contains(e.target as Node | null)) {
        return;
      }
      updatePosition();
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", handleScrollOrResize);
    window.addEventListener("scroll", handleScrollOrResize, true);
    return () => {
      window.cancelAnimationFrame(raf);
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", handleScrollOrResize);
      window.removeEventListener("scroll", handleScrollOrResize, true);
    };
  }, [open]);

  if (listedMarkets.length === 0) {
    return (
      <span className="text-muted text-[11px]">
        {markets.length === 0
          ? "Chưa có thị trường"
          : "Bạn chưa được cấp thị trường nào."}
      </span>
    );
  }

  const toggle = (marketId: string) => {
    const exists = selectedIds.includes(marketId);
    const next = exists
      ? selectedIds.filter((id) => id !== marketId)
      : [...selectedIds, marketId];
    onChange(next);
  };

  const handleSelectAllFiltered = () => {
    const nextSet = new Set(selectedIds);
    for (const m of filteredMarkets) {
      if (m.canUse) nextSet.add(m.id);
    }
    onChange(markets.filter((m) => nextSet.has(m.id)).map((m) => m.id));
  };

  const handleClearFiltered = () => {
    onChange(
      clearSelection(
        markets,
        selectedIds,
        filteredMarkets.map((m) => m.id)
      )
    );
  };

  const triggerLabel =
    selectedMarkets.length === 0
      ? "Chọn thị trường..."
      : selectedMarkets.length <= 2
      ? selectedMarkets.map((m) => m.code).join(", ")
      : `${selectedMarkets
          .slice(0, 2)
          .map((m) => m.code)
          .join(", ")} +${selectedMarkets.length - 2}`;

  const triggerTitle =
    selectedMarkets.length > 0
      ? selectedMarkets.map((m) => `[${m.code}] ${m.name}`).join(", ")
      : ariaLabel;

  return (
    <div
      className="relative inline-block w-full max-w-[185px]"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        title={triggerTitle}
        disabled={disabled}
        onClick={() => {
          if (disabled) return;
          setOpen((prev) => {
            if (!prev) setSearch("");
            return !prev;
          });
        }}
        className={`w-full flex items-center justify-between gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-semibold transition-colors ${
          selectedMarkets.length > 0
            ? "bg-selected/70 border-accent/40 text-primary"
            : "bg-canvas border-subtle text-secondary hover:text-primary"
        } ${disabled ? "opacity-60 cursor-not-allowed" : "cursor-pointer"}`}
      >
        <span className="truncate">{triggerLabel}</span>
        <span className="flex items-center gap-1 shrink-0">
          {selectedMarkets.length > 0 && (
            <span className="px-1.5 py-0 rounded-full bg-accent/15 text-accent text-[10px] font-mono">
              {selectedMarkets.length}
            </span>
          )}
          <svg
            className={`w-3 h-3 text-secondary transition-transform ${
              open ? "rotate-180" : ""
            }`}
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
          >
            <path
              d="M4 6l4 4 4-4"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </span>
      </button>

      {open &&
        menuPos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-multiselectable="true"
            aria-label={ariaLabel}
            onClick={(e) => e.stopPropagation()}
            style={{
              position: "fixed",
              left: `${menuPos.left}px`,
              top: `${menuPos.top}px`,
              width: `${menuPos.width}px`,
              transform: menuPos.openUp ? "translateY(-100%)" : undefined,
              zIndex: 70,
            }}
            className="rounded-xl bg-surface border border-subtle shadow-xl overflow-hidden"
          >
            <div className="p-2 border-b border-subtle space-y-1.5 bg-canvas/60">
              <input
                ref={searchInputRef}
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Tìm mã hoặc tên thị trường..."
                className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-subtle text-xs text-primary placeholder:text-muted focus:outline-none focus:ring-1 focus:ring-accent"
              />
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="text-muted">
                  Đã chọn {selectedIds.length}/{listedMarkets.length}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleSelectAllFiltered}
                    className="font-semibold text-accent hover:underline"
                  >
                    Chọn tất cả
                  </button>
                  <button
                    type="button"
                    onClick={handleClearFiltered}
                    className="font-semibold text-secondary hover:text-primary"
                  >
                    Bỏ chọn
                  </button>
                </div>
              </div>
            </div>

            <div className="max-h-52 overflow-y-auto p-1.5 space-y-0.5">
              {filteredMarkets.length === 0 ? (
                <p className="px-2 py-3 text-center text-xs text-muted">
                  Không tìm thấy thị trường phù hợp.
                </p>
              ) : (
                filteredMarkets.map((m) => {
                  const checked = selectedIds.includes(m.id);
                  return (
                    <label
                      key={m.id}
                      title={m.canUse ? undefined : MARKET_NOT_GRANTED}
                      className={`flex items-center gap-2 px-2 py-1.5 rounded-lg text-xs transition-colors ${
                        m.canUse ? "cursor-pointer" : "opacity-60 cursor-not-allowed"
                      } ${
                        checked
                          ? "bg-selected/80 text-primary font-semibold"
                          : "text-primary hover:bg-canvas"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!m.canUse}
                        onChange={() => toggle(m.id)}
                        className="w-3.5 h-3.5 rounded border-subtle text-accent focus:ring-accent shrink-0"
                      />
                      <span className="font-mono text-[11px] font-bold text-accent shrink-0">
                        {m.code}
                      </span>
                      <span className="truncate flex-1">{m.name}</span>
                    </label>
                  );
                })
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
