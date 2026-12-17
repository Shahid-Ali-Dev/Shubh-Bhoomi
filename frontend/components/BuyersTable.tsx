// frontend/components/BuyersTable.tsx
"use client";

import { useMemo, useState } from "react";
import {
  Check,
  Copy,
  ExternalLink,
  Mail,
  MessageCircle,
  Phone,
  Search,
  ShieldCheck,
} from "lucide-react";
import type { BuyerRow } from "@/lib/types";

interface BuyersTableProps {
  buyers: BuyerRow[];
  onNotify?: (message: string) => void;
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

export default function BuyersTable({ buyers, onNotify }: BuyersTableProps) {
  const [query, setQuery] = useState("");
  const [countryFilter, setCountryFilter] = useState("ALL");
  const [onlyDirectContact, setOnlyDirectContact] = useState(false);
  const [onlyWhatsapp, setOnlyWhatsapp] = useState(false);
  const [onlyVerified, setOnlyVerified] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const countries = useMemo(
    () => Array.from(new Set(buyers.map((b) => b.country).filter(Boolean))),
    [buyers]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return buyers.filter((b) => {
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
  }, [buyers, query, countryFilter, onlyDirectContact, onlyWhatsapp, onlyVerified]);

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
    <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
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
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Direct links, copy-ready outreach contacts, WhatsApp actions, and automated HQ audit tags
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search company, sector..."
              className="w-48 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-[#1B365D] focus:bg-white focus:outline-none sm:w-52"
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
        </div>
      </div>

      {/* Country + Quick Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/60 px-4 py-2.5 sm:px-5">
        <div className="flex flex-wrap items-center gap-1.5">
          {countries.length > 1 ? (
            <>
              <button
                type="button"
                onClick={() => setCountryFilter("ALL")}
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
                    onClick={() => setCountryFilter(c)}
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
            { label: "Direct Contact", active: onlyDirectContact, toggle: () => setOnlyDirectContact((v) => !v) },
            { label: "WhatsApp", active: onlyWhatsapp, toggle: () => setOnlyWhatsapp((v) => !v) },
            { label: "HTTP 200 Verified", active: onlyVerified, toggle: () => setOnlyVerified((v) => !v) },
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

      <div className="overflow-x-auto">
        <table className="w-full min-w-[980px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3 sm:px-5">Company &amp; Sector</th>
              <th className="px-3 py-3">Country</th>
              <th className="px-3 py-3">Website / Status</th>
              <th className="px-3 py-3">Direct Contact</th>
              <th className="px-3 py-3">Fit Audit &amp; Notes</th>
              <th className="px-4 py-3 sm:px-5">Source</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtered.map((b, idx) => {
              const tags = b.buyer_fit_notes
                ? b.buyer_fit_notes.split("|").map((t) => t.trim()).filter(Boolean)
                : [];
              const emailKey = `em-${b.company_name}-${idx}`;
              const phoneKey = `ph-${b.company_name}-${idx}`;
              return (
                <tr key={`${b.company_name}-${idx}`} className="align-top transition hover:bg-slate-50/70">
                  <td className="px-4 py-3.5 sm:px-5">
                    <p className="font-semibold text-slate-900">{b.company_name}</p>
                    <p className="mt-0.5 max-w-[230px] text-[11px] text-slate-500">
                      {b.industry_sector}
                    </p>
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
                        <div className="flex items-start gap-1 text-slate-700 tabular-nums">
                          <Phone className="mt-0.5 h-3 w-3 shrink-0 text-slate-400" />
                          <span className="whitespace-pre-line">{b.phone}</span>
                          <button
                            type="button"
                            onClick={() =>
                              copyText(
                                b.phone.split("\n")[0],
                                phoneKey,
                                `Copied ${b.phone.split("\n")[0]}`
                              )
                            }
                            title="Copy primary phone"
                            className="mt-0.5 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                          >
                            {copiedKey === phoneKey ? (
                              <Check className="h-3 w-3 text-emerald-600" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                          </button>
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
                      <p className="mt-1 text-[10px] text-slate-400">{b.verified_at}</p>
                    ) : null}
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
    </section>
  );
}