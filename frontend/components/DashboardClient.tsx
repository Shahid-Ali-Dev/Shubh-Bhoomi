// frontend/components/DashboardClient.tsx
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, X } from "lucide-react";
import {
  DEFAULT_PRESETS,
  downloadExcelFile,
  fetchPresets,
  fetchSnapshot,
  pingBackendHealth,
} from "@/lib/api";
import {
  buildExecutiveMarkdownReport,
  downloadBuyersCsv,
  downloadMarketsCsv,
  downloadSnapshotJson,
  triggerBlobDownload,
} from "@/lib/downloads";
import type {
  BackendStatus,
  BuyerRow,
  InsightsData,
  JobStatusResponse,
  MarketRow,
  PresetsResponse,
  SnapshotResponse,
} from "@/lib/types";
import AiCopilotDrawer from "./AiCopilotDrawer";
import AiInsightsPanel from "./AiInsightsPanel";
import AiMascot from "./AiMascot";
import BuyersTable from "./BuyersTable";
import ChartsGrid from "./ChartsGrid";
import KpiStrip from "./KpiStrip";
import MarketCards from "./MarketCards";
import { useProduct } from "./ProductContext";
import SourcesHistoryTabs from "./SourcesHistoryTabs";
import TopBar, { type DashboardExportFormat } from "./TopBar";
import UpdateConfigDialog from "./UpdateConfigDialog";

function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 overflow-hidden rounded-xl border border-slate-200 bg-white lg:grid-cols-4 lg:divide-x divide-slate-100">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="p-4">
            <div className="h-2.5 w-24 animate-pulse rounded bg-slate-200" />
            <div className="mt-2.5 h-6 w-16 animate-pulse rounded bg-slate-200" />
            <div className="mt-2 h-2 w-28 animate-pulse rounded bg-slate-100" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="h-72 animate-pulse rounded-xl border border-slate-200 bg-white p-5">
            <div className="h-3.5 w-36 rounded bg-slate-200" />
            <div className="mt-5 h-52 rounded-lg bg-slate-100" />
          </div>
        ))}
      </div>
      <div className="h-56 animate-pulse rounded-xl border border-slate-200 bg-white p-6">
        <div className="h-4 w-48 rounded bg-slate-200" />
        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="h-32 rounded-lg bg-slate-100 lg:col-span-2" />
          <div className="h-32 rounded-lg bg-slate-100" />
        </div>
      </div>
    </div>
  );
}

