// frontend/components/DashboardClient.tsx
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, X } from "lucide-react";
import {
  DEFAULT_PRESETS,
  downloadExcelFile,
  fetchPresets,
  fetchSnapshot,
} from "@/lib/api";
import type {
  JobStatusResponse,
  PresetsResponse,
  SnapshotResponse,
} from "@/lib/types";
import AiInsightsPanel from "./AiInsightsPanel";
import BuyersTable from "./BuyersTable";
import ChartsGrid from "./ChartsGrid";
import KpiStrip from "./KpiStrip";
import MarketCards from "./MarketCards";
import SourcesHistoryTabs from "./SourcesHistoryTabs";
import TopBar from "./TopBar";
import UpdateConfigDialog from "./UpdateConfigDialog";

export default function DashboardClient() {
  const [snapshot, setSnapshot] = useState<SnapshotResponse | null>(null);
  const [presetsData, setPresetsData] = useState<PresetsResponse>(DEFAULT_PRESETS);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [activeJob, setActiveJob] = useState<JobStatusResponse | null>(null);

  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const notify = useCallback((message: string) => {
    setToast(message);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => {
      setToast(null);
    }, 3500);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const loadSnapshot = useCallback(
    async (fresh = false, toastMessage?: string) => {
      try {
        if (fresh) setRefreshing(true);
        else setLoading(true);
        setError("");
        const data = await fetchSnapshot(fresh);
        setSnapshot(data);
        if (toastMessage) notify(toastMessage);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load snapshot.");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [notify]
  );

  useEffect(() => {
    loadSnapshot(false);
    fetchPresets().then(setPresetsData);
  }, [loadSnapshot]);

  const handleExport = async () => {
    const slowHintTimer = setTimeout(() => {
      notify("Waking export backend — this may take up to 30–60s on free tier.");
    }, 3000);
    try {
      setExporting(true);
      setError("");
      await downloadExcelFile();
      notify("Downloaded formatted Excel workbook.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Excel download failed.");
    } finally {
      clearTimeout(slowHintTimer);
      setExporting(false);
    }
  };

  const isJobRunning =
    activeJob?.status === "queued" || activeJob?.status === "running";

  return (
    <div className="min-h-screen bg-slate-50">
      <TopBar
        activeProduct={snapshot?.active_product || ""}
        lastUpdated={snapshot?.last_updated || ""}
        sheetUrl={snapshot?.sheet_url || ""}
        refreshing={refreshing}
        exporting={exporting}
        onReloadSnapshot={() =>
          loadSnapshot(true, "Reloaded latest snapshot from Google Sheets.")
        }
        onExportExcel={handleExport}
        onOpenUpdateDialog={() => setDialogOpen(true)}
      />

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        {error ? (
          <div className="flex items-start justify-between gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
            <div className="flex items-start gap-2.5">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <p className="font-semibold">Notice</p>
                <p className="mt-0.5">{error}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setError("")}
              aria-label="Dismiss notice"
              className="rounded p-0.5 text-rose-500 hover:bg-rose-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ) : null}

        {loading && !snapshot ? (
          <div className="flex flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white py-24 text-slate-500">
            <Loader2 className="h-6 w-6 animate-spin text-[#1B365D]" />
            <p className="mt-3 text-sm font-medium text-slate-700">
              Loading saved Google Sheet intelligence...
            </p>
            <p className="mt-1 text-xs text-slate-400">
              No live scraping or LLM calls are made on page load
            </p>
          </div>
        ) : snapshot ? (
          <>
            <KpiStrip kpis={snapshot.kpis} />
            <ChartsGrid markets={snapshot.markets} buyers={snapshot.buyers} />
            <AiInsightsPanel
              insights={snapshot.insights}
              onOpenUpdateDialog={() => setDialogOpen(true)}
            />
            <MarketCards markets={snapshot.markets} />
            <BuyersTable buyers={snapshot.buyers} onNotify={notify} />
            <SourcesHistoryTabs sources={snapshot.sources} history={snapshot.history} />
          </>
        ) : null}
      </main>

      <footer className="border-t border-slate-200 bg-white py-4">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-2 px-4 text-[11px] text-slate-500 sm:flex-row sm:px-6 lg:px-8">
          <span>
            Shubh Bhoomi Export Market Intelligence · Built with FastAPI, Next.js &amp; Google Sheets
          </span>
          <span>Macro data: UN Comtrade Public API v1</span>
        </div>
      </footer>

      {/* Minimized Job Progress Pill */}
      {!dialogOpen && isJobRunning && activeJob ? (
        <button
          type="button"
          onClick={() => setDialogOpen(true)}
          className="fixed right-5 bottom-5 z-40 inline-flex items-center gap-2.5 rounded-full border border-slate-700 bg-slate-900 px-4 py-2.5 text-xs font-medium text-white shadow-xl transition hover:bg-slate-800"
        >
          <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-400" />
          <span className="max-w-[200px] truncate">{activeJob.step}</span>
          <span className="rounded-full bg-teal-500/20 px-2 py-0.5 text-[11px] font-semibold text-teal-300 tabular-nums">
            {activeJob.progress_pct}%
          </span>
        </button>
      ) : null}

      {/* Auto-Dismissing Toast */}
      {toast ? (
        <div
          role="status"
          className="fixed bottom-5 left-1/2 z-[60] flex -translate-x-1/2 items-center gap-2 rounded-full border border-slate-800 bg-slate-900 px-4 py-2 text-xs font-medium text-white shadow-lg"
        >
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
          <span>{toast}</span>
        </div>
      ) : null}

      <UpdateConfigDialog
        open={dialogOpen}
        presetsData={presetsData}
        onClose={() => setDialogOpen(false)}
        onJobUpdate={setActiveJob}
        onCompleted={async () => {
          await loadSnapshot(true, "Research update complete — dashboard synced.");
        }}
      />
    </div>
  );
}