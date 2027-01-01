// frontend/app/leads/page.tsx
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpDown,
  CheckCircle2,
  ClipboardList,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  GitMerge,
  LayoutGrid,
  LayoutList,
  Loader2,
  Mail,
  MailPlus,
  MessageCircle,
  Phone,
  RefreshCw,
  Save,
  ScanSearch,
  Search,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  UserCheck,
  Users,
  X,
  Zap,
} from "lucide-react";
import BulkSendModal from "@/components/BulkSendModal";
import PasscodeInput from "@/components/PasscodeInput";
import { useProduct } from "@/components/ProductContext";
import QuickEmailDraftModal from "@/components/QuickEmailDraftModal";
import RescrapeIssuesModal from "@/components/RescrapeIssuesModal";
import CopyButton from "@/components/shell/CopyButton";
import {
  EmptyState,
  KpiCard,
  KpiRibbon,
  KpiStripSkeleton,
  ListRowsSkeleton,
  PageHeader,
  RefreshingPill,
  StatusPill,
} from "@/components/shell/PagePrimitives";
import { useToast } from "@/components/shell/ToastProvider";
import { useBodyScrollLock } from "@/components/shell/useBodyScrollLock";
import { BACKEND_BASE_URL, getStoredPasscode } from "@/lib/api";
import {
  type BuyerStats,
  type DbBuyerItem,
  cleanupNoisyBuyersApi,
  enrichBuyerApi,
  fetchBuyerDetail,
  fetchBuyerStats,
  fetchDbBuyers,
  fetchDuplicateGroups,
  fetchWhatsappDraftApi,
  patchBuyerApi,
  postBulkBuyerLabel,
  postBuyerLabel,
} from "@/lib/v2-api";

const QUICK_FILTERS = [
  { id: "", label: "All" },
  { id: "outreach_ready", label: "Outreach-Ready" },
  { id: "named_contacts", label: "Named Contacts" },
  { id: "has_whatsapp", label: "Has WhatsApp" },
  { id: "whatsapp_only", label: "WA Only (No Email)" },
  { id: "needs_review", label: "Needs Review" },
  { id: "site_issues", label: "Site Issues" },
  { id: "foreign_phone", label: "Foreign HQ" },
  { id: "duplicates", label: "Duplicates" },
  { id: "noise", label: "Noise Suspect" },
  { id: "unlabeled", label: "Unlabeled (ML)" },
  { id: "bonus", label: "Bonus Overlap" },
];

function avatarInitials(name: string): string {
  const parts = (name || "?").replace(/[^a-zA-Z0-9 ]/g, " ").trim().split(/\s+/);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return (parts[0] || "?").slice(0, 2).toUpperCase();
}

function tierBadgeClass(tier: string | null): string {
  if (tier === "A") return "bg-emerald-50 text-emerald-700 ring-emerald-600/20";
  if (tier === "B") return "bg-teal-50 text-[#0F766E] ring-teal-600/20";
  if (tier === "C") return "bg-amber-50 text-amber-800 ring-amber-600/20";
  return "bg-slate-100 text-slate-600 ring-slate-500/15";
}

function parsePhoneList(raw?: string | null): string[] {
  if (!raw) return [];
  const rough = raw
    .split(/[\n,;|]+/)
    .flatMap((chunk) => chunk.split(/(?=\+\d{2,3}[\s-]?\d)/))
    .map((p) => p.trim())
    .filter((p) => p.replace(/\D/g, "").length >= 7);
  return Array.from(new Set(rough));
}

function fullContactSnippet(b: DbBuyerItem): string {
  const phones = parsePhoneList(b.phone);
  return [
    b.company_name,
    b.contact_name_hint ? `Contact: ${b.contact_name_hint}` : "",
    `${b.country} · ${b.industry_sector}`,
    b.email ? `Email: ${b.email}` : "",
    phones.length ? `Phone: ${phones.join(" / ")}` : "",
    b.whatsapp_label ? `WhatsApp: ${b.whatsapp_label.replace("WA · ", "")}` : "",
    b.website_url ? `Web: ${b.website_url}` : "",
  ]
    .filter(Boolean)
    .join(" | ");
}

