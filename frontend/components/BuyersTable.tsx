// frontend/components/BuyersTable.tsx
"use client";

import { useMemo, useRef, useState } from "react";
import {
  ArrowUpDown,
  Check,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  Mail,
  MessageCircle,
  Phone,
  Search,
  ShieldCheck,
  Bot,
} from "lucide-react";
import { downloadBuyersCsv, triggerBlobDownload } from "@/lib/downloads";
import type { BuyerRow } from "@/lib/types";

interface BuyersTableProps {
  buyers: BuyerRow[];
  onNotify?: (message: string) => void;
  onVerifyWithAi?: (buyer: BuyerRow) => void;
}

type SortField = "default" | "company" | "country" | "status" | "contacts";
type CrmStage = "New" | "Contacted" | "Quoted" | "Sample Sent";

const CRM_STAGES: CrmStage[] = ["New", "Contacted", "Quoted", "Sample Sent"];
const CRM_STORAGE_KEY = "sb_buyer_crm_stages";
const PAGE_SIZE_STORAGE_KEY = "sb_dashboard_page_size";
const PAGE_SIZE_OPTIONS = [25, 50, 100] as const;

function loadPageSize(): number {
  if (typeof window === "undefined") return 50;
  try {
    const raw = Number(window.localStorage.getItem(PAGE_SIZE_STORAGE_KEY));
    return PAGE_SIZE_OPTIONS.includes(raw as (typeof PAGE_SIZE_OPTIONS)[number]) ? raw : 50;
  } catch {
    return 50;
  }
}

function loadCrmStages(): Record<string, CrmStage> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(CRM_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Record<string, CrmStage>) : {};
  } catch {
    return {};
  }
}

function getCrmBadgeClass(stage: CrmStage): string {
  if (stage === "Sample Sent") return "border-emerald-300 bg-emerald-50 text-emerald-800";
  if (stage === "Quoted") return "border-violet-300 bg-violet-50 text-violet-800";
  if (stage === "Contacted") return "border-blue-300 bg-blue-50 text-blue-800";
  return "border-slate-200 bg-white text-slate-600";
}

function contactScore(b: BuyerRow): number {
  return (b.email ? 2 : 0) + (b.whatsapp_url ? 2 : 0) + (b.phone ? 1 : 0) + (b.contact_page_url ? 1 : 0);
}

function statusRank(status: string): number {
  if (status.includes("VERIFIED")) return 3;
  if (status.includes("Bot-Protected") || status.includes("403")) return 2;
  return 1;
}

function getStatusBadge(status: string) {
  if (status.includes("VERIFIED")) {
    return "bg-emerald-50 text-emerald-700 ring-emerald-600/20";
  }
  if (status.includes("Bot-Protected") || status.includes("403")) {
    return "bg-amber-50 text-amber-800 ring-amber-600/20";
  }
  return "bg-rose-50 text-rose-700 ring-rose-600/20";
}

function getNoteBadgeClass(note: string) {
  const low = note.toLowerCase();
  if (low.includes("bonus")) {
    return "bg-violet-50 text-violet-700 ring-violet-600/20";
  }
  if (
    low.includes("foreign phone") ||
    low.includes("regional") ||
    low.includes("china-affiliated") ||
    low.includes("small-pack") ||
    low.includes("retail") ||
    low.includes("3rd-party") ||
    low.includes("unconfirmed")
  ) {
    return "bg-amber-50 text-amber-800 ring-amber-600/20";
  }
  if (low.includes("caustic") || low.includes("product match") || low.includes("bulk")) {
    return "bg-teal-50 text-[#0F766E] ring-teal-600/20";
  }
  return "bg-slate-100 text-slate-600 ring-slate-500/10";
}

