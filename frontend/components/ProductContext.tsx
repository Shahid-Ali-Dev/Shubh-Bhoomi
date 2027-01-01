// frontend/components/ProductContext.tsx
"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Check, ChevronDown, Package } from "lucide-react";
import { DEFAULT_PRESETS, fetchProducts } from "@/lib/api";
import type { ProductSummary } from "@/lib/types";

const ACTIVE_HS_STORAGE_KEY = "sb_active_hs_code";
const DEFAULT_HS_CODE = "281511";

const FALLBACK_PRODUCTS: ProductSummary[] = DEFAULT_PRESETS.presets.map((p) => ({
  hs_code: p.hs_code,
  label: p.label,
  product_name: p.product_name,
  buyers_count: 0,
  markets_count: 0,
}));

export function getHsDotColor(hsCode: string): string {
  if (hsCode === "281511") return "bg-teal-400";
  if (hsCode === "2840") return "bg-amber-400";
  if (hsCode === "130120") return "bg-violet-400";
  return "bg-sky-400";
}

interface ProductContextValue {
  activeHsCode: string;
  hydrated: boolean;
  products: ProductSummary[];
  activeProduct: ProductSummary | null;
  setActiveHsCode: (hsCode: string) => void;
  refreshProducts: () => Promise<void>;
}

const ProductContext = createContext<ProductContextValue>({
  activeHsCode: DEFAULT_HS_CODE,
  hydrated: false,
  products: FALLBACK_PRODUCTS,
  activeProduct: FALLBACK_PRODUCTS[0],
  setActiveHsCode: () => {},
  refreshProducts: async () => {},
});

export function ProductProvider({ children }: { children: React.ReactNode }) {
  const [activeHsCode, setActiveHsCodeState] = useState(DEFAULT_HS_CODE);
  const [hydrated, setHydrated] = useState(false);
  const [products, setProducts] = useState<ProductSummary[]>(FALLBACK_PRODUCTS);

  const refreshProducts = useCallback(async () => {
    const items = await fetchProducts();
    if (items.length > 0) {
      setProducts(items);
    }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const sp = new URLSearchParams(window.location.search);
        const fromUrl = (sp.get("hs") || "").trim();
        const saved = (window.localStorage.getItem(ACTIVE_HS_STORAGE_KEY) || "").trim();
        const chosen = /^\d{4,6}$/.test(fromUrl)
          ? fromUrl
          : /^\d{4,6}$/.test(saved)
            ? saved
            : DEFAULT_HS_CODE;
        setActiveHsCodeState(chosen);
      } catch {
        // ignore storage errors
      }
      setHydrated(true);
      void refreshProducts();
    }, 0);
    return () => window.clearTimeout(t);
  }, [refreshProducts]);

  const setActiveHsCode = useCallback((code: string) => {
    const cleaned = code.trim();
    if (!/^\d{4,6}$/.test(cleaned)) return;
    setActiveHsCodeState(cleaned);
    try {
      window.localStorage.setItem(ACTIVE_HS_STORAGE_KEY, cleaned);
    } catch {
      // ignore storage errors
    }
  }, []);

  const activeProduct = useMemo(
    () =>
      products.find((p) => p.hs_code === activeHsCode) || {
        hs_code: activeHsCode,
        label: `HS ${activeHsCode}`,
        product_name: `HS ${activeHsCode}`,
        buyers_count: 0,
        markets_count: 0,
      },
    [products, activeHsCode]
  );

  const value = useMemo(
    () => ({
      activeHsCode,
      hydrated,
      products,
      activeProduct,
      setActiveHsCode,
      refreshProducts,
    }),
    [activeHsCode, hydrated, products, activeProduct, setActiveHsCode, refreshProducts]
  );

  return (
    <ProductContext.Provider value={value}>{children}</ProductContext.Provider>
  );
}

export function useProduct() {
  return useContext(ProductContext);
}

export function ProductSwitcher() {
  const { activeHsCode, products, activeProduct, setActiveHsCode, refreshProducts } =
    useProduct();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const shortLabel = (activeProduct?.label || `HS ${activeHsCode}`).slice(0, 18);

  return (
    <div ref={ref} className="relative shrink-0">
      <button
        type="button"
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) void refreshProducts();
        }}
        title={`Active commodity: HS ${activeHsCode} — ${activeProduct?.product_name || ""}`}
        className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/10 px-2 py-1.5 text-[11px] font-semibold text-white transition hover:bg-white/18"
      >
        <span className={`h-2 w-2 rounded-full ${getHsDotColor(activeHsCode)}`} />
        <span className="font-mono text-[10.5px] text-slate-200">{activeHsCode}</span>
        <span className="hidden max-w-[100px] truncate text-slate-100 xl:inline">
          {shortLabel}
        </span>
        <ChevronDown className="h-3 w-3 text-slate-300" />
      </button>

      {open ? (
        <div
          role="menu"
          className="absolute right-0 z-50 mt-1.5 w-72 overflow-hidden rounded-xl border border-slate-200 bg-white py-1.5 text-slate-900 shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-slate-100 px-3 py-1.5">
            <span className="inline-flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
              <Package className="h-3 w-3" />
              Switch HS Commodity
            </span>
            <span className="text-[10px] text-slate-400">
              {products.length} tracked
            </span>
          </div>
          <div className="max-h-72 overflow-y-auto py-1">
            {products.map((p) => {
              const selected = p.hs_code === activeHsCode;
              return (
                <button
                  key={p.hs_code}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setActiveHsCode(p.hs_code);
                    setOpen(false);
                  }}
                  className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition ${
                    selected ? "bg-teal-50/80" : "hover:bg-slate-50"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span
                      className={`h-2.5 w-2.5 shrink-0 rounded-full ${getHsDotColor(p.hs_code)}`}
                    />
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold text-slate-900">
                        {p.label}
                      </p>
                      <p className="truncate text-[10.5px] text-slate-500">
                        HS {p.hs_code}
                        {p.buyers_count > 0 ? ` · ${p.buyers_count} buyers` : " · no data yet"}
                        {p.markets_count > 0 ? ` · ${p.markets_count} mkts` : ""}
                      </p>
                    </div>
                  </div>
                  {selected ? (
                    <Check className="h-3.5 w-3.5 shrink-0 text-[#0F766E]" />
                  ) : null}
                </button>
              );
            })}
          </div>
          <div className="border-t border-slate-100 bg-slate-50/80 px-3 py-1.5 text-[10.5px] text-slate-500">
            Data &amp; Sheet tabs stay strictly isolated per HS code.
          </div>
        </div>
      ) : null}
    </div>
  );
}
