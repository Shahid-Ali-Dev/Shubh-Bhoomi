// frontend/app/leads/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  Search,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  X,
} from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { BACKEND_BASE_URL, getStoredPasscode } from "@/lib/api";
import {
  type BuyerStats,
  type DbBuyerItem,
  cleanupNoisyBuyersApi,
  fetchBuyerDetail,
  fetchBuyerStats,
  fetchDbBuyers,
  postBuyerLabel,
} from "@/lib/v2-api";

export default function LeadsExplorerPage() {
  const [items, setItems] = useState<DbBuyerItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [limit, setLimit] = useState(25);
  const [stats, setStats] = useState<BuyerStats | null>(null);
  const [search, setSearch] = useState("");
  const [country, setCountry] = useState("");
  const [mlTier, setMlTier] = useState("");
  const [hasEmail, setHasEmail] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<DbBuyerItem | null>(null);
  const [passcode, setPasscode] = useState("");

  useEffect(() => {
    setPasscode(getStoredPasscode());
    try {
      const saved = Number(window.localStorage.getItem("sb_leads_page_size"));
      if ([25, 50, 100].includes(saved)) setLimit(saved);
    } catch {
      // ignore
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [res, st] = await Promise.all([
        fetchDbBuyers({
          page,
          limit,
          search: search || undefined,
          country: country || undefined,
          ml_tier: mlTier || undefined,
          has_email: hasEmail === "" ? undefined : hasEmail === "true",
        }),
        fetchBuyerStats(),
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
  }, [page, limit, search, country, mlTier, hasEmail]);

  useEffect(() => {
    void load();
  }, [load]);

  const openDetail = async (id: number) => {
    try {
      const detail = await fetchBuyerDetail(id);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load buyer detail.");
    }
  };

  const handleLabel = async (id: number, label: "qualified" | "disqualified") => {
    try {
      await postBuyerLabel(id, label, passcode);
      setItems((prev) => prev.map((b) => (b.id === id ? { ...b, human_label: label } : b)));
      if (selected?.id === id) setSelected({ ...selected, human_label: label });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Labeling failed — check Demo Passcode.");
    }
  };

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Leads Explorer</h1>
          <p className="text-xs text-slate-500">
            Server-side paginated database view (scales to 1,000–100,000+ leads with MX checks &amp; ML scoring).
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
          <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode (for labels)" />
          <div className="grid grid-cols-2 gap-2 sm:flex">
            <button
              type="button"
              onClick={() => {
                if (!window.confirm("Remove noisy blog/directory/report/gov/edu/placeholder rows and fix HTML entities in the DB?")) return;
                cleanupNoisyBuyersApi(true, passcode)
                  .then((r) => {
                    setError(`Cleaned DB: deleted ${r.deleted_count} noisy row(s), fixed ${r.renamed_count} name(s), cleaned ${r.contact_pages_cleaned} contact URL(s).`);
                    void load();
                  })
                  .catch((e) => setError(e instanceof Error ? e.message : "Cleanup failed."));
              }}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 whitespace-nowrap"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clean Noise
            </button>
            <a
              href={`${BACKEND_BASE_URL}/api/export/csv`}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#132846] whitespace-nowrap"
            >
              <Download className="h-3.5 w-3.5" />
              Stream CSV
            </a>
          </div>
        </div>
      </div>

      {stats ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {[
            ["Total DB Leads", stats.total_buyers],
            ["Verified Sites", stats.verified_sites],
            ["With Email", stats.with_email],
            ["MX Verified", stats.mx_valid_emails],
            ["GLEIF Verified", stats.entity_verified],
          ].map(([label, val]) => (
            <div key={String(label)} className="rounded-xl border border-slate-200 bg-white p-3.5">
              <p className="text-[11px] font-medium text-slate-500">{label}</p>
              <p className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{val}</p>
            </div>
          ))}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
        <div className="relative min-w-[200px] flex-1">
          <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            placeholder="Search company, domain, email, sector..."
            className="w-full rounded-lg border border-slate-200 py-1.5 pr-3 pl-8 text-xs focus:border-[#1B365D] focus:outline-none"
          />
        </div>
        <select
          value={country}
          onChange={(e) => {
            setPage(1);
            setCountry(e.target.value);
          }}
          className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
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
          onChange={(e) => {
            setPage(1);
            setMlTier(e.target.value);
          }}
          className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
        >
          <option value="">All ML tiers</option>
          {["A", "B", "C", "D"].map((t) => (
            <option key={t} value={t}>Tier {t}</option>
          ))}
        </select>
        <select
          value={hasEmail}
          onChange={(e) => {
            setPage(1);
            setHasEmail(e.target.value);
          }}
          className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs sm:w-auto"
        >
          <option value="">Email: Any</option>
          <option value="true">Has email</option>
          <option value="false">Missing email</option>
        </select>
      </div>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">{error}</div>
      ) : null}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Company</th>
                <th className="px-3 py-3">Country</th>
                <th className="px-3 py-3">Website</th>
                <th className="px-3 py-3">Email &amp; MX</th>
                <th className="px-3 py-3">ML Score</th>
                <th className="px-3 py-3">Outreach</th>
                <th className="px-3 py-3">Label (ML)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-slate-400">Loading leads...</td></tr>
              ) : items.length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-slate-400">No leads found. Run a pipeline update or migrate caches to populate the database.</td></tr>
              ) : (
                items.map((b) => (
                  <tr key={b.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => void openDetail(b.id)}
                        className="text-left font-semibold text-[#1B365D] hover:underline"
                      >
                        {b.company_name}
                      </button>
                      <p className="text-[11px] text-slate-500">{b.industry_sector}</p>
                    </td>
                    <td className="px-3 py-3">{b.country}</td>
                    <td className="px-3 py-3">
                      {b.website_url ? (
                        <a href={b.website_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-blue-700 hover:underline">
                          {b.website_label} <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                      <p className="text-[10.5px] text-slate-500">{b.website_status}</p>
                    </td>
                    <td className="px-3 py-3">
                      <p className="font-medium text-slate-800">{b.email || "—"}</p>
                      {b.email_mx_valid === true ? (
                        <span className="inline-flex items-center gap-0.5 text-[10.5px] font-medium text-emerald-700">
                          <CheckCircle2 className="h-3 w-3" /> MX valid
                        </span>
                      ) : b.email_mx_valid === false ? (
                        <span className="text-[10.5px] font-medium text-rose-600">MX invalid</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-3">
                      {b.ml_fit_prob !== null ? (
                        <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[11px] font-bold text-[#0F766E]">
                          Tier {b.ml_tier} · {Math.round(b.ml_fit_prob * 100)}%
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">Rule: {b.fit_score_rule}</span>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-700">
                        {b.outreach_status}
                      </span>
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => void handleLabel(b.id, "qualified")}
                          title="Mark Qualified"
                          className={`rounded p-1 ${b.human_label === "qualified" ? "bg-emerald-100 text-emerald-700" : "text-slate-400 hover:bg-slate-100"}`}
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleLabel(b.id, "disqualified")}
                          title="Mark Disqualified"
                          className={`rounded p-1 ${b.human_label === "disqualified" ? "bg-rose-100 text-rose-700" : "text-slate-400 hover:bg-slate-100"}`}
                        >
                          <ThumbsDown className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="flex flex-col items-center justify-between gap-2 border-t border-slate-200 px-4 py-2.5 text-xs text-slate-600 sm:flex-row">
          <div className="flex items-center gap-2">
            <span>Showing page {page} of {pages} ({total} total leads)</span>
            <select
              aria-label="Leads per page"
              value={limit}
              onChange={(e) => {
                const next = Number(e.target.value);
                setLimit(next);
                setPage(1);
                try {
                  window.localStorage.setItem("sb_leads_page_size", String(next));
                } catch {
                  // ignore
                }
              }}
              className="rounded border border-slate-200 bg-white px-2 py-0.5 text-xs"
            >
              <option value={25}>25 / page</option>
              <option value={50}>50 / page</option>
              <option value={100}>100 / page</option>
            </select>
          </div>
          <div className="flex gap-2">
            <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="rounded border px-3 py-1 disabled:opacity-40">Prev</button>
            <button disabled={page >= pages} onClick={() => setPage((p) => p + 1)} className="rounded border px-3 py-1 disabled:opacity-40">Next</button>
          </div>
        </div>
      </div>

      {/* Buyer Detail Drawer */}
      {selected ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40" onClick={() => setSelected(null)}>
          <div className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-2 border-b pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">{selected.company_name}</h2>
                <p className="text-xs text-slate-500">{selected.country} · {selected.industry_sector}</p>
              </div>
              <button onClick={() => setSelected(null)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="mt-4 space-y-4 text-xs">
              <div>
                <p className="font-semibold text-slate-800">Audit Notes</p>
                <p className="mt-1 text-slate-600">{selected.buyer_fit_notes || "—"}</p>
              </div>
              {selected.ml_explanation ? (
                <div className="rounded-lg border border-teal-200 bg-teal-50/50 p-3">
                  <p className="font-semibold text-[#0F766E]">
                    ML Explanation ({selected.ml_explanation.model} · {Math.round(selected.ml_explanation.probability * 100)}%)
                  </p>
                  <ul className="mt-2 space-y-1 text-[11px]">
                    {selected.ml_explanation.top_positive.map((f) => (
                      <li key={f.feature} className="text-emerald-800">+ {f.label} ({f.impact})</li>
                    ))}
                    {selected.ml_explanation.top_negative.map((f) => (
                      <li key={f.feature} className="text-rose-700">- {f.label} ({f.impact})</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <div>
                <p className="font-semibold text-slate-800">All Contacts ({selected.contacts?.length || 0})</p>
                <div className="mt-1 space-y-1.5">
                  {selected.contacts?.map((c) => (
                    <div key={c.id} className="rounded border border-slate-200 px-2.5 py-1.5">
                      <span className="font-medium uppercase text-slate-400">{c.type}</span> · {c.value}
                      {c.mx_hosts ? <p className="text-[10.5px] text-slate-500">MX: {c.mx_hosts}</p> : null}
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <p className="font-semibold text-slate-800">Run History ({selected.history?.length || 0})</p>
                <div className="mt-1 space-y-1">
                  {selected.history?.map((h, i) => (
                    <p key={i} className="text-[11px] text-slate-600">
                      {h.recorded_at} · {h.website_status} · {h.primary_email || "no email"}
                    </p>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </main>
  );
}
