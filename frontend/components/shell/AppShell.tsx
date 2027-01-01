// frontend/components/shell/AppShell.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Bot,
  BrainCircuit,
  Inbox,
  LayoutDashboard,
  Mail,
  MoreHorizontal,
  Search,
  TrendingUp,
  Users,
  X,
} from "lucide-react";
import AiCopilotDrawer from "@/components/AiCopilotDrawer";
import AiMascot from "@/components/AiMascot";
import { ProductProvider, ProductSwitcher, useProduct } from "@/components/ProductContext";
import { fetchSnapshot, pingBackendHealth } from "@/lib/api";
import type { BackendStatus, SnapshotResponse } from "@/lib/types";
import { type NavSummaryCounts, fetchNavSummary } from "@/lib/v2-api";
import CommandPalette from "./CommandPalette";
import { ToastProvider, useToast } from "./ToastProvider";
import { forceClearBodyScrollLocks, useBodyScrollLock } from "./useBodyScrollLock";

const ALL_NAV = [
  { href: "/", label: "Overview", shortLabel: "Home", icon: LayoutDashboard },
  { href: "/leads", label: "Leads Explorer", shortLabel: "Leads", icon: Users },
  { href: "/markets", label: "Forecasts", shortLabel: "Markets", icon: TrendingUp },
  { href: "/ml", label: "ML Studio", shortLabel: "ML", icon: BrainCircuit },
  { href: "/outreach", label: "Outreach", shortLabel: "Outreach", icon: Mail },
  { href: "/inbox", label: "Inbox & History", shortLabel: "Inbox", icon: Inbox },
];

const MOBILE_PRIMARY = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/leads", label: "Leads", icon: Users },
  { href: "/outreach", label: "Outreach", icon: Mail },
  { href: "/inbox", label: "Inbox", icon: Inbox },
];