export default function BuyersTable({ buyers, onNotify, onVerifyWithAi }: BuyersTableProps) {
  const [query, setQuery] = useState("");
  const [countryFilter, setCountryFilter] = useState("ALL");
  const [onlyDirectContact, setOnlyDirectContact] = useState(false);
  const [onlyWhatsapp, setOnlyWhatsapp] = useState(false);
  const [onlyVerified, setOnlyVerified] = useState(false);
  const [sortField, setSortField] = useState<SortField>("default");
  const [sortAsc, setSortAsc] = useState(true);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [crmStages, setCrmStages] = useState<Record<string, CrmStage>>(() => loadCrmStages());
  const [pageSize, setPageSize] = useState<number>(() => loadPageSize());
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const tableTopRef = useRef<HTMLElement | null>(null);

  const rowKey = (b: BuyerRow) => `${b.company_name}__${b.country}`;

  const changePageSize = (nextSize: number) => {
    const clamped = PAGE_SIZE_OPTIONS.includes(nextSize as (typeof PAGE_SIZE_OPTIONS)[number])
      ? nextSize
      : 50;
    setPageSize(clamped);
    setCurrentPage(1);
    try {
      window.localStorage.setItem(PAGE_SIZE_STORAGE_KEY, String(clamped));
    } catch {
      // Ignore storage errors
    }
  };

  const updateCrmStage = (companyName: string, stage: CrmStage) => {
    setCrmStages((prev) => {
      const next = { ...prev, [companyName]: stage };
      try {
        window.localStorage.setItem(CRM_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
    onNotify?.(`${companyName}: marked as ${stage}`);
  };

  const outreachActiveCount = useMemo(
    () => buyers.filter((b) => (crmStages[b.company_name] || "New") !== "New").length,
    [buyers, crmStages]
  );

  const countries = useMemo(
    () => Array.from(new Set(buyers.map((b) => b.country).filter(Boolean))),
    [buyers]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = buyers.filter((b) => {
      if (countryFilter !== "ALL" && b.country !== countryFilter) return false;
      if (onlyDirectContact && !(b.email || b.phone || b.whatsapp_url)) return false;
      if (onlyWhatsapp && !b.whatsapp_url) return false;
      if (onlyVerified && !b.website_status.includes("VERIFIED")) return false;
      if (!q) return true;
      return (
        b.company_name.toLowerCase().includes(q) ||
        b.country.toLowerCase().includes(q) ||
        b.industry_sector.toLowerCase().includes(q) ||
        b.buyer_fit_notes.toLowerCase().includes(q) ||
        b.email.toLowerCase().includes(q)
      );
    });

    if (sortField === "default") return list;

    return [...list].sort((a, b) => {
      let cmp = 0;
      if (sortField === "company") cmp = a.company_name.localeCompare(b.company_name);
      else if (sortField === "country") cmp = a.country.localeCompare(b.country);
      else if (sortField === "status") cmp = statusRank(b.website_status) - statusRank(a.website_status);
      else if (sortField === "contacts") cmp = contactScore(b) - contactScore(a);
      return sortAsc ? cmp : -cmp;
    });
  }, [buyers, query, countryFilter, onlyDirectContact, onlyWhatsapp, onlyVerified, sortField, sortAsc]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(currentPage, totalPages);
  const startIdx = (safePage - 1) * pageSize;
  const paginated = useMemo(
    () => filtered.slice(startIdx, startIdx + pageSize),
    [filtered, startIdx, pageSize]
  );

  const selectedBuyers = useMemo(
    () => filtered.filter((b) => selectedKeys.includes(rowKey(b))),
    [filtered, selectedKeys]
  );
  const allVisibleSelected = useMemo(
    () => paginated.length > 0 && paginated.every((b) => selectedKeys.includes(rowKey(b))),
    [paginated, selectedKeys]
  );
  const toggleSelect = (b: BuyerRow) => {
    const k = rowKey(b);
    setSelectedKeys((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k]));
  };
  const toggleAllVisible = () => {
    const keys = paginated.map(rowKey);
    if (allVisibleSelected) {
      setSelectedKeys((prev) => prev.filter((k) => !keys.includes(k)));
    } else {
      setSelectedKeys((prev) => Array.from(new Set([...prev, ...keys])));
    }
  };
  const applyBulkCrmStage = (stage: CrmStage) => {
    if (!selectedBuyers.length) return;
    setCrmStages((prev) => {
      const next = { ...prev };
      selectedBuyers.forEach((b) => {
        next[b.company_name] = stage;
      });
      try {
        window.localStorage.setItem(CRM_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
    onNotify?.(`Updated ${selectedBuyers.length} selected buyer(s) → ${stage}`);
  };
  const formatCard = (b: BuyerRow) =>
    [
      b.company_name,
      `${b.country} · ${b.industry_sector}`,
      b.email ? `Email: ${b.email}` : "",
      b.phone ? `Phone: ${b.phone.split("\n")[0]}` : "",
      b.whatsapp_label ? `WhatsApp: ${b.whatsapp_label.replace("WA · ", "")}` : "",
      b.website_url ? `Web: ${b.website_url}` : "",
    ]
      .filter(Boolean)
      .join(" | ");
  const exportSelectedCsv = () => {
    if (!selectedBuyers.length) return;
    downloadBuyersCsv(selectedBuyers, crmStages, "shubh_bhoomi_buyers_selected.csv");
    onNotify?.(`Exported ${selectedBuyers.length} selected buyer(s) to CSV.`);
  };
  const exportSelectedJson = () => {
    if (!selectedBuyers.length) return;
    const enriched = selectedBuyers.map((b) => ({
      ...b,
      crm_stage: crmStages[b.company_name] || "New",
    }));
    triggerBlobDownload(
      JSON.stringify(enriched, null, 2),
      "shubh_bhoomi_buyers_selected.json",
      "application/json;charset=utf-8;"
    );
    onNotify?.(`Exported ${selectedBuyers.length} selected buyer(s) to JSON.`);
  };

  const toggleSort = (field: SortField) => {
    setCurrentPage(1);
    if (sortField === field) {
      setSortAsc((prev) => !prev);
    } else {
      setSortField(field);
      setSortAsc(field === "company" || field === "country");
    }
  };

  const exportFilteredCsv = () => {
    if (!filtered.length) return;
    downloadBuyersCsv(filtered, crmStages, "shubh_bhoomi_buyers_filtered.csv");
    onNotify?.(`Exported ${filtered.length} buyer row${filtered.length === 1 ? "" : "s"} to CSV.`);
  };

  const exportFilteredJson = () => {
    if (!filtered.length) return;
    const enriched = filtered.map((b) => ({
      ...b,
      crm_stage: crmStages[b.company_name] || "New",
    }));
    triggerBlobDownload(
      JSON.stringify(enriched, null, 2),
      "shubh_bhoomi_buyers_filtered.json",
      "application/json;charset=utf-8;"
    );
    onNotify?.(`Exported ${filtered.length} buyer row${filtered.length === 1 ? "" : "s"} to JSON.`);
  };

  const filteredEmails = useMemo(
    () => Array.from(new Set(filtered.map((b) => b.email).filter(Boolean))),
    [filtered]
  );

  const hasActiveFilters =
    Boolean(query.trim()) ||
    countryFilter !== "ALL" ||
    onlyDirectContact ||
    onlyWhatsapp ||
    onlyVerified;

  const resetFilters = () => {
    setQuery("");
    setCountryFilter("ALL");
    setOnlyDirectContact(false);
    setOnlyWhatsapp(false);
    setOnlyVerified(false);
    setCurrentPage(1);
  };

  async function copyText(text: string, key: string, toastMsg: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      onNotify?.(toastMsg);
      setTimeout(() => {
        setCopiedKey((curr) => (curr === key ? null : curr));
      }, 1800);
    } catch {
      onNotify?.("Clipboard blocked by browser permissions.");
    }
  }

  return (
    <section ref={tableTopRef} style={{ overflowAnchor: "none" }} className="scroll-mt-20 rounded-xl border border-slate-200 bg-white shadow-xs">
      <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:p-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4.5 w-4.5 text-[#0F766E]" />
            <h2 className="text-sm font-bold text-slate-900">
              Verified Importers &amp; Industrial Buyers
            </h2>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600 tabular-nums">
              {filtered.length} / {buyers.length}
            </span>
            {outreachActiveCount > 0 ? (
              <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20 tabular-nums">
                {outreachActiveCount} in CRM
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Direct links, copy-ready outreach contacts, CRM stage tracker, and automated HQ audit tags
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[180px] flex-1 sm:flex-initial">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setCurrentPage(1);
              }}
              placeholder="Search company, sector..."
              className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-[#1B365D] focus:bg-white focus:outline-none sm:w-52"
            />
          </div>

          <button
            type="button"
            disabled={!filteredEmails.length}
            onClick={() =>
              copyText(
                filteredEmails.join(", "),
                "bulk-emails",
                `Copied ${filteredEmails.length} email${filteredEmails.length === 1 ? "" : "s"} to clipboard.`
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
          >
            {copiedKey === "bulk-emails" ? (
              <Check className="h-3.5 w-3.5 text-emerald-600" />
            ) : (
              <Copy className="h-3.5 w-3.5 text-slate-500" />
            )}
            Copy Emails ({filteredEmails.length})
          </button>

          <button
            type="button"
            disabled={!filtered.length}
            onClick={exportFilteredCsv}
            title="Instant client-side CSV download of filtered leads"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
          >
            <Download className="h-3.5 w-3.5 text-slate-500" />
            CSV
          </button>

          <button
            type="button"
            disabled={!filtered.length}
            onClick={exportFilteredJson}
            title="Instant client-side JSON download of filtered leads"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
          >
            <FileCode2 className="h-3.5 w-3.5 text-slate-500" />
            JSON
          </button>
        </div>
      </div>

      {/* Country + Quick Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/60 px-4 py-2.5 sm:px-5">
        <div className="flex flex-wrap items-center gap-1.5">
          {countries.length > 1 ? (
            <>
              <button
                type="button"
                onClick={() => {
                  setCountryFilter("ALL");
                  setCurrentPage(1);
                }}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  countryFilter === "ALL"
                    ? "bg-[#1B365D] text-white"
                    : "bg-white text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-100"
                }`}
              >
                All ({buyers.length})
              </button>
              {countries.map((c) => {
                const count = buyers.filter((b) => b.country === c).length;
                return (
                  <button
                    key={c}
                    type="button"
                    onClick={() => {
                      setCountryFilter(c);
                      setCurrentPage(1);
                    }}
                    className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                      countryFilter === c
                        ? "bg-[#1B365D] text-white"
                        : "bg-white text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {c} ({count})
                  </button>
                );
              })}
            </>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { label: "Direct Contact", active: onlyDirectContact, toggle: () => { setOnlyDirectContact((v) => !v); setCurrentPage(1); } },
            { label: "WhatsApp", active: onlyWhatsapp, toggle: () => { setOnlyWhatsapp((v) => !v); setCurrentPage(1); } },
            { label: "HTTP 200 Verified", active: onlyVerified, toggle: () => { setOnlyVerified((v) => !v); setCurrentPage(1); } },
          ].map((pill) => (
            <button
              key={pill.label}
              type="button"
              onClick={pill.toggle}
              className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                pill.active
                  ? "border-[#0F766E] bg-teal-50 text-[#0F766E]"
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
              }`}
            >
              {pill.label}
            </button>
          ))}
          {hasActiveFilters ? (
            <button
              type="button"
              onClick={resetFilters}
              className="px-1.5 text-[11px] font-medium text-slate-500 underline hover:text-slate-800"
            >
              Reset
            </button>
          ) : null}
        </div>
      </div>

      {/* Multi-Select Bulk Action Bar */}
      {selectedBuyers.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-[#0F1E33] px-4 py-2.5 text-xs text-white sm:px-5">
          <div className="flex items-center gap-2">
            <span className="rounded-full bg-teal-500/25 px-2 py-0.5 text-[11px] font-bold text-teal-200 tabular-nums">
              {selectedBuyers.length} selected
            </span>
            <button
              type="button"
              onClick={() => setSelectedKeys(filtered.map(rowKey))}
              className="text-[11px] text-slate-300 underline hover:text-white"
            >
              Select all {filtered.length}
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                const emails = Array.from(new Set(selectedBuyers.map((b) => b.email).filter(Boolean)));
                if (!emails.length) {
                  onNotify?.("No emails found among selected buyers.");
                  return;
                }
                void copyText(emails.join(", "), "sel-emails", `Copied ${emails.length} email(s).`);
              }}
              className="inline-flex items-center gap-1 rounded-md bg-white/15 px-2.5 py-1 text-[11px] font-medium hover:bg-white/25"
            >
              <Copy className="h-3 w-3" /> Copy Emails
            </button>
            <button
              type="button"
              onClick={() =>
                void copyText(
                  selectedBuyers.map(formatCard).join("\n"),
                  "sel-cards",
                  `Copied ${selectedBuyers.length} contact card(s).`
                )
              }
              className="inline-flex items-center gap-1 rounded-md bg-white/15 px-2.5 py-1 text-[11px] font-medium hover:bg-white/25"
            >
              <Copy className="h-3 w-3" /> Contact Cards
            </button>
            <select
              aria-label="Set CRM stage for selected buyers"
              defaultValue=""
              onChange={(e) => {
                if (!e.target.value) return;
                applyBulkCrmStage(e.target.value as CrmStage);
                e.target.value = "";
              }}
              className="rounded-md border border-white/20 bg-slate-800 px-2 py-1 text-[11px] font-medium text-white focus:outline-none"
            >
              <option value="">Set CRM Stage…</option>
              {CRM_STAGES.map((st) => (
                <option key={st} value={st}>
                  Mark {st}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={exportSelectedCsv}
              className="inline-flex items-center gap-1 rounded-md bg-teal-600 px-2.5 py-1 text-[11px] font-semibold hover:bg-teal-500"
            >
              <Download className="h-3 w-3" /> CSV
            </button>
            <button
              type="button"
              onClick={exportSelectedJson}
              className="inline-flex items-center gap-1 rounded-md bg-white/15 px-2.5 py-1 text-[11px] font-medium hover:bg-white/25"
            >
              <FileCode2 className="h-3 w-3" /> JSON
            </button>
            <button
              type="button"
              onClick={() => setSelectedKeys([])}
              className="rounded-md px-2 py-1 text-[11px] text-slate-300 hover:bg-white/10 hover:text-white"
            >
              Clear
            </button>
          </div>
        </div>
      ) : null}

      {/* Mobile Card List (< md) */}
      <div className="divide-y divide-slate-100 md:hidden">
        {paginated.map((b, idx) => {
          const tags = b.buyer_fit_notes
            ? b.buyer_fit_notes.split("|").map((t) => t.trim()).filter(Boolean)
            : [];
          const stage = crmStages[b.company_name] || "New";
          const isChecked = selectedKeys.includes(rowKey(b));
          return (
            <div key={`m-${b.company_name}-${idx}`} className={`space-y-3 p-4 ${isChecked ? "bg-teal-50/40" : ""}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-start gap-2.5">
                  <input
                    type="checkbox"
                    checked={isChecked}
                    onChange={() => toggleSelect(b)}
                    aria-label={`Select ${b.company_name}`}
                    className="mt-1 h-4 w-4 shrink-0 accent-[#0F766E]"
                  />
                  <div className="min-w-0">
                    <p className="text-sm font-bold text-slate-900">{b.company_name}</p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {b.country} · {b.industry_sector}
                    </p>
                  </div>
                </div>
                <select
                  aria-label={`CRM stage for ${b.company_name}`}
                  value={stage}
                  onChange={(e) => updateCrmStage(b.company_name, e.target.value as CrmStage)}
                  className={`shrink-0 rounded-md border px-2 py-1 text-[11px] font-semibold focus:outline-none ${getCrmBadgeClass(stage)}`}
                >
                  {CRM_STAGES.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                {b.website_url ? (
                  <a
                    href={b.website_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-medium text-[#1D4ED8] hover:underline"
                  >
                    {b.website_label || "Website"}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ) : null}
                <span
                  className={`inline-flex rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ring-inset ${getStatusBadge(
                    b.website_status
                  )}`}
                >
                  {b.website_status || "Pending"}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                {b.email ? (
                  <a
                    href={b.email_href || `mailto:${b.email}`}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] font-medium text-[#1D4ED8]"
                  >
                    <Mail className="h-3 w-3" />
                    <span className="max-w-[180px] truncate">{b.email}</span>
                  </a>
                ) : null}
                {b.phone ? (
                  <a
                    href={`tel:${b.phone.split("\n")[0].replace(/[^\d+]/g, "")}`}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] font-medium text-slate-700 tabular-nums"
                  >
                    <Phone className="h-3 w-3" />
                    {b.phone.split("\n")[0]}
                  </a>
                ) : null}
                {b.whatsapp_url ? (
                  <a
                    href={b.whatsapp_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20"
                  >
                    <MessageCircle className="h-3 w-3" />
                    WhatsApp
                  </a>
                ) : null}
              </div>

              {tags.length ? (
                <div className="flex flex-wrap gap-1">
                  {tags.map((tag, ti) => (
                    <span
                      key={ti}
                      className={`rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ring-1 ring-inset ${getNoteBadgeClass(tag)}`}
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              ) : null}

              <div className="flex items-center justify-between gap-2 pt-1">
                {b.verification_source_url ? (
                  <a
                    href={b.verification_source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex max-w-[180px] items-center gap-1 truncate text-[11px] text-[#1D4ED8] hover:underline"
                  >
                    <span className="truncate">{b.verification_source_label || "Source"}</span>
                    <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                ) : (
                  <span />
                )}
                {onVerifyWithAi ? (
                  <button
                    type="button"
                    onClick={() => onVerifyWithAi(b)}
                    className="inline-flex items-center gap-1 rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1.5 text-[11px] font-semibold text-[#0F766E]"
                  >
                    <Bot className="h-3 w-3" />
                    Verify / Ask AI
                  </button>
                ) : null}
              </div>
            </div>
          );
        })}
        {!filtered.length ? (
          <div className="px-5 py-8 text-center text-xs text-slate-400">
            <p>No buyers match the current filters.</p>
            {hasActiveFilters ? (
              <button
                type="button"
                onClick={resetFilters}
                className="mt-2 font-medium text-[#1D4ED8] hover:underline"
              >
                Clear all filters
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {/* Desktop Table (>= md) */}
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[980px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <th className="w-10 px-3 py-3 text-center">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleAllVisible}
                  aria-label="Select all visible buyers"
                  className="h-3.5 w-3.5 accent-[#0F766E]"
                />
              </th>
              <th className="px-4 py-3 sm:px-5">
                <button
                  type="button"
                  onClick={() => toggleSort("company")}
                  className="inline-flex items-center gap-1 uppercase hover:text-slate-800"
                >
                  Company &amp; Sector
                  <ArrowUpDown className={`h-3 w-3 ${sortField === "company" ? "text-[#1B365D]" : "text-slate-400"}`} />
                </button>
              </th>
              <th className="px-3 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort("country")}
                  className="inline-flex items-center gap-1 uppercase hover:text-slate-800"
                >
                  Country
                  <ArrowUpDown className={`h-3 w-3 ${sortField === "country" ? "text-[#1B365D]" : "text-slate-400"}`} />
                </button>
              </th>
              <th className="px-3 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort("status")}
                  className="inline-flex items-center gap-1 uppercase hover:text-slate-800"
                >
                  Website / Status
                  <ArrowUpDown className={`h-3 w-3 ${sortField === "status" ? "text-[#1B365D]" : "text-slate-400"}`} />
                </button>
              </th>
              <th className="px-3 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort("contacts")}
                  className="inline-flex items-center gap-1 uppercase hover:text-slate-800"
                >
                  Direct Contact
                  <ArrowUpDown className={`h-3 w-3 ${sortField === "contacts" ? "text-[#1B365D]" : "text-slate-400"}`} />
                </button>
              </th>
              <th className="px-3 py-3">Fit Audit &amp; Notes</th>
              <th className="px-4 py-3 sm:px-5">Source &amp; AI</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {paginated.map((b, idx) => {
              const tags = b.buyer_fit_notes
                ? b.buyer_fit_notes.split("|").map((t) => t.trim()).filter(Boolean)
                : [];
              const emailKey = `em-${b.company_name}-${idx}`;
              const phoneKey = `ph-${b.company_name}-${idx}`;
              const stage = crmStages[b.company_name] || "New";
              const isChecked = selectedKeys.includes(rowKey(b));
              return (
                <tr key={`${b.company_name}-${idx}`} className={`align-top transition hover:bg-slate-50/70 ${isChecked ? "bg-teal-50/45" : ""}`}>
                  <td className="px-3 py-3.5 text-center">
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => toggleSelect(b)}
                      aria-label={`Select ${b.company_name}`}
                      className="mt-1 h-3.5 w-3.5 accent-[#0F766E]"
                    />
                  </td>
                  <td className="px-4 py-3.5 sm:px-5">
                    <p className="font-semibold text-slate-900">{b.company_name}</p>
                    <p className="mt-0.5 max-w-[230px] text-[11px] text-slate-500">
                      {b.industry_sector}
                    </p>
                    <div className="mt-2">
                      <select
                        aria-label={`CRM stage for ${b.company_name}`}
                        value={stage}
                        onChange={(e) => updateCrmStage(b.company_name, e.target.value as CrmStage)}
                        className={`rounded-md border px-1.5 py-0.5 text-[10.5px] font-semibold focus:outline-none ${getCrmBadgeClass(stage)}`}
                      >
                        {CRM_STAGES.map((st) => (
                          <option key={st} value={st}>
                            Stage: {st}
                          </option>
                        ))}
                      </select>
                    </div>
                  </td>
                  <td className="px-3 py-3.5 font-medium text-slate-700 whitespace-nowrap">
                    {b.country}
                  </td>
                  <td className="px-3 py-3.5">
                    <div className="flex flex-col items-start gap-1.5">
                      {b.website_url ? (
                        <a
                          href={b.website_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-[#1D4ED8] hover:underline"
                          title={b.website_url}
                        >
                          {b.website_label || "Website"}
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      ) : (
                        <span className="text-slate-400">No URL</span>
                      )}
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ring-inset ${getStatusBadge(
                          b.website_status
                        )}`}
                      >
                        {b.website_status || "Pending"}
                      </span>
                    </div>
                  </td>
                  <td className="px-3 py-3.5">
                    <div className="flex flex-col gap-1.5">
                      {b.email ? (
                        <div className="flex items-center gap-1">
                          <a
                            href={b.email_href || `mailto:${b.email}`}
                            className="inline-flex items-center gap-1.5 text-[#1D4ED8] hover:underline"
                          >
                            <Mail className="h-3 w-3 shrink-0 text-slate-400" />
                            <span className="break-all">{b.email}</span>
                          </a>
                          <button
                            type="button"
                            onClick={() => copyText(b.email, emailKey, `Copied ${b.email}`)}
                            title="Copy email"
                            className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                          >
                            {copiedKey === emailKey ? (
                              <Check className="h-3 w-3 text-emerald-600" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                          </button>
                        </div>
                      ) : null}
                      {b.phone ? (
                        <div className="space-y-1">
                          {b.phone
                            .split(/[\n,;|]+/)
                            .flatMap((chunk) => chunk.split(/(?=\+\d{2,3}[\s-]?\d)/))
                            .map((p) => p.trim())
                            .filter((p) => p.replace(/\D/g, "").length >= 7)
                            .map((ph, idx) => {
                              const pKey = `${phoneKey}-${idx}`;
                              return (
                                <div key={pKey} className="flex items-center gap-1 text-slate-700 tabular-nums">
                                  <Phone className="h-3 w-3 shrink-0 text-slate-400" />
                                  <a
                                    href={`tel:${ph.replace(/[^\d+]/g, "")}`}
                                    className="hover:text-[#0F766E] hover:underline"
                                  >
                                    {ph}
                                  </a>
                                  <button
                                    type="button"
                                    onClick={() => copyText(ph, pKey, `Copied ${ph}`)}
                                    title={`Copy ${ph}`}
                                    className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                                  >
                                    {copiedKey === pKey ? (
                                      <Check className="h-3 w-3 text-emerald-600" />
                                    ) : (
                                      <Copy className="h-3 w-3" />
                                    )}
                                  </button>
                                </div>
                              );
                            })}
                        </div>
                      ) : null}
                      <div className="flex flex-wrap items-center gap-2">
                        {b.whatsapp_url ? (
                          <a
                            href={b.whatsapp_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20 hover:bg-emerald-100"
                          >
                            <MessageCircle className="h-3 w-3" />
                            WhatsApp
                          </a>
                        ) : null}
                        {b.contact_page_url ? (
                          <a
                            href={b.contact_page_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-0.5 text-[10.5px] font-medium text-slate-600 underline decoration-slate-300 hover:text-slate-900"
                          >
                            Contact Page
                          </a>
                        ) : null}
                      </div>
                    </div>
                  </td>
                  <td className="px-3 py-3.5">
                    <div className="flex max-w-[230px] flex-wrap gap-1">
                      {tags.map((tag, ti) => (
                        <span
                          key={ti}
                          className={`rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ring-1 ring-inset ${getNoteBadgeClass(
                            tag
                          )}`}
                        >
                          {tag}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3.5 sm:px-5">
                    <div className="flex flex-col items-start gap-1.5">
                      {b.verification_source_url ? (
                        <a
                          href={b.verification_source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex max-w-[180px] items-center gap-1 truncate text-[#1D4ED8] hover:underline"
                          title={b.verification_source_url}
                        >
                          <span className="truncate">{b.verification_source_label || "Source"}</span>
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                      {b.verified_at ? (
                        <p className="text-[10px] text-slate-400">{b.verified_at}</p>
                      ) : null}
                      {onVerifyWithAi ? (
                        <button
                          type="button"
                          onClick={() => onVerifyWithAi(b)}
                          className="inline-flex items-center gap-1 rounded-md border border-teal-200 bg-teal-50/70 px-2 py-0.5 text-[10.5px] font-semibold text-[#0F766E] transition hover:bg-teal-100"
                        >
                          <Bot className="h-2.5 w-2.5" />
                          Verify / Ask AI
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              );
            })}
            {!filtered.length ? (
              <tr>
                <td colSpan={6} className="px-5 py-8 text-center text-xs text-slate-400">
                  <p>No buyers match the current filters.</p>
                  {hasActiveFilters ? (
                    <button
                      type="button"
                      onClick={resetFilters}
                      className="mt-2 font-medium text-[#1D4ED8] hover:underline"
                    >
                      Clear all filters
                    </button>
                  ) : null}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {/* Pagination Footer (caps DOM rows at 100 & persists preference in localStorage) */}
      {filtered.length > 0 ? (
        <div className="flex flex-col items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/50 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="tabular-nums">
              Showing <strong className="text-slate-900">{startIdx + 1}–{Math.min(startIdx + pageSize, filtered.length)}</strong> of{" "}
              <strong className="text-slate-900">{filtered.length}</strong>
            </span>
            <label className="ml-1 inline-flex items-center gap-1.5 text-[11px] text-slate-500">
              <span>Per page:</span>
              <select
                aria-label="Rows per page"
                value={pageSize}
                onChange={(e) => changePageSize(Number(e.target.value))}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 focus:border-[#1B365D] focus:outline-none"
              >
                {PAGE_SIZE_OPTIONS.map((sz) => (
                  <option key={sz} value={sz}>
                    {sz}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => {
                setCurrentPage((p) => Math.max(1, p - 1));
                tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-40"
            >
              Prev
            </button>
            <span className="min-w-[82px] text-center text-xs font-medium text-slate-700 tabular-nums">
              Page {safePage} / {totalPages}
            </span>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => {
                setCurrentPage((p) => Math.min(totalPages, p + 1));
                tableTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      ) : null}
    </section>
  );
}