// frontend/components/shell/CommandPalette.tsx
"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Bot,
  BrainCircuit,
  Check,
  Copy,
  Inbox,
  LayoutDashboard,
  Loader2,
  Mail,
  Search,
  TrendingUp,
  Users,
  X,
} from "lucide-react";
import { type DbBuyerItem, fetchDbBuyers } from "@/lib/v2-api";
import { useToast } from "./ToastProvider";
import { useBodyScrollLock } from "./useBodyScrollLock";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onOpenAi: (prompt?: string) => void;
}

const ROUTES = [
  { href: "/", label: "Overview Dashboard", sub: "KPIs, charts, markets & snapshot", icon: LayoutDashboard },
  { href: "/leads", label: "Leads Explorer", sub: "Filter, copy contacts, label & clean noise", icon: Users },
  { href: "/markets", label: "Forecasts & Markets", sub: "UN Comtrade time-series & 80% CI fan chart", icon: TrendingUp },
  { href: "/ml", label: "ML Studio", sub: "Model CV, active learning deck & clusters", icon: BrainCircuit },
  { href: "/outreach", label: "Outreach Studio", sub: "5-step campaigns, AI rewriter & WhatsApp", icon: Mail },
  { href: "/inbox", label: "Inbox & History", sub: "Split-pane threads, timeline & suppression", icon: Inbox },
];

export default function CommandPalette({ open, onClose, onOpenAi }: CommandPaletteProps) {
  const router = useRouter();
  const { notify } = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [query, setQuery] = useState("");
  const [leads, setLeads] = useState<DbBuyerItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  useBodyScrollLock(open);

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      setQuery("");
      setLeads([]);
      inputRef.current?.focus();
    }, 0);
    return () => window.clearTimeout(t);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    if (trimmed.length < 2) return;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await fetchDbBuyers({ search: trimmed, limit: 6 });
        setLeads(res.items);
      } catch {
        setLeads([]);
      } finally {
        setLoading(false);
      }
    }, 220);
    return () => window.clearTimeout(timer);
  }, [open, query]);

  const filteredRoutes = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return ROUTES;
    return ROUTES.filter(
      (r) => r.label.toLowerCase().includes(q) || r.sub.toLowerCase().includes(q)
    );
  }, [query]);

  if (!open) return null;

  const go = (href: string) => {
    onClose();
    router.push(href);
  };

  const copyLeadEmail = async (b: DbBuyerItem) => {
    if (!b.email) return;
    try {
      await navigator.clipboard.writeText(b.email);
      setCopiedId(b.id);
      notify(`Copied ${b.email}`, "success");
      window.setTimeout(() => setCopiedId(null), 1200);
    } catch {
      notify("Clipboard unavailable", "warning");
    }
  };

  return (
    <div
      className="fixed inset-0 z-[75] flex items-start justify-center bg-slate-900/60 px-3 pt-[12vh]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Quick command search"
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-slate-400" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              const v = e.target.value;
              setQuery(v);
              if (v.trim().length < 2) setLeads([]);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "Enter" && filteredRoutes.length > 0 && leads.length === 0) {
                go(filteredRoutes[0].href);
              }
            }}
            placeholder="Jump to a page, search any lead by name/email/domain…"
            className="flex-1 bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
          />
          {loading ? <Loader2 className="h-4 w-4 animate-spin text-[#0F766E]" /> : null}
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto overscroll-contain p-2">
          {leads.length > 0 ? (
            <div className="mb-2">
              <p className="px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                Matching Leads (DB)
              </p>
              {leads.map((b) => (
                <div
                  key={b.id}
                  onClick={() => go(`/leads?search=${encodeURIComponent(b.company_name)}`)}
                  className="flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs hover:bg-slate-50"
                >
                  <div className="min-w-0">
                    <p className="truncate font-semibold text-slate-900">
                      {b.company_name}{" "}
                      <span className="font-normal text-slate-400">· {b.country}</span>
                    </p>
                    <p className="truncate text-[11px] text-slate-500">
                      {b.email || "No email"} {b.ml_tier ? `· Tier ${b.ml_tier}` : ""}
                    </p>
                  </div>
                  {b.email ? (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void copyLeadEmail(b);
                      }}
                      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[10.5px] font-medium text-slate-600 hover:border-[#0F766E] hover:text-[#0F766E]"
                    >
                      {copiedId === b.id ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                      Email
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}

          <div>
            <p className="px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              Pages &amp; Workspaces
            </p>
            {filteredRoutes.map(({ href, label, sub, icon: Icon }) => (
              <button
                key={href}
                type="button"
                onClick={() => go(href)}
                className="flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition hover:bg-slate-50"
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-[#1B365D]">
                  <Icon className="h-4 w-4" />
                </span>
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-slate-900">{label}</p>
                  <p className="truncate text-[11px] text-slate-500">{sub}</p>
                </div>
              </button>
            ))}
          </div>

          <div className="mt-2 border-t border-slate-100 pt-2">
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenAi(query.trim() || undefined);
              }}
              className="flex w-full items-center gap-3 rounded-lg bg-teal-50/70 px-2.5 py-2 text-left transition hover:bg-teal-100/70"
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#0F766E] text-white">
                <Bot className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-xs font-semibold text-[#0F766E]">
                  {query.trim() ? `Ask Bhoomi AI: "${query.trim()}"` : "Open Bhoomi AI Copilot"}
                </p>
                <p className="text-[11px] text-teal-800/75">
                  Page-aware verification, outreach copy &amp; trade analysis
                </p>
              </div>
            </button>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50 px-4 py-2 text-[10.5px] text-slate-500">
          <span>Type 2+ characters to search database leads &amp; copy emails instantly</span>
          <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px]">ESC</span>
        </div>
      </div>
    </div>
  );
}