export default function DashboardClient() {
  const { activeHsCode, hydrated, setActiveHsCode, refreshProducts } = useProduct();
  const [snapshot, setSnapshot] = useState<SnapshotResponse | null>(null);
  const [presetsData, setPresetsData] = useState<PresetsResponse>(DEFAULT_PRESETS);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [pendingChatPrompt, setPendingChatPrompt] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<JobStatusResponse | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");
  const [passcodeRequired, setPasscodeRequired] = useState(true);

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

  const checkBackendHealth = useCallback(async () => {
    setBackendStatus("checking");
    const health = await pingBackendHealth(75000);
    if (health && (health.status === "ok" || health.status === "degraded")) {
      setBackendStatus("ready");
      if (typeof health.passcode_required === "boolean") {
        setPasscodeRequired(health.passcode_required);
      }
      if (health.status === "degraded") {
        setError(
          `Backend API is online, but database connection reported an issue: ${health.database?.error || "check DATABASE_URL in backend/.env"}.`
        );
      }
    } else {
      setBackendStatus("sleeping");
    }
  }, []);

  const loadSnapshot = useCallback(
    async (fresh = false, toastMessage?: string, hsOverride?: string) => {
      const targetHs = hsOverride ?? activeHsCode;
      try {
        if (fresh) setRefreshing(true);
        else setLoading(true);
        setError("");
        const data = await fetchSnapshot(fresh, targetHs);
        setSnapshot(data);
        if (toastMessage) notify(toastMessage);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load snapshot.");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [notify, activeHsCode]
  );

  useEffect(() => {
    if (!hydrated) return;
    let active = true;
    setLoading(true);
    setSnapshot(null);
    fetchSnapshot(false, activeHsCode)
      .then((data) => {
        if (!active) return;
        setSnapshot(data);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load snapshot.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [activeHsCode, hydrated]);

  useEffect(() => {
    let active = true;
    fetchPresets().then((data) => {
      if (active) setPresetsData(data);
    });

    pingBackendHealth(75000).then((health) => {
      if (!active) return;
      if (health && (health.status === "ok" || health.status === "degraded")) {
        setBackendStatus("ready");
        if (typeof health.passcode_required === "boolean") {
          setPasscodeRequired(health.passcode_required);
        }
        if (health.status === "degraded") {
          setError(
            `Backend API is online, but database connection reported an issue: ${health.database?.error || "check DATABASE_URL in backend/.env"}.`
          );
        }
      } else {
        setBackendStatus("sleeping");
      }
    });

    return () => {
      active = false;
    };
  }, []);

  const handleExport = async (format: DashboardExportFormat) => {
    if (format === "xlsx") {
      const slowHintTimer = setTimeout(() => {
        notify("Waking export backend — this may take up to 30–60s on free tier.");
      }, 3000);
      try {
        setExporting(true);
        setError("");
        await downloadExcelFile(activeHsCode);
        notify(`Downloaded formatted Excel workbook for HS ${activeHsCode}.`);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Excel download failed.");
      } finally {
        clearTimeout(slowHintTimer);
        setExporting(false);
      }
      return;
    }

    if (!snapshot) return;

    if (format === "buyers_csv") {
      let stages: Record<string, string> = {};
      try {
        const raw = window.localStorage.getItem("sb_buyer_crm_stages");
        if (raw) stages = JSON.parse(raw) as Record<string, string>;
      } catch {
        // Ignore storage read error
      }
      downloadBuyersCsv(snapshot.buyers, stages);
      notify(`Downloaded ${snapshot.buyers.length} buyers as CSV.`);
    } else if (format === "markets_csv") {
      downloadMarketsCsv(snapshot.markets);
      notify(`Downloaded ${snapshot.markets.length} target markets as CSV.`);
    } else if (format === "report_md") {
      triggerBlobDownload(
        buildExecutiveMarkdownReport(snapshot),
        "shubh_bhoomi_executive_report.md",
        "text/markdown;charset=utf-8;"
      );
      notify("Downloaded Executive Intelligence Brief (.md).");
    } else if (format === "snapshot_json") {
      downloadSnapshotJson(snapshot);
      notify("Downloaded full trade snapshot (.json).");
    } else if (format === "print_pdf") {
      window.print();
    }
  };

  const handleInsightsUpdated = useCallback((updatedInsights: InsightsData) => {
    setSnapshot((prev) => (prev ? { ...prev, insights: updatedInsights } : prev));
  }, []);

  const handleVerifyBuyerWithAi = useCallback((buyer: BuyerRow) => {
    const siteHint = buyer.website_url ? ` (${buyer.website_url})` : "";
    setPendingChatPrompt(
      `Verify ${buyer.company_name} in ${buyer.country}${siteHint} live: check if their website is active right now, confirm current email/phone/WhatsApp contacts, check their product fit for our export commodity, and draft a crisp outreach pitch.`
    );
    setChatOpen(true);
  }, []);

  const handleAskAiAboutMarket = useCallback((market: MarketRow) => {
    setPendingChatPrompt(
      `Analyze ${market.country} (${market.top_suppliers_text}) in detail: why is India positioned well here, what pricing/competitor risks exist, and which verified buyers in ${market.country} should Shubh Bhoomi contact first?`
    );
    setChatOpen(true);
  }, []);

  const handleBackendStatusChange = useCallback(
    (status: BackendStatus, reqPasscode?: boolean) => {
      setBackendStatus(status);
      if (typeof reqPasscode === "boolean") setPasscodeRequired(reqPasscode);
    },
    []
  );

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
        hasSnapshot={Boolean(snapshot)}
        backendStatus={backendStatus}
        onRetryBackend={() => void checkBackendHealth()}
        onReloadSnapshot={() =>
          loadSnapshot(true, "Reloaded latest snapshot from Google Sheets.")
        }
        onExport={(fmt) => void handleExport(fmt)}
        onOpenChat={() => setChatOpen(true)}
        onOpenUpdateDialog={() => setDialogOpen(true)}
      />

      <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-4 sm:space-y-6 sm:px-6 sm:py-6 lg:px-8">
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
          <DashboardSkeleton />
        ) : snapshot ? (
          <>
            <KpiStrip kpis={snapshot.kpis} />
            <ChartsGrid markets={snapshot.markets} buyers={snapshot.buyers} />
            <AiInsightsPanel
              insights={snapshot.insights}
              hsCode={activeHsCode}
              backendStatus={backendStatus}
              passcodeRequired={passcodeRequired}
              onOpenUpdateDialog={() => setDialogOpen(true)}
              onOpenChat={() => setChatOpen(true)}
              onRetryBackend={() => void checkBackendHealth()}
              onInsightsUpdated={handleInsightsUpdated}
              onNotify={notify}
            />
            <MarketCards
              markets={snapshot.markets}
              onAskAiAboutMarket={handleAskAiAboutMarket}
            />
            <BuyersTable
              buyers={snapshot.buyers}
              onNotify={notify}
              onVerifyWithAi={handleVerifyBuyerWithAi}
            />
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
          className="fixed right-4 bottom-36 z-40 inline-flex items-center gap-2.5 rounded-full border border-slate-700 bg-slate-900 px-4 py-2.5 text-xs font-medium text-white shadow-xl transition hover:bg-slate-800 md:right-5 md:bottom-18"
        >
          <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-400" />
          <span className="max-w-[200px] truncate">{activeJob.step}</span>
          <span className="rounded-full bg-teal-500/20 px-2 py-0.5 text-[11px] font-semibold text-teal-300 tabular-nums">
            {activeJob.progress_pct}%
          </span>
        </button>
      ) : null}

      {/* Floating Bhoomi AI Mascot Launcher */}
      {!chatOpen && !dialogOpen ? (
        <button
          type="button"
          onClick={() => setChatOpen(true)}
          aria-label="Open Bhoomi AI Copilot"
          className="group fixed right-3.5 bottom-20 z-30 inline-flex items-center gap-2 rounded-full border border-teal-200/80 bg-white py-1.5 pr-3 pl-1.5 text-xs font-semibold text-[#1B365D] shadow-lg transition hover:-translate-y-0.5 hover:border-[#0F766E] hover:shadow-xl md:right-5 md:bottom-5 md:pr-3.5"
        >
          <span className="relative flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-[#1B365D] to-[#0F766E] p-1 shadow-xs">
            <AiMascot
              size="sm"
              mood={
                backendStatus === "ready"
                  ? "online"
                  : backendStatus === "checking"
                    ? "thinking"
                    : "offline"
              }
            />
            <span
              className={`absolute -top-0.5 -right-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-white ${
                backendStatus === "ready"
                  ? "bg-emerald-500"
                  : backendStatus === "checking"
                    ? "animate-pulse bg-amber-400"
                    : "bg-slate-400"
              }`}
            />
          </span>
          <span className="hidden sm:inline">Ask Bhoomi AI</span>
          <span className="sm:hidden">Bhoomi AI</span>
        </button>
      ) : null}

      {/* Auto-Dismissing Toast */}
      {toast ? (
        <div
          role="status"
          className="fixed bottom-36 left-1/2 z-[60] flex max-w-[90vw] -translate-x-1/2 items-center gap-2 rounded-full border border-slate-800 bg-slate-900 px-4 py-2 text-xs font-medium text-white shadow-lg md:bottom-5"
        >
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
          <span className="truncate">{toast}</span>
        </div>
      ) : null}

      <UpdateConfigDialog
        open={dialogOpen}
        presetsData={presetsData}
        activeHsCode={activeHsCode}
        onClose={() => setDialogOpen(false)}
        onJobUpdate={setActiveJob}
        onBackendStatusChange={handleBackendStatusChange}
        onCompleted={async (completedHs) => {
          const nextHs = completedHs || activeHsCode;
          if (nextHs !== activeHsCode) setActiveHsCode(nextHs);
          await refreshProducts();
          await loadSnapshot(true, `Research update complete for HS ${nextHs} — dashboard synced.`, nextHs);
        }}
      />

      <AiCopilotDrawer
        open={chatOpen}
        onClose={() => setChatOpen(false)}
        snapshot={snapshot}
        hsCode={activeHsCode}
        backendStatus={backendStatus}
        onRetryBackend={() => void checkBackendHealth()}
        pendingPrompt={pendingChatPrompt}
        onConsumePendingPrompt={() => setPendingChatPrompt(null)}
        onNotify={notify}
      />
    </div>
  );
}