export default function LeadsExplorerPage() {
  const { notify } = useToast();
  const { activeHsCode, hydrated } = useProduct();
  const searchRef = useRef<HTMLInputElement | null>(null);
  const tableTopRef = useRef<HTMLDivElement | null>(null);

  const [items, setItems] = useState<DbBuyerItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [limit, setLimit] = useState(25);
  const [stats, setStats] = useState<BuyerStats | null>(null);

  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [country, setCountry] = useState("");
  const [mlTier, setMlTier] = useState("");
  const [hasEmail, setHasEmail] = useState("");
  const [quickFilter, setQuickFilter] = useState("");
  const [sortBy, setSortBy] = useState("fit_score_rule");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [viewMode, setViewMode] = useState<"table" | "cards">("table");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [passcode, setPasscode] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  // Detail Drawer
  const [selected, setSelected] = useState<DbBuyerItem | null>(null);
  const [drawerTab, setDrawerTab] = useState<"overview" | "contacts" | "ml" | "history">("overview");
  const [enrichBusy, setEnrichBusy] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [editForm, setEditForm] = useState({
    company_name: "",
    industry_sector: "",
    primary_email: "",
    primary_phone: "",
    primary_whatsapp: "",
    buyer_fit_notes: "",
  });

  // Modals
  const [cleanupModal, setCleanupModal] = useState<{
    applied?: boolean;
    error?: string;
    deleted_count: number;
    renamed_count: number;
    notes_deduped_count?: number;
    contact_pages_cleaned: number;
    preview: { id: number; company_name: string; country: string; reason: string }[];
    rename_preview?: { id: number; from: string; to: string }[];
  } | null>(null);
  const [cleanupBusy, setCleanupBusy] = useState(false);

  const [dupModal, setDupModal] = useState<{
    groups: { key: string; reason: string; count: number; countries: string[]; items: DbBuyerItem[] }[];
  } | null>(null);

  const [waModal, setWaModal] = useState<{
    company: string;
    whatsapp_number: string;
    message: string;
    wa_url: string;
  } | null>(null);
  const [rescrapeOpen, setRescrapeOpen] = useState(false);
  const [rescrapeScope, setRescrapeScope] = useState<"issues" | "selected">("issues");
  const [emailDraftBuyer, setEmailDraftBuyer] = useState<{
    id: number;
    company_name: string;
    country: string;
    email?: string;
  } | null>(null);
  const [bulkSendOpen, setBulkSendOpen] = useState(false);
  useBodyScrollLock(Boolean(selected || cleanupModal || dupModal || waModal));

  // Hydrate stored settings & URL query params
  useEffect(() => {
    const t = window.setTimeout(() => {
      setPasscode(getStoredPasscode());
      try {
        const saved = Number(window.localStorage.getItem("sb_leads_page_size"));
        if ([25, 50, 100].includes(saved)) setLimit(saved);
        const sp = new URLSearchParams(window.location.search);
        if (sp.get("country")) setCountry(sp.get("country") || "");
        if (sp.get("search")) {
          setSearchInput(sp.get("search") || "");
          setSearch(sp.get("search") || "");
        }
        if (sp.get("ml_tier")) setMlTier(sp.get("ml_tier") || "");
      } catch {
        // ignore
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, []);

  // Debounced search
  useEffect(() => {
    const t = window.setTimeout(() => {
      setPage(1);
      setSearch(searchInput.trim());
    }, 260);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  // '/' hotkey to focus search
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement?.tagName !== "INPUT" && document.activeElement?.tagName !== "TEXTAREA") {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Reset page when switching active HS commodity
  useEffect(() => {
    const t = window.setTimeout(() => {
      setPage(1);
      setSelectedIds([]);
    }, 0);
    return () => window.clearTimeout(t);
  }, [activeHsCode]);

  const load = useCallback(async () => {
    if (!hydrated) return;
    setLoading(true);
    setError("");
    try {
      const [res, st] = await Promise.all([
        fetchDbBuyers({
          page,
          limit,
          hs_code: activeHsCode || undefined,
          search: search || undefined,
          country: country || undefined,
          ml_tier: mlTier || undefined,
          has_email: hasEmail === "" ? undefined : hasEmail === "true",
          quick_filter: quickFilter || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
        }),
        fetchBuyerStats(activeHsCode),
      ]);
      setItems(res.items);
      setTotal(res.total);
      setPages(res.pages);
      setStats(st);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load leads from database.");
    } finally {
      setLoading(false);
    }
  }, [hydrated, page, limit, activeHsCode, search, country, mlTier, hasEmail, quickFilter, sortBy, sortDir]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(col);
      setSortDir("desc");
    }
  };

  const openDetail = async (id: number) => {
    try {
      const detail = await fetchBuyerDetail(id);
      setSelected(detail);
      setDrawerTab("overview");
      setEditMode(false);
      setEditForm({
        company_name: detail.company_name || "",
        industry_sector: detail.industry_sector || "",
        primary_email: detail.email || "",
        primary_phone: detail.phone || "",
        primary_whatsapp: (detail.whatsapp_label || "").replace("WA · ", ""),
        buyer_fit_notes: detail.buyer_fit_notes || "",
      });
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load buyer detail.", "error");
    }
  };

  const handleLabel = async (id: number, label: "qualified" | "disqualified") => {
    try {
      await postBuyerLabel(id, label, passcode);
      setItems((prev) => prev.map((b) => (b.id === id ? { ...b, human_label: label } : b)));
      if (selected?.id === id) setSelected({ ...selected, human_label: label });
      notify(`Lead #${id} marked as ${label}`, "success");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Labeling failed — check Demo Passcode.", "error");
    }
  };

  const handleBulkLabel = async (label: "qualified" | "disqualified" | null) => {
    if (!selectedIds.length) return;
    try {
      const res = await postBulkBuyerLabel(selectedIds, label, passcode);
      setItems((prev) =>
        prev.map((b) => (selectedIds.includes(b.id) ? { ...b, human_label: label } : b))
      );
      setSelectedIds([]);
      notify(`Updated ${res.updated} lead(s) → ${label || "cleared"}`, "success");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Bulk label failed — check Demo Passcode.", "error");
    }
  };

  const handleCopyBulkEmails = async () => {
    const emails = items
      .filter((b) => selectedIds.includes(b.id) && b.email)
      .map((b) => b.email);
    if (!emails.length) {
      notify("No emails found among selected leads.", "warning");
      return;
    }
    try {
      await navigator.clipboard.writeText(emails.join(", "));
      notify(`Copied ${emails.length} email(s) to clipboard.`, "success");
    } catch {
      notify("Clipboard access blocked.", "warning");
    }
  };

  const handlePreviewCleanup = async () => {
    setCleanupBusy(true);
    try {
      const preview = await cleanupNoisyBuyersApi(false, passcode);
      setCleanupModal(preview);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Cleanup preview failed — check passcode.", "error");
    } finally {
      setCleanupBusy(false);
    }
  };

  const handleApplyCleanup = async () => {
    setCleanupBusy(true);
    setCleanupModal((prev) => (prev ? { ...prev, error: undefined } : prev));
    try {
      const r = await cleanupNoisyBuyersApi(true, passcode);
      setCleanupModal({
        applied: true,
        deleted_count: r.deleted_count,
        renamed_count: r.renamed_count,
        notes_deduped_count: r.notes_deduped_count || 0,
        contact_pages_cleaned: r.contact_pages_cleaned,
        preview: [],
        rename_preview: [],
      });
      notify(
        `Cleaned DB: ${r.deleted_count} removed · ${r.renamed_count} renamed · ${r.notes_deduped_count || 0} notes deduped`,
        "success"
      );
      await load();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Cleanup failed.";
      setCleanupModal((prev) => (prev ? { ...prev, error: msg } : prev));
      notify(msg, "error");
    } finally {
      setCleanupBusy(false);
    }
  };

  const handleOpenDuplicates = async () => {
    try {
      const res = await fetchDuplicateGroups();
      setDupModal({ groups: res.groups });
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load duplicates.", "error");
    }
  };

  const handleEnrich = async (buyerId: number) => {
    setEnrichBusy(true);
    try {
      const res = await enrichBuyerApi(buyerId, passcode, true);
      setSelected((prev) =>
        prev && prev.id === buyerId ? { ...prev, has_enrichment: true, enrichment: res.enrichment } : prev
      );
      setItems((prev) =>
        prev.map((b) => (b.id === buyerId ? { ...b, has_enrichment: true } : b))
      );
      notify(
        res.enrichment.fetched_live
          ? "Researched live buyer site & cached personalization brief!"
          : "Generated buyer brief from existing metadata (site blocked live crawl).",
        "success"
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "Enrichment failed — check passcode.", "error");
    } finally {
      setEnrichBusy(false);
    }
  };

  const handleSaveEdit = async () => {
    if (!selected) return;
    try {
      const updated = await patchBuyerApi(selected.id, editForm, passcode);
      setSelected(updated);
      setItems((prev) => prev.map((b) => (b.id === updated.id ? { ...b, ...updated } : b)));
      setEditMode(false);
      notify("Saved buyer details.", "success");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not save edits — check passcode.", "error");
    }
  };

  const handleOpenWaDraft = async (b: DbBuyerItem) => {
    try {
      const res = await fetchWhatsappDraftApi(b.id);
      setWaModal({ company: b.company_name, ...res });
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not draft WhatsApp message.", "error");
    }
  };

  const allVisibleSelected = useMemo(
    () => items.length > 0 && items.every((b) => selectedIds.includes(b.id)),
    [items, selectedIds]
  );

  const toggleAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedIds((prev) => prev.filter((id) => !items.some((b) => b.id === id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...items.map((b) => b.id)])));
    }
  };

  const health = stats?.health;

  return (
    <main className="mx-auto max-w-7xl space-y-5 overflow-x-hidden px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={Users}
        title="Leads Explorer"
        subtitle="Filter, verify, copy contacts in one click, clean noise & duplicates, and feed active-learning labels to ML Studio."
        badge={
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-semibold text-slate-600 tabular-nums">
            {stats?.total_buyers ?? 0} in DB
          </span>
        }
        actions={
          <>
            <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
            <button
              type="button"
              onClick={() => {
                setRescrapeScope("issues");
                setRescrapeOpen(true);
              }}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs font-semibold text-[#0F766E] hover:bg-teal-100"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry Issues
              {health?.site_issues ? (
                <span className="rounded-full bg-[#0F766E] px-1.5 py-0.5 text-[9.5px] font-bold text-white tabular-nums">
                  {health.site_issues}
                </span>
              ) : null}
            </button>
            <button
              type="button"
              onClick={() => void handleOpenDuplicates()}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <GitMerge className="h-3.5 w-3.5 text-amber-600" />
              Duplicates
            </button>
            <button
              type="button"
              onClick={() => void handlePreviewCleanup()}
              disabled={cleanupBusy}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-60"
            >
              {cleanupBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
              Clean Noise
            </button>
            <a
              href={`${BACKEND_BASE_URL}/api/export/csv`}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#132846]"
            >
              <Download className="h-3.5 w-3.5" />
              CSV
            </a>
          </>
        }
      />

      {/* Interactive KPI Strip */}
      {loading && !stats ? (
        <KpiStripSkeleton count={6} />
      ) : stats ? (
        <KpiRibbon count={6}>
          <KpiCard
            label="Total Leads"
            value={stats.total_buyers}
            sub="All in database"
            icon={Users}
            tone="navy"
            active={quickFilter === ""}
            onClick={() => { setQuickFilter(""); setPage(1); }}
          />
          <KpiCard
            label="Outreach-Ready"
            value={health?.outreach_ready ?? 0}
            sub="Clean & local HQ"
            icon={Zap}
            tone="teal"
            active={quickFilter === "outreach_ready"}
            onClick={() => { setQuickFilter("outreach_ready"); setPage(1); }}
          />
          <KpiCard
            label="MX Valid Emails"
            value={stats.mx_valid_emails}
            sub={`of ${stats.with_email} with email`}
            icon={CheckCircle2}
            tone="emerald"
            onClick={() => { setHasEmail("true"); setQuickFilter(""); setPage(1); }}
          />
          <KpiCard
            label="Named Contacts"
            value={health?.named_contacts ?? 0}
            sub="Direct person hints"
            icon={UserCheck}
            tone="blue"
            active={quickFilter === "named_contacts"}
            onClick={() => { setQuickFilter("named_contacts"); setPage(1); }}
          />
          <KpiCard
            label="WhatsApp Direct"
            value={stats.with_whatsapp}
            sub={`${health?.whatsapp_only ?? 0} WA-only`}
            icon={MessageCircle}
            tone="violet"
            active={quickFilter === "has_whatsapp"}
            onClick={() => { setQuickFilter("has_whatsapp"); setPage(1); }}
          />
          <KpiCard
            label="Needs Review"
            value={(health?.noise_suspect ?? 0) + (health?.foreign_phone ?? 0) + (health?.email_typos ?? 0)}
            sub={`${health?.site_issues ?? 0} site issues`}
            icon={AlertTriangle}
            tone="amber"
            active={quickFilter === "needs_review"}
            onClick={() => { setQuickFilter("needs_review"); setPage(1); }}
          />
        </KpiRibbon>
      ) : null}

      {/* Saved Quick-Filter Chips */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
        {QUICK_FILTERS.map((f) => {
          const active = quickFilter === f.id;
          return (
            <button
              key={f.id || "all"}
              type="button"
              onClick={() => { setQuickFilter(f.id); setPage(1); }}
              className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-semibold transition whitespace-nowrap ${
                active
                  ? "bg-[#1B365D] text-white shadow-2xs"
                  : "border border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50"
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {/* Search & Facet Toolbar */}
      <div className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-2xs lg:flex-row lg:items-center">
        <div className="relative flex-1">
          <Search className="absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            ref={searchRef}
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search company, domain, email, sector, notes…  (press / to focus)"
            className="w-full rounded-lg border border-slate-200 py-2 pr-8 pl-9 text-xs focus:border-[#0F766E] focus:outline-none"
          />
          {searchInput ? (
            <button
              type="button"
              onClick={() => setSearchInput("")}
              className="absolute top-1/2 right-2.5 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-slate-700"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
          <select
            value={country}
            onChange={(e) => { setPage(1); setCountry(e.target.value); }}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs"
          >
            <option value="">All countries</option>
            {stats?.by_country.map((c) => (
              <option key={c.country} value={c.country}>
                {c.country} ({c.count})
              </option>
            ))}
          </select>
          <select
            value={mlTier}
            onChange={(e) => { setPage(1); setMlTier(e.target.value); }}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs"
          >
            <option value="">All tiers</option>
            {["A", "B", "C", "D"].map((t) => (
              <option key={t} value={t}>Tier {t}</option>
            ))}
          </select>
          <select
            value={hasEmail}
            onChange={(e) => { setPage(1); setHasEmail(e.target.value); }}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs"
          >
            <option value="">Email: Any</option>
            <option value="true">Has email</option>
            <option value="false">Missing email</option>
          </select>
          <div className="hidden items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 md:flex">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              title="Table view"
              className={`rounded-md p-1.5 ${viewMode === "table" ? "bg-white text-[#1B365D] shadow-2xs" : "text-slate-400"}`}
            >
              <LayoutList className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("cards")}
              title="Card view"
              className={`rounded-md p-1.5 ${viewMode === "cards" ? "bg-white text-[#1B365D] shadow-2xs" : "text-slate-400"}`}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Bulk Action Bar */}
      {selectedIds.length > 0 ? (
        <div className="sticky top-14 z-20 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#0F766E]/30 bg-[#0F1E33] px-4 py-2.5 text-xs text-white shadow-lg">
          <span className="font-semibold">
            {selectedIds.length} lead{selectedIds.length === 1 ? "" : "s"} selected
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setBulkSendOpen(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1.5 font-semibold hover:bg-blue-500"
            >
              <MailPlus className="h-3.5 w-3.5" /> Bulk Send
            </button>
            <button
              type="button"
              onClick={() => {
                setRescrapeScope("selected");
                setRescrapeOpen(true);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-[#0F766E] px-2.5 py-1.5 font-semibold hover:bg-[#0b5c56]"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Re-scrape Selected
            </button>
            <button
              type="button"
              onClick={() => void handleCopyBulkEmails()}
              className="inline-flex items-center gap-1 rounded-lg bg-white/15 px-2.5 py-1.5 font-medium hover:bg-white/25"
            >
              <Copy className="h-3.5 w-3.5" /> Copy Emails
            </button>
            <button
              type="button"
              onClick={() => void handleBulkLabel("qualified")}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 font-semibold hover:bg-emerald-500"
            >
              <ThumbsUp className="h-3.5 w-3.5" /> Qualify
            </button>
            <button
              type="button"
              onClick={() => void handleBulkLabel("disqualified")}
              className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1.5 font-semibold hover:bg-rose-500"
            >
              <ThumbsDown className="h-3.5 w-3.5" /> Disqualify
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="rounded-lg px-2 py-1.5 text-slate-300 hover:bg-white/10 hover:text-white"
            >
              Clear
            </button>
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">{error}</div>
      ) : null}

      {/* Main Content: Mobile Cards OR Desktop Table/Cards */}
      {loading && items.length === 0 ? (
        <ListRowsSkeleton rows={7} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Users}
          title="No matching leads found"
          description="Try clearing a quick filter or search term, or run a fresh pipeline update from the Overview dashboard."
          action={
            <button
              type="button"
              onClick={() => { setQuickFilter(""); setCountry(""); setMlTier(""); setHasEmail(""); setSearchInput(""); }}
              className="rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white"
            >
              Reset All Filters
            </button>
          }
        />
      ) : (
        <div
          ref={tableTopRef}
          style={{ overflowAnchor: "none" }}
          className={`scroll-mt-20 space-y-3 transition-opacity duration-150 ${loading ? "opacity-65" : "opacity-100"}`}
        >
          <div className="flex items-center justify-end">
            <RefreshingPill show={loading && items.length > 0} />
          </div>
          {/* Card View (always on mobile < md, toggleable on desktop) */}
          <div className={viewMode === "cards" ? "grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3" : "grid grid-cols-1 gap-3 md:hidden"}>
            {items.map((b) => (
              <div
                key={b.id}
                className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-2xs transition hover:border-slate-300"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(b.id)}
                        onChange={() =>
                          setSelectedIds((prev) =>
                            prev.includes(b.id) ? prev.filter((x) => x !== b.id) : [...prev, b.id]
                          )
                        }
                        className="h-3.5 w-3.5 accent-[#0F766E]"
                      />
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#1B365D]/10 text-[11px] font-bold text-[#1B365D]">
                        {avatarInitials(b.company_name)}
                      </span>
                      <div className="min-w-0">
                        <button
                          type="button"
                          onClick={() => void openDetail(b.id)}
                          title={b.company_name}
                          className="block w-full truncate text-left text-xs font-bold text-[#1B365D] hover:underline"
                        >
                          {b.company_name}
                        </button>
                        <p className="truncate text-[10.5px] text-slate-500">
                          {b.country} · {b.industry_sector}
                        </p>
                      </div>
                    </div>
                    {b.ml_fit_prob !== null ? (
                      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-bold ring-1 ring-inset ${tierBadgeClass(b.ml_tier)}`}>
                        {b.ml_tier} · {Math.round(b.ml_fit_prob * 100)}%
                      </span>
                    ) : (
                      <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">
                        Rule {b.fit_score_rule}
                      </span>
                    )}
                  </div>

                  {/* Flags */}
                  <div className="mt-2.5 flex flex-wrap gap-1">
                    {b.contact_name_hint ? (
                      <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold text-blue-700">
                        👤 {b.contact_name_hint}
                      </span>
                    ) : null}
                    {b.product_form_cue ? (
                      <span className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-medium text-[#0F766E]">
                        {b.product_form_cue}
                      </span>
                    ) : null}
                    {b.foreign_phone_flag ? (
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                        Foreign HQ
                      </span>
                    ) : null}
                    {b.possible_duplicate ? (
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                        Possible Dup
                      </span>
                    ) : null}
                    {b.email_domain_mismatch ? (
                      <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                        Email Typo?
                      </span>
                    ) : null}
                    {b.is_noise_suspect ? (
                      <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                        Noise Suspect
                      </span>
                    ) : null}
                  </div>

                  {/* Contact rows with instant copy */}
                  <div className="mt-3 space-y-1.5 text-[11px]">
                    {b.email ? (
                      <div className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5">
                        <a href={b.email_href || `mailto:${b.email}`} className="truncate font-medium text-slate-800 hover:text-[#0F766E]">
                          {b.email}
                        </a>
                        <CopyButton value={b.email} label="Copy" iconOnly title="Copy email" />
                      </div>
                    ) : null}
                    {parsePhoneList(b.phone).map((ph) => (
                      <div key={ph} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5">
                        <a
                          href={`tel:${ph.replace(/[^\d+]/g, "")}`}
                          className="inline-flex min-w-0 items-center gap-1.5 truncate text-slate-700 hover:text-[#0F766E] tabular-nums"
                        >
                          <Phone className="h-3 w-3 shrink-0 text-slate-400" />
                          <span className="truncate">{ph}</span>
                        </a>
                        <CopyButton value={ph} iconOnly title={`Copy ${ph}`} toastMessage={`Copied ${ph}`} />
                      </div>
                    ))}
                  </div>
                </div>

                {/* Action Footer */}
                <div className="mt-3 flex flex-wrap items-center justify-between gap-1.5 border-t border-slate-100 pt-2.5">
                  <div className="flex flex-wrap items-center gap-1">
                    <button
                      type="button"
                      onClick={() =>
                        setEmailDraftBuyer({
                          id: b.id,
                          company_name: b.company_name,
                          country: b.country,
                          email: b.email,
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[10.5px] font-semibold text-[#1B365D] hover:bg-blue-100"
                      title="Open default email draft (with AI Generate)"
                    >
                      <MailPlus className="h-3 w-3" /> Email Draft
                    </button>
                    {b.whatsapp_url ? (
                      <button
                        type="button"
                        onClick={() => void handleOpenWaDraft(b)}
                        className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-[10.5px] font-semibold text-emerald-700 hover:bg-emerald-100"
                      >
                        <MessageCircle className="h-3 w-3" /> WA Draft
                      </button>
                    ) : null}
                    {b.website_url ? (
                      <a
                        href={b.website_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[10.5px] font-medium text-slate-600 hover:bg-slate-50"
                      >
                        <ExternalLink className="h-3 w-3" /> Site
                      </a>
                    ) : null}
                    <CopyButton value={fullContactSnippet(b)} iconOnly title="Copy full contact card" toastMessage={`Copied contact card for ${b.company_name}`} />
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => void handleLabel(b.id, "qualified")}
                      className={`rounded-md p-1.5 ${b.human_label === "qualified" ? "bg-emerald-100 text-emerald-700" : "text-slate-400 hover:bg-slate-100"}`}
                      title="Mark Qualified"
                    >
                      <ThumbsUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleLabel(b.id, "disqualified")}
                      className={`rounded-md p-1.5 ${b.human_label === "disqualified" ? "bg-rose-100 text-rose-700" : "text-slate-400 hover:bg-slate-100"}`}
                      title="Mark Disqualified"
                    >
                      <ThumbsDown className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {/* Desktop Table View */}
          <div className={viewMode === "table" ? "hidden overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs md:block" : "hidden"}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[980px] table-fixed text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="w-9 px-3 py-3">
                      <input type="checkbox" checked={allVisibleSelected} onChange={toggleAllVisible} className="h-3.5 w-3.5 accent-[#0F766E]" />
                    </th>
                    <th className="w-[29%] px-3 py-3">
                      <button type="button" onClick={() => toggleSort("company_name")} className="inline-flex items-center gap-1 hover:text-slate-800">
                        Company <ArrowUpDown className="h-3 w-3" />
                      </button>
                    </th>
                    <th className="w-[14%] px-3 py-3">
                      <button type="button" onClick={() => toggleSort("country")} className="inline-flex items-center gap-1 hover:text-slate-800">
                        Country <ArrowUpDown className="h-3 w-3" />
                      </button>
                    </th>
                    <th className="w-[27%] px-3 py-3">Direct Contact Shortcuts</th>
                    <th className="w-[11%] px-3 py-3">
                      <button type="button" onClick={() => toggleSort("ml_fit_prob")} className="inline-flex items-center gap-1 hover:text-slate-800">
                        Score <ArrowUpDown className="h-3 w-3" />
                      </button>
                    </th>
                    <th className="w-[9%] px-3 py-3">Status</th>
                    <th className="w-[10%] px-3 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {items.map((b) => (
                    <tr key={b.id} className="group transition hover:bg-slate-50/80">
                      <td className="px-3 py-3 align-top">
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(b.id)}
                          onChange={() =>
                            setSelectedIds((prev) =>
                              prev.includes(b.id) ? prev.filter((x) => x !== b.id) : [...prev, b.id]
                            )
                          }
                          className="mt-1 h-3.5 w-3.5 accent-[#0F766E]"
                        />
                      </td>
                      <td className="overflow-hidden px-3 py-3 align-top">
                        <div className="flex min-w-0 items-start gap-2.5">
                          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#1B365D]/10 text-[10.5px] font-bold text-[#1B365D]">
                            {avatarInitials(b.company_name)}
                          </span>
                          <div className="min-w-0 flex-1 overflow-hidden">
                            <button
                              type="button"
                              onClick={() => void openDetail(b.id)}
                              title={b.company_name}
                              className="block w-full truncate text-left font-bold text-[#1B365D] hover:underline"
                            >
                              {b.company_name}
                            </button>
                            <p className="truncate text-[10.5px] text-slate-500">{b.industry_sector}</p>
                            <div className="mt-1 flex flex-wrap items-center gap-1">
                              {b.website_url ? (
                                <a href={b.website_url} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-0.5 truncate text-[10.5px] text-blue-700 hover:underline">
                                  <span className="truncate">{b.website_label}</span> <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                                </a>
                              ) : null}
                              {b.entity_verified ? (
                                <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1 py-0 text-[9.5px] font-semibold text-emerald-700">
                                  <ShieldCheck className="h-2.5 w-2.5" /> LEI
                                </span>
                              ) : null}
                              {b.foreign_phone_flag ? (
                                <span className="rounded bg-amber-50 px-1.5 py-0 text-[9.5px] font-semibold text-amber-800">Foreign HQ</span>
                              ) : null}
                              {b.possible_duplicate ? (
                                <span className="rounded bg-amber-50 px-1.5 py-0 text-[9.5px] font-semibold text-amber-800">Dup?</span>
                              ) : null}
                              {b.is_noise_suspect ? (
                                <span className="rounded bg-rose-50 px-1.5 py-0 text-[9.5px] font-semibold text-rose-700">Noise?</span>
                              ) : null}
                              {b.bonus_overlap ? (
                                <span className="rounded bg-violet-50 px-1.5 py-0 text-[9.5px] font-semibold text-violet-700">Bonus</span>
                              ) : null}
                              {b.has_enrichment ? (
                                <span className="rounded bg-teal-50 px-1.5 py-0 text-[9.5px] font-semibold text-[#0F766E]">Enriched</span>
                              ) : null}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3 align-top">
                        <p className="font-medium text-slate-800">{b.country}</p>
                        <StatusPill status={b.website_status || "Unknown"} className="mt-1 text-[9.5px]" />
                      </td>
                      <td className="px-3 py-3 align-top">
                        <div className="space-y-1">
                          {b.email ? (
                            <div className="flex items-center gap-1.5">
                              <Mail className="h-3 w-3 shrink-0 text-slate-400" />
                              <a href={b.email_href || `mailto:${b.email}`} className="max-w-[200px] truncate font-medium text-slate-800 hover:text-[#0F766E]">
                                {b.email}
                              </a>
                              <CopyButton value={b.email} iconOnly title="Copy email" toastMessage={`Copied ${b.email}`} />
                              {b.email_mx_valid === true ? (
                                <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600" aria-label="MX Valid" />
                              ) : b.email_mx_valid === false ? (
                                <span className="rounded bg-rose-50 px-1 text-[9px] font-bold text-rose-600">Bad MX</span>
                              ) : null}
                              {b.contact_name_hint ? (
                                <span className="rounded bg-blue-50 px-1 text-[9.5px] font-semibold text-blue-700">
                                  {b.contact_name_hint}
                                </span>
                              ) : null}
                            </div>
                          ) : (
                            <span className="text-[11px] text-slate-400">No email</span>
                          )}
                          {b.email_domain_mismatch ? (
                            <p className="text-[10px] font-semibold text-rose-600">{b.email_typo_suggestion}</p>
                          ) : null}
                          <div className="flex flex-wrap items-center gap-1.5">
                            {parsePhoneList(b.phone).map((ph) => (
                              <span
                                key={ph}
                                className="inline-flex items-center gap-1 rounded bg-slate-50 px-1.5 py-0.5 text-[10.5px] text-slate-700 tabular-nums"
                              >
                                <Phone className="h-2.5 w-2.5 shrink-0 text-slate-400" />
                                <a href={`tel:${ph.replace(/[^\d+]/g, "")}`} className="hover:text-[#0F766E]">
                                  {ph}
                                </a>
                                <CopyButton value={ph} iconOnly title={`Copy ${ph}`} toastMessage={`Copied ${ph}`} />
                              </span>
                            ))}
                            {b.whatsapp_url ? (
                              <button
                                type="button"
                                onClick={() => void handleOpenWaDraft(b)}
                                className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 hover:bg-emerald-100"
                              >
                                <MessageCircle className="h-2.5 w-2.5" /> WA Draft
                              </button>
                            ) : null}
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3 align-top">
                        {b.ml_fit_prob !== null ? (
                          <div className="space-y-1">
                            <span className={`inline-flex rounded-full px-2 py-0.5 text-[10.5px] font-bold ring-1 ring-inset tabular-nums ${tierBadgeClass(b.ml_tier)}`}>
                              Tier {b.ml_tier} · {Math.round(b.ml_fit_prob * 100)}%
                            </span>
                            <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-100">
                              <div className="h-full rounded-full bg-[#0F766E]" style={{ width: `${Math.round(b.ml_fit_prob * 100)}%` }} />
                            </div>
                          </div>
                        ) : (
                          <span className="text-[11px] font-medium text-slate-500 tabular-nums">Rule: {b.fit_score_rule}</span>
                        )}
                      </td>
                      <td className="px-3 py-3 align-top">
                        <StatusPill status={b.outreach_status} />
                        {b.human_label ? (
                          <p className={`mt-1 text-[10px] font-semibold uppercase ${b.human_label === "qualified" ? "text-emerald-700" : "text-rose-600"}`}>
                            {b.human_label}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-3 py-3 text-right align-top">
                        <div className="inline-flex items-center gap-0.5">
                          <button
                            type="button"
                            onClick={() =>
                              setEmailDraftBuyer({
                                id: b.id,
                                company_name: b.company_name,
                                country: b.country,
                                email: b.email,
                              })
                            }
                            title="Open default email draft (with AI Generate)"
                            className="rounded-md p-1.5 text-[#1B365D] transition hover:bg-blue-50 hover:text-[#0F766E]"
                          >
                            <MailPlus className="h-3.5 w-3.5" />
                          </button>
                          <CopyButton
                            value={fullContactSnippet(b)}
                            iconOnly
                            title="Copy full contact card"
                            toastMessage={`Copied contact card for ${b.company_name}`}
                          />
                          <button
                            type="button"
                            onClick={() => void handleLabel(b.id, "qualified")}
                            title="Mark Qualified (ML)"
                            className={`rounded-md p-1.5 transition ${b.human_label === "qualified" ? "bg-emerald-100 text-emerald-700" : "text-slate-400 hover:bg-slate-100 hover:text-emerald-700"}`}
                          >
                            <ThumbsUp className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleLabel(b.id, "disqualified")}
                            title="Mark Disqualified (ML)"
                            className={`rounded-md p-1.5 transition ${b.human_label === "disqualified" ? "bg-rose-100 text-rose-700" : "text-slate-400 hover:bg-slate-100 hover:text-rose-700"}`}
                          >
                            <ThumbsDown className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Pagination Footer */}
          <div className="flex flex-col items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600 sm:flex-row">
            <div className="flex items-center gap-2">
              <span className="tabular-nums">
                Page <strong>{page}</strong> of <strong>{pages}</strong> ({total} leads)
              </span>
              <select
                aria-label="Leads per page"
                value={limit}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  setLimit(next);
                  setPage(1);
                  try { window.localStorage.setItem("sb_leads_page_size", String(next)); } catch { /* ignore */ }
                }}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 text-xs"
              >
                <option value={25}>25 / page</option>
                <option value={50}>50 / page</option>
                <option value={100}>100 / page</option>
              </select>
            </div>
            <div className="flex gap-2">
              <button
                disabled={page <= 1}
                onClick={() => {
                  setPage((p) => p - 1);
                  tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1 font-medium hover:bg-slate-50 disabled:opacity-40"
              >
                Prev
              </button>
              <button
                disabled={page >= pages}
                onClick={() => {
                  setPage((p) => p + 1);
                  tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1 font-medium hover:bg-slate-50 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Tabbed Buyer Dossier Drawer */}
      {selected ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/50" onClick={() => setSelected(null)}>
          <div className="flex h-dvh w-full max-w-lg flex-col overflow-hidden bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="border-b border-slate-200 p-5">
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-start gap-3">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#1B365D] to-[#0F766E] text-xs font-bold text-white">
                    {avatarInitials(selected.company_name)}
                  </span>
                  <div className="min-w-0">
                    <h2 className="truncate text-base font-bold text-slate-900">{selected.company_name}</h2>
                    <p className="text-xs text-slate-500">{selected.country} · {selected.industry_sector}</p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      <StatusPill status={selected.website_status || "Unknown"} />
                      <StatusPill status={selected.outreach_status} />
                      {selected.ml_tier ? (
                        <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-bold ring-1 ring-inset ${tierBadgeClass(selected.ml_tier)}`}>
                          Tier {selected.ml_tier} · {Math.round((selected.ml_fit_prob || 0) * 100)}%
                        </span>
                      ) : null}
                    </div>
                  </div>
                </div>
                <button type="button" onClick={() => setSelected(null)} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700">
                  <X className="h-4.5 w-4.5" />
                </button>
              </div>

              {/* Quick Drawer Shortcuts */}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {selected.email ? <CopyButton value={selected.email} label="Copy Email" /> : null}
                <CopyButton value={fullContactSnippet(selected)} label="Copy Card" toastMessage="Full contact card copied" />
                <button
                  type="button"
                  onClick={() => void handleEnrich(selected.id)}
                  disabled={enrichBusy}
                  className="inline-flex items-center gap-1 rounded-md border border-teal-200 bg-teal-50 px-2 py-1 text-[11px] font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-60"
                >
                  {enrichBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <ScanSearch className="h-3 w-3" />}
                  {selected.enrichment ? "Re-Research Site" : "AI Site Research"}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setEmailDraftBuyer({
                      id: selected.id,
                      company_name: selected.company_name,
                      country: selected.country,
                      email: selected.email,
                    })
                  }
                  className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-semibold text-[#1B365D] hover:bg-blue-100"
                >
                  <MailPlus className="h-3 w-3" /> Email Draft
                </button>
                {selected.whatsapp_url ? (
                  <button
                    type="button"
                    onClick={() => void handleOpenWaDraft(selected)}
                    className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100"
                  >
                    <MessageCircle className="h-3 w-3" /> WA Draft
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => setEditMode((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                >
                  <Edit3 className="h-3 w-3" /> {editMode ? "Cancel Edit" : "Edit"}
                </button>
              </div>

              <div className="mt-4 flex gap-1 border-b border-transparent">
                {(["overview", "contacts", "ml", "history"] as const).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setDrawerTab(tab)}
                    className={`rounded-lg px-3 py-1.5 text-[11px] font-semibold capitalize transition ${
                      drawerTab === tab ? "bg-[#1B365D] text-white" : "text-slate-500 hover:bg-slate-100"
                    }`}
                  >
                    {tab === "ml" ? "ML & Fit" : tab}
                  </button>
                ))}
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-5 text-xs">
              {drawerTab === "overview" ? (
                <div className="space-y-4">
                  {editMode ? (
                    <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                      <p className="font-bold text-slate-800">Fix Company Name / Contact Details</p>
                      <input value={editForm.company_name} onChange={(e) => setEditForm({ ...editForm, company_name: e.target.value })} placeholder="Company name" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                      <input value={editForm.industry_sector} onChange={(e) => setEditForm({ ...editForm, industry_sector: e.target.value })} placeholder="Sector" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                      <input value={editForm.primary_email} onChange={(e) => setEditForm({ ...editForm, primary_email: e.target.value })} placeholder="Email" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                      <div className="grid grid-cols-2 gap-2">
                        <input value={editForm.primary_phone} onChange={(e) => setEditForm({ ...editForm, primary_phone: e.target.value })} placeholder="Phone" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                        <input value={editForm.primary_whatsapp} onChange={(e) => setEditForm({ ...editForm, primary_whatsapp: e.target.value })} placeholder="WhatsApp" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                      </div>
                      <textarea rows={3} value={editForm.buyer_fit_notes} onChange={(e) => setEditForm({ ...editForm, buyer_fit_notes: e.target.value })} placeholder="Notes" className="w-full rounded-lg border bg-white px-3 py-1.5" />
                      <button type="button" onClick={() => void handleSaveEdit()} className="inline-flex items-center gap-1 rounded-lg bg-[#0F766E] px-3 py-1.5 font-semibold text-white">
                        <Save className="h-3.5 w-3.5" /> Save Changes
                      </button>
                    </div>
                  ) : null}

                  {selected.enrichment ? (
                    <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-3.5">
                      <p className="flex items-center gap-1.5 font-bold text-[#0F766E]">
                        <ScanSearch className="h-3.5 w-3.5" />
                        Personalization Brief ({selected.enrichment.fetched_live ? "Live Crawl" : "Metadata"})
                      </p>
                      <p className="mt-1.5 rounded-lg bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-800 italic">
                        &ldquo;{selected.enrichment.icebreaker}&rdquo;
                      </p>
                      <ul className="mt-2 space-y-1 text-[11px] text-slate-700">
                        {selected.enrichment.bullets.map((bl, idx) => (
                          <li key={idx}>• {bl}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <div>
                    <p className="font-bold text-slate-800">Audit Notes</p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {(selected.buyer_fit_notes || "No notes")
                        .split("|")
                        .map((p) => p.trim())
                        .filter(Boolean)
                        .map((p, i) => (
                          <span key={i} className={`rounded-md px-2 py-1 text-[11px] font-medium ${p.toLowerCase().includes("foreign") || p.toLowerCase().includes("duplicate") || p.toLowerCase().includes("small-pack") ? "bg-amber-50 text-amber-800 ring-1 ring-amber-200" : "bg-slate-100 text-slate-700"}`}>
                            {p}
                          </span>
                        ))}
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2.5">
                    {selected.website_url ? (
                      <a href={selected.website_url} target="_blank" rel="noreferrer" className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 font-medium text-blue-700 hover:bg-slate-50">
                        <span>Website</span> <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    ) : null}
                    {selected.contact_page_url ? (
                      <a href={selected.contact_page_url} target="_blank" rel="noreferrer" className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 font-medium text-blue-700 hover:bg-slate-50">
                        <span>Contact Page</span> <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    ) : null}
                    {selected.verification_source_url ? (
                      <a href={selected.verification_source_url} target="_blank" rel="noreferrer" className="col-span-2 flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 font-medium text-[#0F766E] hover:bg-teal-50/40">
                        <span className="truncate">Source: {selected.verification_source_label || selected.verification_source_url}</span>
                        <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                      </a>
                    ) : null}
                  </div>
                </div>
              ) : null}

              {drawerTab === "contacts" ? (
                <div className="space-y-2">
                  {selected.contacts?.length ? (
                    selected.contacts.map((c) => (
                      <div key={c.id} className="flex items-start justify-between gap-2 rounded-xl border border-slate-200 p-3">
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9.5px] font-bold uppercase text-slate-600">{c.type}</span>
                            {c.role_hint ? <span className="text-[10px] font-semibold text-[#0F766E]">{c.role_hint}</span> : null}
                            {c.mx_valid === true ? <span className="text-[10px] font-semibold text-emerald-700">✓ MX valid</span> : c.mx_valid === false ? <span className="text-[10px] font-semibold text-rose-600">✗ MX invalid</span> : null}
                          </div>
                          <p className="mt-1 break-all font-semibold text-slate-900">{c.value}</p>
                          {c.mx_hosts ? <p className="mt-0.5 text-[10px] text-slate-500">MX: {c.mx_hosts}</p> : null}
                        </div>
                        <CopyButton value={c.value} iconOnly />
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-500">No extra contact rows stored.</p>
                  )}
                </div>
              ) : null}

              {drawerTab === "ml" ? (
                selected.ml_explanation ? (
                  <div className="space-y-4">
                    <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-4">
                      <p className="font-bold text-[#0F766E]">
                        {selected.ml_explanation.model} · {Math.round(selected.ml_explanation.probability * 100)}% (Tier {selected.ml_explanation.tier})
                      </p>
                      <div className="mt-3 space-y-2">
                        <p className="text-[10.5px] font-bold uppercase text-emerald-800">Positive Signals</p>
                        {selected.ml_explanation.top_positive.map((f) => (
                          <div key={f.feature}>
                            <div className="flex justify-between text-[11px]">
                              <span>{f.label}</span>
                              <span className="font-semibold text-emerald-700 tabular-nums">+{f.impact}</span>
                            </div>
                            <div className="mt-0.5 h-1.5 w-full rounded-full bg-emerald-100">
                              <div className="h-full rounded-full bg-emerald-600" style={{ width: `${Math.min(100, Math.abs(f.impact) * 65)}%` }} />
                            </div>
                          </div>
                        ))}
                        <p className="pt-2 text-[10.5px] font-bold uppercase text-rose-800">Negative Signals</p>
                        {selected.ml_explanation.top_negative.map((f) => (
                          <div key={f.feature}>
                            <div className="flex justify-between text-[11px]">
                              <span>{f.label}</span>
                              <span className="font-semibold text-rose-700 tabular-nums">{f.impact}</span>
                            </div>
                            <div className="mt-0.5 h-1.5 w-full rounded-full bg-rose-100">
                              <div className="h-full rounded-full bg-rose-500" style={{ width: `${Math.min(100, Math.abs(f.impact) * 65)}%` }} />
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : (
                  <p className="text-slate-500">Not scored by ML yet. Train &amp; score from ML Studio.</p>
                )
              ) : null}

              {drawerTab === "history" ? (
                <div className="space-y-2">
                  {selected.history?.length ? (
                    selected.history.map((h, i) => (
                      <div key={i} className="rounded-lg border border-slate-200 p-3">
                        <div className="flex justify-between text-[10.5px] text-slate-500">
                          <span className="font-mono">{h.job_id}</span>
                          <span>{h.recorded_at}</span>
                        </div>
                        <p className="mt-1 font-medium text-slate-800">{h.website_status} · {h.primary_email || "no email"}</p>
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-500">No historical run snapshots recorded yet.</p>
                  )}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      {/* Noise Cleanup Preview Modal */}
      {cleanupModal ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setCleanupModal(null)}>
          <div className="flex max-h-[85dvh] w-full max-w-2xl flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b p-5">
              <div>
                <h2 className="text-base font-bold text-slate-900">
                  {cleanupModal.applied ? "Cleanup Complete" : "Noise & Hygiene Cleanup Preview"}
                </h2>
                <p className="text-xs text-slate-500">
                  {cleanupModal.applied ? (
                    <>
                      Successfully updated the database and refreshed the table.
                    </>
                  ) : (
                    <>
                      Will remove <strong>{cleanupModal.deleted_count}</strong> noisy rows, fix <strong>{cleanupModal.renamed_count}</strong> SEO/HTML names, dedupe <strong>{cleanupModal.notes_deduped_count || 0}</strong> repeated note tags.
                    </>
                  )}
                </p>
              </div>
              <button type="button" onClick={() => setCleanupModal(null)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-5 text-xs">
              {cleanupModal.error ? (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
                  <strong>Cleanup error:</strong> {cleanupModal.error}
                </div>
              ) : null}
              {cleanupModal.applied ? (
                <div className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-emerald-900">
                  <div className="flex items-center gap-2 text-sm font-bold">
                    <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                    Database cleanup finished!
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                    <div className="rounded-lg bg-white p-2.5 text-center ring-1 ring-emerald-200/70">
                      <p className="text-lg font-bold text-rose-600 tabular-nums">{cleanupModal.deleted_count}</p>
                      <p className="text-[10px] text-slate-500">Removed</p>
                    </div>
                    <div className="rounded-lg bg-white p-2.5 text-center ring-1 ring-emerald-200/70">
                      <p className="text-lg font-bold text-[#1B365D] tabular-nums">{cleanupModal.renamed_count}</p>
                      <p className="text-[10px] text-slate-500">Renamed</p>
                    </div>
                    <div className="rounded-lg bg-white p-2.5 text-center ring-1 ring-emerald-200/70">
                      <p className="text-lg font-bold text-[#0F766E] tabular-nums">{cleanupModal.notes_deduped_count || 0}</p>
                      <p className="text-[10px] text-slate-500">Notes Deduped</p>
                    </div>
                    <div className="rounded-lg bg-white p-2.5 text-center ring-1 ring-emerald-200/70">
                      <p className="text-lg font-bold text-slate-700 tabular-nums">{cleanupModal.contact_pages_cleaned}</p>
                      <p className="text-[10px] text-slate-500">Bad Links Fixed</p>
                    </div>
                  </div>
                </div>
              ) : cleanupModal.preview.length > 0 ? (
                <div>
                  <p className="mb-1.5 font-bold text-rose-700">Rows to Remove ({cleanupModal.deleted_count})</p>
                  <div className="space-y-1">
                    {cleanupModal.preview.map((p) => (
                      <div key={p.id} className="flex items-center justify-between gap-2 rounded-lg border border-rose-100 bg-rose-50/60 px-3 py-1.5">
                        <span className="font-semibold text-slate-800">{p.company_name} <span className="font-normal text-slate-500">({p.country})</span></span>
                        <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-rose-700">{p.reason}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <p className="rounded-lg bg-emerald-50 p-3 text-emerald-800">No noisy rows detected — database looks clean!</p>
              )}

              {cleanupModal.rename_preview?.length ? (
                <div>
                  <p className="mb-1.5 font-bold text-[#1B365D]">Company Names to Clean</p>
                  <div className="space-y-1">
                    {cleanupModal.rename_preview.map((r) => (
                      <div key={r.id} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px]">
                        <span className="text-slate-500 line-through">{r.from}</span> → <span className="font-bold text-slate-900">{r.to}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
            <div className="flex justify-end gap-2 border-t p-4">
              {cleanupModal.applied ? (
                <button
                  type="button"
                  onClick={() => setCleanupModal(null)}
                  className="rounded-lg bg-[#0F766E] px-5 py-2 text-xs font-semibold text-white hover:bg-[#0b5c56]"
                >
                  Done
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={cleanupBusy}
                    onClick={() => setCleanupModal(null)}
                    className="rounded-lg border px-4 py-2 text-xs font-medium disabled:opacity-50"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={cleanupBusy || (cleanupModal.deleted_count === 0 && cleanupModal.renamed_count === 0 && (cleanupModal.notes_deduped_count || 0) === 0)}
                    onClick={() => void handleApplyCleanup()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-45"
                  >
                    {cleanupBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                    {cleanupBusy ? "Applying…" : "Apply Cleanup"}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      ) : null}

      {/* Duplicates Modal */}
      {dupModal ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setDupModal(null)}>
          <div className="flex max-h-[85dvh] w-full max-w-2xl flex-col rounded-2xl border bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b p-5">
              <div>
                <h2 className="text-base font-bold text-slate-900">Duplicate &amp; Cross-Country Domain Audit</h2>
                <p className="text-xs text-slate-500">{dupModal.groups.length} group(s) sharing domains or flagged in audit notes.</p>
              </div>
              <button type="button" onClick={() => setDupModal(null)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain p-5 text-xs">
              {dupModal.groups.length === 0 ? (
                <p className="rounded-lg bg-emerald-50 p-4 text-emerald-800">No duplicate groups detected.</p>
              ) : (
                dupModal.groups.map((g) => (
                  <div key={g.key} className="rounded-xl border border-amber-200 bg-amber-50/40 p-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-900">{g.key === "note-flagged" ? "Note-Flagged Pairs" : g.key}</span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                        {g.count} rows · {g.countries.join(", ")}
                      </span>
                    </div>
                    <div className="mt-2 space-y-1">
                      {g.items.map((it) => (
                        <div key={it.id} className="flex items-center justify-between rounded-lg bg-white px-2.5 py-1.5 text-[11px]">
                          <span><strong>{it.company_name}</strong> · {it.country} · {it.email || "no email"}</span>
                          <button type="button" onClick={() => { setDupModal(null); void openDetail(it.id); }} className="text-[#0F766E] hover:underline">Open</button>
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      ) : null}

      {/* WhatsApp Opener Modal */}
      {waModal ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setWaModal(null)}>
          <div className="w-full max-w-md rounded-2xl border bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-sm font-bold text-slate-900">WhatsApp Direct Opener</h2>
                <p className="text-[11px] text-slate-500">{waModal.company} · {waModal.whatsapp_number}</p>
              </div>
              <button type="button" onClick={() => setWaModal(null)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs leading-relaxed text-slate-800 whitespace-pre-wrap">
              {waModal.message}
            </div>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <CopyButton value={waModal.message} label="Copy Message" />
              {waModal.wa_url ? (
                <a
                  href={waModal.wa_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  <ClipboardList className="h-3.5 w-3.5" /> Open WhatsApp Web
                </a>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
      <QuickEmailDraftModal
        buyer={emailDraftBuyer}
        onClose={() => setEmailDraftBuyer(null)}
        onSent={() => void load()}
      />
      <BulkSendModal
        open={bulkSendOpen}
        buyers={items.filter((b) => selectedIds.includes(b.id))}
        onClose={() => setBulkSendOpen(false)}
        onComplete={() => void load()}
      />
      <RescrapeIssuesModal
        open={rescrapeOpen}
        passcode={passcode}
        selectedIds={selectedIds}
        initialScope={rescrapeScope}
        issueCount={health?.site_issues}
        onClose={() => setRescrapeOpen(false)}
        onComplete={(summary) => {
          if (summary) {
            notify(`Re-scrape finished: ${summary.fixed} fixed, ${summary.sheets_updated} Sheet row(s) updated.`, "success");
          }
          void load();
        }}
      />
    </main>
  );
}
