// frontend/components/SourcesHistoryTabs.tsx
"use client";

import { useState } from "react";
import { BookOpen, ExternalLink, History } from "lucide-react";
import { formatUsdCompact } from "@/lib/api";
import type { SourceRow } from "@/lib/types";

interface SourcesHistoryTabsProps {
  sources: SourceRow[];
  history: Record<string, string>[];
}

function formatHistoryUsd(raw?: string): string {
  if (!raw) return "—";
  const cleaned = Number(String(raw).replace(/[^0-9.]/g, ""));
  return Number.isFinite(cleaned) && cleaned > 0 ? formatUsdCompact(cleaned) : raw;
}

export default function SourcesHistoryTabs({
  sources,
  history,
}: SourcesHistoryTabsProps) {
  const [tab, setTab] = useState<"sources" | "history">("sources");

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 pt-3 sm:px-5">
        <button
          type="button"
          onClick={() => setTab("sources")}
          className={`inline-flex items-center gap-1.5 border-b-2 px-2 pb-3 text-xs font-semibold transition ${
            tab === "sources"
              ? "border-[#1B365D] text-[#1B365D]"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <BookOpen className="h-3.5 w-3.5" />
          Sources &amp; Methodology ({sources.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("history")}
          className={`inline-flex items-center gap-1.5 border-b-2 px-2 pb-3 text-xs font-semibold transition ${
            tab === "history"
              ? "border-[#1B365D] text-[#1B365D]"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <History className="h-3.5 w-3.5" />
          Run History ({history.length})
        </button>
      </div>

      {tab === "sources" ? (
        <>
          <div className="divide-y divide-slate-100 md:hidden">
            {sources.map((s, i) => (
              <div key={i} className="space-y-1.5 p-4 text-xs">
                <p className="font-semibold text-slate-900">{s.dataset}</p>
                <p className="text-slate-700">{s.source}</p>
                {s.url ? (
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-medium text-[#1D4ED8] hover:underline"
                  >
                    {s.url_label || "Open"}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ) : null}
                <p className="text-[11px] leading-relaxed text-slate-500">{s.notes}</p>
              </div>
            ))}
          </div>

          <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[680px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-2.5 sm:px-5">Dataset</th>
                  <th className="px-3 py-2.5">Source</th>
                  <th className="px-3 py-2.5">Link</th>
                  <th className="px-4 py-2.5 sm:px-5">Methodology Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sources.map((s, i) => (
                  <tr key={i} className="align-top">
                    <td className="px-4 py-3 font-medium text-slate-900 sm:px-5">{s.dataset}</td>
                    <td className="px-3 py-3 text-slate-700">{s.source}</td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      {s.url ? (
                        <a
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-[#1D4ED8] hover:underline"
                        >
                          {s.url_label || "Open"}
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-4 py-3 text-slate-600 sm:px-5">{s.notes}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <>
          <div className="divide-y divide-slate-100 md:hidden">
            {history.length ? (
              history.map((row, i) => {
                const status = row["Status"] || "COMPLETED";
                const ok = status.toUpperCase().includes("COMPLET");
                return (
                  <div key={`mh-${row["Run ID"] || i}`} className="space-y-1.5 p-4 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">
                        {row["Product / HS Code"] || "—"}
                      </span>
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${
                          ok
                            ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
                            : "bg-rose-50 text-rose-700 ring-rose-600/20"
                        }`}
                      >
                        {status}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-500">
                      {row["Timestamp (UTC)"] || "—"} · {row["Mode"] || "—"}
                    </p>
                    <p className="text-[11px] text-slate-600">{row["Target Countries"] || "—"}</p>
                    <div className="flex flex-wrap items-center gap-3 pt-0.5 text-[11px] tabular-nums">
                      <span className="font-semibold text-[#1B365D]">
                        {formatHistoryUsd(row["Total Import USD"])}
                      </span>
                      <span className="text-slate-700">{row["Buyers Saved"] || "0"} buyers</span>
                      <span className="font-medium text-[#0F766E]">
                        {row["Direct Contact %"] || "—"} contact
                      </span>
                      {row["Runtime (s)"] ? (
                        <span className="text-slate-400">{row["Runtime (s)"]}s</span>
                      ) : null}
                    </div>
                  </div>
                );
              })
            ) : (
              <p className="px-5 py-8 text-center text-xs text-slate-400">
                No update runs logged yet. Triggering a live update from{" "}
                <strong>Configure &amp; Update</strong> saves each run to{" "}
                <code className="rounded bg-slate-100 px-1 py-0.5">5_Run_History</code>.
              </p>
            )}
          </div>

          <div className="hidden overflow-x-auto md:block">
            {history.length ? (
              <table className="w-full min-w-[860px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-100 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    <th className="px-4 py-2.5 sm:px-5">Timestamp</th>
                    <th className="px-3 py-2.5">Product / HS</th>
                    <th className="px-3 py-2.5">Mode</th>
                    <th className="px-3 py-2.5">Markets</th>
                    <th className="px-3 py-2.5">Import Total</th>
                    <th className="px-3 py-2.5">Buyers</th>
                    <th className="px-3 py-2.5">Contact %</th>
                    <th className="px-3 py-2.5">Status</th>
                    <th className="px-4 py-2.5 sm:px-5">Runtime</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {history.map((row, i) => {
                    const status = row["Status"] || "COMPLETED";
                    const ok = status.toUpperCase().includes("COMPLET");
                    return (
                      <tr key={`${row["Run ID"] || i}`}>
                        <td className="px-4 py-3 text-slate-600 whitespace-nowrap sm:px-5">
                          {row["Timestamp (UTC)"] || "—"}
                        </td>
                        <td className="px-3 py-3 font-medium text-slate-900">
                          {row["Product / HS Code"] || "—"}
                        </td>
                        <td className="px-3 py-3 text-slate-600">{row["Mode"] || "—"}</td>
                        <td className="px-3 py-3 text-slate-600">{row["Target Countries"] || "—"}</td>
                        <td className="px-3 py-3 font-medium text-[#1B365D] tabular-nums whitespace-nowrap">
                          {formatHistoryUsd(row["Total Import USD"])}
                        </td>
                        <td className="px-3 py-3 font-semibold text-slate-900 tabular-nums">
                          {row["Buyers Saved"] || "—"}
                        </td>
                        <td className="px-3 py-3 font-medium text-[#0F766E] tabular-nums">
                          {row["Direct Contact %"] || "—"}
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ring-inset ${
                              ok
                                ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
                                : "bg-rose-50 text-rose-700 ring-rose-600/20"
                            }`}
                          >
                            {status}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-500 tabular-nums sm:px-5">
                          {row["Runtime (s)"] ? `${row["Runtime (s)"]}s` : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <p className="px-5 py-8 text-center text-xs text-slate-400">
                No update runs logged yet. Triggering a live update from{" "}
                <strong>Configure &amp; Update</strong> saves each run to the{" "}
                <code className="rounded bg-slate-100 px-1 py-0.5">5_Run_History</code> tab.
              </p>
            )}
          </div>
        </>
      )}
    </section>
  );
}