function ShellInner({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { notify } = useToast();
  const { activeHsCode, hydrated } = useProduct();
  const [counts, setCounts] = useState<NavSummaryCounts | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");
  const [snapshot, setSnapshot] = useState<SnapshotResponse | null>(null);
  useBodyScrollLock(moreOpen);

  const isHome = pathname === "/";

  const loadCounts = useCallback(async () => {
    if (!hydrated) return;
    try {
      const c = await fetchNavSummary(activeHsCode);
      setCounts(c);
    } catch {
      // silent if API sleeping
    }
  }, [hydrated, activeHsCode]);

  const checkHealth = useCallback(async () => {
    setBackendStatus("checking");
    const h = await pingBackendHealth(35000);
    setBackendStatus(h && (h.status === "ok" || h.status === "degraded") ? "ready" : "sleeping");
  }, []);

  // Safety net: clear any stale body scroll lock whenever the user switches routes
  useEffect(() => {
    forceClearBodyScrollLocks();
  }, [pathname]);

  useEffect(() => {
    if (!hydrated) return;
    const t = window.setTimeout(() => {
      setCounts(null);
      void loadCounts();
    }, 0);
    const id = window.setInterval(() => void loadCounts(), 45000);
    return () => {
      window.clearTimeout(t);
      window.clearInterval(id);
    };
  }, [hydrated, activeHsCode, loadCounts, pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Lazily load snapshot & health when opening global AI drawer on sub-pages
  const openGlobalAi = useCallback(
    (prompt?: string) => {
      if (prompt) setPendingPrompt(prompt);
      setAiOpen(true);
      setMoreOpen(false);
      if (backendStatus !== "ready") void checkHealth();
      if (!snapshot || snapshot.hs_code !== activeHsCode) {
        fetchSnapshot(false, activeHsCode).then(setSnapshot).catch(() => {});
      }
    },
    [backendStatus, checkHealth, snapshot, activeHsCode]
  );

  const getBadge = (href: string): number => {
    if (!counts) return 0;
    if (href === "/outreach") return counts.pending_drafts;
    if (href === "/inbox") return counts.replied_threads;
    if (href === "/ml") return counts.unlabeled_buyers > 0 ? Math.min(99, counts.unlabeled_buyers) : 0;
    return 0;
  };

  const isMoreActive = pathname.startsWith("/markets") || pathname.startsWith("/ml");

  return (
    <>
      {/* Desktop Top Navigation Bar (hidden tabs on mobile; replaced by bottom bar) */}
      <nav
        aria-label="Platform sections"
        className="sticky top-0 z-40 border-b border-slate-800/80 bg-[#0F1E33] text-slate-300 shadow-xs"
      >
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-2 px-3.5 py-2 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-2">
            <Link href="/" className="inline-flex shrink-0 items-center gap-2 pr-1">
              <span className="rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-teal-300 uppercase">
                v2.5
              </span>
              <span className="text-xs font-bold tracking-tight text-white md:hidden">
                Shubh Bhoomi
              </span>
            </Link>

            <div className="hidden items-center gap-0.5 md:flex">
              {ALL_NAV.map(({ href, label, icon: Icon }) => {
                const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
                const badge = getBadge(href);
                return (
                  <Link
                    key={href}
                    href={href}
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition whitespace-nowrap ${
                      active
                        ? "bg-white/15 text-white shadow-2xs ring-1 ring-white/10"
                        : "text-slate-300 hover:bg-white/8 hover:text-white"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {label}
                    {badge > 0 ? (
                      <span
                        className={`rounded-full px-1.5 py-0 text-[9.5px] font-bold tabular-nums ${
                          href === "/inbox"
                            ? "bg-emerald-500 text-white"
                            : href === "/outreach"
                              ? "bg-amber-400 text-slate-900"
                              : "bg-slate-600/80 text-slate-100"
                        }`}
                      >
                        {badge}
                      </span>
                    ) : null}
                  </Link>
                );
              })}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <ProductSwitcher />
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="inline-flex items-center gap-2 rounded-lg border border-white/15 bg-white/8 px-2.5 py-1.5 text-[11px] font-medium text-slate-200 transition hover:bg-white/15"
            >
              <Search className="h-3.5 w-3.5 text-slate-300" />
              <span className="hidden sm:inline">Quick search…</span>
              <kbd className="hidden rounded bg-slate-900/60 px-1 py-0.5 font-mono text-[9.5px] text-slate-300 lg:inline">
                Ctrl K
              </kbd>
            </button>

            {!isHome ? (
              <button
                type="button"
                onClick={() => openGlobalAi()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600/90 px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-teal-500"
              >
                <Bot className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Ask AI</span>
              </button>
            ) : null}
          </div>
        </div>
      </nav>

      {/* Main Content with bottom safe space on mobile for Bottom Nav */}
      <div className="pb-20 md:pb-6">{children}</div>

      {/* Global Floating AI Button on non-dashboard pages (desktop) */}
      {!isHome && !aiOpen ? (
        <button
          type="button"
          onClick={() => openGlobalAi()}
          aria-label="Open Bhoomi AI Copilot"
          className="fixed right-5 bottom-5 z-30 hidden items-center gap-2 rounded-full border border-teal-200 bg-white py-1.5 pr-3.5 pl-1.5 text-xs font-semibold text-[#1B365D] shadow-lg transition hover:-translate-y-0.5 hover:border-[#0F766E] hover:shadow-xl md:inline-flex"
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-[#1B365D] to-[#0F766E] p-1">
            <AiMascot size="xs" mood={backendStatus === "ready" ? "online" : backendStatus === "checking" ? "thinking" : "offline"} />
          </span>
          <span>Bhoomi AI</span>
        </button>
      ) : null}

      {/* Mobile Frosted Bottom Navigation (< md) */}
      <nav
        aria-label="Mobile navigation"
        className="fixed right-0 bottom-0 left-0 z-40 border-t border-slate-200/90 bg-white/95 pb-[env(safe-area-inset-bottom)] shadow-[0_-4px_20px_rgba(15,23,42,0.06)] backdrop-blur-md md:hidden"
      >
        <div className="grid grid-cols-5 px-1 py-1">
          {MOBILE_PRIMARY.map(({ href, label, icon: Icon }) => {
            const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
            const badge = getBadge(href);
            return (
              <Link
                key={href}
                href={href}
                className={`relative flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[10px] font-semibold transition active:scale-95 ${
                  active ? "text-[#0F766E]" : "text-slate-500"
                }`}
              >
                <span className={`relative flex h-7 w-11 items-center justify-center rounded-full transition ${active ? "bg-teal-50" : ""}`}>
                  <Icon className="h-[18px] w-[18px]" strokeWidth={active ? 2.4 : 1.9} />
                  {badge > 0 ? (
                    <span
                      className={`absolute -top-0.5 right-1 min-w-[16px] rounded-full px-1 text-center text-[9px] font-bold leading-4 text-white ${
                        href === "/inbox" ? "bg-emerald-600" : "bg-amber-500"
                      }`}
                    >
                      {badge}
                    </span>
                  ) : null}
                </span>
                <span>{label}</span>
              </Link>
            );
          })}

          <button
            type="button"
            onClick={() => setMoreOpen(true)}
            className={`relative flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[10px] font-semibold transition active:scale-95 ${
              isMoreActive ? "text-[#0F766E]" : "text-slate-500"
            }`}
          >
            <span className={`flex h-7 w-11 items-center justify-center rounded-full transition ${isMoreActive ? "bg-teal-50" : ""}`}>
              <MoreHorizontal className="h-[18px] w-[18px]" strokeWidth={isMoreActive ? 2.4 : 1.9} />
            </span>
            <span>More</span>
          </button>
        </div>
      </nav>

      {/* Mobile "More" Bottom Sheet */}
      {moreOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-end bg-slate-900/55 md:hidden"
          onClick={() => setMoreOpen(false)}
        >
          <div
            className="w-full rounded-t-3xl border-t border-slate-200 bg-white px-4 pt-3 pb-[calc(env(safe-area-inset-bottom)+1rem)] shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-slate-300" />
            <div className="mb-3 flex items-center justify-between px-1">
              <p className="text-sm font-bold text-slate-900">More Workspaces</p>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <Link
                href="/markets"
                onClick={() => setMoreOpen(false)}
                className={`flex items-center gap-2.5 rounded-2xl border p-3.5 text-left ${
                  pathname.startsWith("/markets") ? "border-[#0F766E] bg-teal-50/70" : "border-slate-200 bg-slate-50"
                }`}
              >
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#1B365D] text-white">
                  <TrendingUp className="h-4.5 w-4.5" />
                </span>
                <div>
                  <p className="text-xs font-bold text-slate-900">Forecasts</p>
                  <p className="text-[10.5px] text-slate-500">2019–2026 trade</p>
                </div>
              </Link>

              <Link
                href="/ml"
                onClick={() => setMoreOpen(false)}
                className={`flex items-center gap-2.5 rounded-2xl border p-3.5 text-left ${
                  pathname.startsWith("/ml") ? "border-[#0F766E] bg-teal-50/70" : "border-slate-200 bg-slate-50"
                }`}
              >
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#0F766E] text-white">
                  <BrainCircuit className="h-4.5 w-4.5" />
                </span>
                <div>
                  <p className="text-xs font-bold text-slate-900">ML Studio</p>
                  <p className="text-[10.5px] text-slate-500">Scoring &amp; clusters</p>
                </div>
              </Link>

              <button
                type="button"
                onClick={() => {
                  setMoreOpen(false);
                  setPaletteOpen(true);
                }}
                className="flex items-center gap-2.5 rounded-2xl border border-slate-200 bg-slate-50 p-3.5 text-left"
              >
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-slate-700 ring-1 ring-slate-200">
                  <Search className="h-4.5 w-4.5" />
                </span>
                <div>
                  <p className="text-xs font-bold text-slate-900">Quick Search</p>
                  <p className="text-[10.5px] text-slate-500">Copy email fast</p>
                </div>
              </button>

              <button
                type="button"
                onClick={() => openGlobalAi()}
                className="flex items-center gap-2.5 rounded-2xl border border-teal-200 bg-teal-50/70 p-3.5 text-left"
              >
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#1B365D] to-[#0F766E] text-white">
                  <Bot className="h-4.5 w-4.5" />
                </span>
                <div>
                  <p className="text-xs font-bold text-[#0F766E]">Bhoomi AI</p>
                  <p className="text-[10.5px] text-teal-800/80">Ask anything</p>
                </div>
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onOpenAi={(prompt) => openGlobalAi(prompt)}
      />

      {!isHome ? (
        <AiCopilotDrawer
          open={aiOpen}
          onClose={() => setAiOpen(false)}
          snapshot={snapshot}
          hsCode={activeHsCode}
          backendStatus={backendStatus}
          onRetryBackend={() => void checkHealth()}
          pendingPrompt={pendingPrompt}
          onConsumePendingPrompt={() => setPendingPrompt(null)}
          onNotify={(m) => notify(m, "info")}
        />
      ) : null}
    </>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <ToastProvider>
      <ProductProvider>
        <ShellInner>{children}</ShellInner>
      </ProductProvider>
    </ToastProvider>
  );
}
