// frontend/components/TopBar.tsx
"use client";

import {
  Download,
  ExternalLink,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";

interface TopBarProps {
  activeProduct: string;
  lastUpdated: string;
  sheetUrl: string;
  refreshing: boolean;
  exporting: boolean;
  onReloadSnapshot: () => void;
  onExportExcel: () => void;
  onOpenUpdateDialog: () => void;
}

export default function TopBar({
  activeProduct,
  lastUpdated,
  sheetUrl,
  refreshing,
  exporting,
  onReloadSnapshot,
  onExportExcel,
  onOpenUpdateDialog,
}: TopBarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3.5 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
        <div className="flex items-start gap-3">
          {/* Square brand mark — if yours is a wide wordmark, swap h-10 w-10 for h-10 w-auto px-2 */}
          <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
            <img
              src="/shubh-bhoomi-logo.png"
              alt="Shubh Bhoomi"
              className="h-full w-full object-contain"
            />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-bold tracking-tight text-slate-900 sm:text-lg">
                Shubh Bhoomi Trade Intel
              </h1>
              <span className="inline-flex items-center rounded-full border border-[#0F766E]/25 bg-teal-50 px-2.5 py-0.5 text-xs font-medium text-[#0F766E]">
                {activeProduct || "HS 281511 — Caustic Soda"}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              {lastUpdated
                ? `Last synced from Google Sheets: ${lastUpdated}`
                : "Read-only dashboard synced with Google Sheets (zero API calls on open)"}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onReloadSnapshot}
            disabled={refreshing}
            title="Re-read saved Google Sheet data (no LLM/search calls)"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            Reload Sheet
          </button>

          {sheetUrl ? (
            <a
              href={sheetUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              <ExternalLink className="h-3.5 w-3.5 text-[#0F766E]" />
              Google Sheet
            </a>
          ) : null}

          <button
            type="button"
            onClick={onExportExcel}
            disabled={exporting}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
          >
            <Download className="h-3.5 w-3.5 text-[#1B365D]" />
            {exporting ? "Preparing..." : "Export Excel"}
          </button>

          <button
            type="button"
            onClick={onOpenUpdateDialog}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-[#132846]"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Configure &amp; Update
          </button>
        </div>
      </div>
    </header>
  );
}