// frontend/components/UpdateConfigDialog.tsx
"use client";

import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Play,
  RotateCcw,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import {
  fetchJobStatus,
  getStoredPasscode,
  pingBackendHealth,
  setStoredPasscode,
  startResearchJob,
} from "@/lib/api";
import type {
  BackendStatus,
  JobStatusResponse,
  PresetsResponse,
  UpdateRequestPayload,
} from "@/lib/types";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

interface UpdateConfigDialogProps {
  open: boolean;
  presetsData: PresetsResponse;
  activeHsCode?: string;
  onClose: () => void;
  onCompleted: (completedHsCode?: string) => Promise<void>;
  onJobUpdate?: (job: JobStatusResponse | null) => void;
  onBackendStatusChange?: (status: BackendStatus, passcodeRequired?: boolean) => void;
}

function formatElapsed(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export default function UpdateConfigDialog({
  open,
  presetsData,
  activeHsCode,
  onClose,
  onCompleted,
  onJobUpdate,
  onBackendStatusChange,
}: UpdateConfigDialogProps) {
  const [selectedHs, setSelectedHs] = useState(activeHsCode || "281511");
  const [useCustomHs, setUseCustomHs] = useState(false);
  const [customHs, setCustomHs] = useState("");
  const [customProductName, setCustomProductName] = useState("");
  const [customSectorTerms, setCustomSectorTerms] = useState("");
  const [customSheetUrl, setCustomSheetUrl] = useState("");
  const [period, setPeriod] = useState("2024");
  const [selectionMode, setSelectionMode] = useState<"focus_markets" | "global_top_n">(
    "focus_markets"
  );
  const [topNCountries, setTopNCountries] = useState(3);
  const [buyersPerCountry, setBuyersPerCountry] = useState(3);
  const [refreshMarkets, setRefreshMarkets] = useState(false);
  const [refreshBuyers, setRefreshBuyers] = useState(true);
  const [generateInsights, setGenerateInsights] = useState(true);
  const [syncSheets, setSyncSheets] = useState(true);
  const [passcode, setPasscode] = useState(() => getStoredPasscode());
  const [showPasscode, setShowPasscode] = useState(false);

  const [engineState, setEngineState] = useState<BackendStatus>("checking");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  useBodyScrollLock(open);
  const [job, setJob] = useState<JobStatusResponse | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  const logsEndRef = useRef<HTMLDivElement | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const pollFailuresRef = useRef(0);
  const onCompletedRef = useRef(onCompleted);
  const onJobUpdateRef = useRef(onJobUpdate);

  useEffect(() => {
    onCompletedRef.current = onCompleted;
  }, [onCompleted]);

  useEffect(() => {
    onJobUpdateRef.current = onJobUpdate;
  }, [onJobUpdate]);

  const isRunning = job?.status === "queued" || job?.status === "running";

  const checkHealth = () => {
    setEngineState("checking");
    onBackendStatusChange?.("checking");
    pingBackendHealth().then((health) => {
      const next: BackendStatus = health?.status === "ok" ? "ready" : "sleeping";
      setEngineState(next);
      onBackendStatusChange?.(next, health?.passcode_required);
    });
  };

  // Wake Render free tier in the background whenever the dialog opens & align default HS
  useEffect(() => {
    if (!open) return;
    let active = true;
    const isPreset = presetsData.presets.some((p) => p.hs_code === activeHsCode);
    const alignTimer = setTimeout(() => {
      if (!active || !activeHsCode) return;
      if (isPreset) {
        setUseCustomHs(false);
        setSelectedHs(activeHsCode);
      }
    }, 0);
    pingBackendHealth().then((health) => {
      if (!active) return;
      const saved = getStoredPasscode();
      if (saved) setPasscode((prev) => prev || saved);
      const next: BackendStatus = health?.status === "ok" ? "ready" : "sleeping";
      setEngineState(next);
      onBackendStatusChange?.(next, health?.passcode_required);
    });
    return () => {
      active = false;
      clearTimeout(alignTimer);
    };
  }, [open, activeHsCode, presetsData.presets, onBackendStatusChange]);

  // Close / minimize cleanly on Escape
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  // Elapsed timer while a job is queued or running
  useEffect(() => {
    if (!isRunning) return;
    const id = setInterval(() => {
      setElapsedSec((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(id);
  }, [isRunning]);

  // Clean up polling only on full unmount (closing hides modal while keeping live polling)
  useEffect(() => {
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  useEffect(() => {
    if (open && job?.logs?.length) {
      logsEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [open, job?.logs?.length]);

  if (!open) return null;

  const isDefaultWeightedTen =
    !useCustomHs &&
    selectedHs === "281511" &&
    selectionMode === "focus_markets" &&
    topNCountries === 3 &&
    buyersPerCountry === 3;

  const effectiveCountries =
    selectionMode === "focus_markets" ? Math.min(topNCountries, 5) : topNCountries;
  const estimatedBuyers = isDefaultWeightedTen ? 10 : effectiveCountries * buyersPerCountry;

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    setError("");

    const hsCode = useCustomHs ? customHs.trim() : selectedHs;
    if (!/^\d{4,6}$/.test(hsCode)) {
      setError("HS Code must be a 4-to-6 digit numeric code (e.g., 281511 or 2840).");
      return;
    }

    const payload: UpdateRequestPayload = {
      hs_code: hsCode,
      product_name: useCustomHs ? customProductName.trim() : "",
      sector_terms: useCustomHs ? customSectorTerms.trim() : "",
      custom_sheet_id: customSheetUrl.trim() || undefined,
      period,
      selection_mode: selectionMode,
      top_n_countries: topNCountries,
      buyers_per_country: buyersPerCountry,
      refresh_markets: refreshMarkets,
      refresh_buyers: refreshBuyers,
      generate_insights: generateInsights,
      sync_sheets: syncSheets,
    };

    try {
      setSubmitting(true);
      setElapsedSec(0);
      pollFailuresRef.current = 0;

      const started = await startResearchJob(payload, passcode);
      if (passcode) setStoredPasscode(passcode);
      setJob(started);
      onJobUpdateRef.current?.(started);

      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const updated = await fetchJobStatus(started.job_id);
          pollFailuresRef.current = 0;
          setJob(updated);
          onJobUpdateRef.current?.(updated);

          if (updated.status === "completed") {
            if (pollRef.current) clearInterval(pollRef.current);
            pollRef.current = null;
            await onCompletedRef.current(hsCode);
          } else if (updated.status === "failed") {
            if (pollRef.current) clearInterval(pollRef.current);
            pollRef.current = null;
          }
        } catch (pollErr) {
          pollFailuresRef.current += 1;
          const msg =
            pollErr instanceof Error ? pollErr.message : "Lost connection polling job.";
          if (pollFailuresRef.current >= 5) {
            if (pollRef.current) clearInterval(pollRef.current);
            pollRef.current = null;
            setError(`Stopped polling after 5 failed attempts: ${msg}`);
          } else {
            setError(`Temporary polling hiccup (${pollFailuresRef.current}/5): ${msg}`);
          }
        }
      }, 2500);
    } catch (runErr) {
      setError(runErr instanceof Error ? runErr.message : "Failed to start research pipeline.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/55 p-0 sm:items-center sm:p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="update-dialog-title"
        className="relative flex max-h-[92dvh] w-full max-w-2xl flex-col overflow-hidden rounded-t-2xl border border-slate-200 bg-white shadow-2xl sm:rounded-2xl"
      >
        {/* Sticky Header */}
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 px-4 py-3.5 sm:px-6 sm:py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 id="update-dialog-title" className="text-base font-bold text-slate-900">
                Configure &amp; Run Research Update
              </h2>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  engineState === "ready"
                    ? "bg-emerald-50 text-emerald-700"
                    : engineState === "checking"
                      ? "bg-amber-50 text-amber-700"
                      : "bg-slate-100 text-slate-600"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    engineState === "ready"
                      ? "bg-emerald-500"
                      : engineState === "checking"
                        ? "animate-pulse bg-amber-500"
                        : "bg-slate-400"
                  }`}
                />
                {engineState === "ready"
                  ? "Engine online"
                  : engineState === "checking"
                    ? "Waking backend..."
                    : "Backend offline"}
              </span>
              {engineState === "sleeping" ? (
                <button
                  type="button"
                  onClick={checkHealth}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1D4ED8] hover:underline"
                >
                  <RotateCcw className="h-3 w-3" />
                  Retry
                </button>
              ) : null}
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Runs UN Comtrade, buyer scraping, AI recommendations, and updates Google Sheets on demand.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={isRunning ? "Minimize dialog" : "Close dialog"}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4.5 w-4.5" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 sm:py-5">
          <form id="update-research-form" onSubmit={handleRun} className="space-y-5">
            {/* Domain Presets */}
            <div>
              <div className="mb-2 flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-800">
                  Target Product / HS Domain
                </label>
                <button
                  type="button"
                  onClick={() => setUseCustomHs((v) => !v)}
                  className="text-xs font-medium text-[#1D4ED8] hover:underline"
                >
                  {useCustomHs ? "Use preset instead" : "+ Custom HS code"}
                </button>
              </div>

              {!useCustomHs ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {presetsData.presets.map((p) => {
                    const active = selectedHs === p.hs_code;
                    return (
                      <button
                        key={p.hs_code}
                        type="button"
                        onClick={() => setSelectedHs(p.hs_code)}
                        className={`rounded-xl border p-3 text-left transition ${
                          active
                            ? "border-[#1B365D] bg-[#1B365D]/5 ring-1 ring-[#1B365D]"
                            : "border-slate-200 bg-white hover:border-slate-300"
                        }`}
                      >
                        <p className="text-xs font-bold text-slate-900">{p.label}</p>
                        <p className="mt-0.5 text-[11px] font-medium text-[#0F766E]">
                          HS {p.hs_code}
                        </p>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="space-y-2.5">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <input
                      type="text"
                      value={customHs}
                      onChange={(e) => setCustomHs(e.target.value.replace(/\D/g, ""))}
                      placeholder="e.g., 284019"
                      maxLength={6}
                      inputMode="numeric"
                      className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-[#1B365D] focus:outline-none"
                    />
                    <input
                      type="text"
                      value={customProductName}
                      onChange={(e) => setCustomProductName(e.target.value)}
                      placeholder="Product name (e.g., Disodium Tetraborate)"
                      className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-[#1B365D] focus:outline-none sm:col-span-2"
                    />
                  </div>
                  <input
                    type="text"
                    value={customSectorTerms}
                    onChange={(e) => setCustomSectorTerms(e.target.value)}
                    placeholder="Target end-use sectors (optional, e.g., glass manufacturing, ceramic tiles, fertilizers)"
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-[#1B365D] focus:outline-none"
                  />
                </div>
              )}
              <div className="mt-2.5">
                <input
                  type="text"
                  value={customSheetUrl}
                  onChange={(e) => setCustomSheetUrl(e.target.value)}
                  placeholder="Optional standalone Google Sheet URL/ID (leave blank to use master multi-tab Sheet)"
                  className="w-full rounded-lg border border-dashed border-slate-300 bg-slate-50/70 px-3 py-1.5 text-[11px] text-slate-700 placeholder:text-slate-400 focus:border-[#0F766E] focus:bg-white focus:outline-none"
                />
              </div>
            </div>

            {/* Selection Mode & Year */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <label className="mb-1.5 block text-xs font-semibold text-slate-800">
                  Market Selection Strategy
                </label>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {presetsData.selection_modes.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setSelectionMode(m.id)}
                      className={`rounded-lg border px-3 py-2 text-left text-xs font-medium transition ${
                        selectionMode === m.id
                          ? "border-[#0F766E] bg-teal-50 text-[#0F766E]"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-800">
                  Trade Data Year
                </label>
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 focus:border-[#1B365D] focus:outline-none"
                >
                  <option value="2024">2024 (Recommended)</option>
                  <option value="2023">2023</option>
                  <option value="2025">2025 (Partial data)</option>
                </select>
              </div>
            </div>

            {/* Counts */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-800">Top Countries</span>
                  <span className="rounded bg-white px-2 py-0.5 font-bold text-[#1B365D] tabular-nums ring-1 ring-slate-200">
                    {topNCountries}
                  </span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={20}
                  value={topNCountries}
                  onChange={(e) => setTopNCountries(Number(e.target.value))}
                  className="mt-2.5 w-full accent-[#1B365D]"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  {selectionMode === "focus_markets"
                    ? `Focus Markets uses up to 5 core African countries (effective: ${effectiveCountries}). Switch to Global Top N to scan 10+ countries.`
                    : "Up to 20 markets (API supports up to 30)"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-800">Buyers per Country</span>
                  <span className="rounded bg-white px-2 py-0.5 font-bold text-[#0F766E] tabular-nums ring-1 ring-slate-200">
                    {buyersPerCountry}
                  </span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={200}
                  value={buyersPerCountry}
                  onChange={(e) => setBuyersPerCountry(Number(e.target.value))}
                  className="mt-2.5 w-full accent-[#0F766E]"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  Approx. {Math.min(1000, estimatedBuyers)} buyers (v2 async pool, capped at 1,000/run)
                </p>
              </div>
            </div>

            {/* Checkboxes */}
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {[
                { label: "Force refresh UN Comtrade stats", checked: refreshMarkets, set: setRefreshMarkets },
                { label: "Re-scrape fresh buyers", checked: refreshBuyers, set: setRefreshBuyers },
                { label: "Generate AI recommendations", checked: generateInsights, set: setGenerateInsights },
                { label: "Sync formatted tabs to Google Sheet", checked: syncSheets, set: setSyncSheets },
              ].map((opt) => (
                <label
                  key={opt.label}
                  className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-700 transition hover:bg-slate-50"
                >
                  <input
                    type="checkbox"
                    checked={opt.checked}
                    onChange={(e) => opt.set(e.target.checked)}
                    className="h-3.5 w-3.5 rounded accent-[#1B365D]"
                  />
                  {opt.label}
                </label>
              ))}
            </div>

            {/* Passcode with Eye / EyeOff Toggle */}
            <div>
              <label
                htmlFor="demo-passcode-input"
                className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-800"
              >
                <Lock className="h-3.5 w-3.5 text-slate-400" />
                Demo Run Passcode
              </label>
              <div className="relative">
                <input
                  id="demo-passcode-input"
                  type={showPasscode ? "text" : "password"}
                  autoComplete="off"
                  value={passcode}
                  onChange={(e) => {
                    setPasscode(e.target.value);
                    if (error) setError("");
                  }}
                  placeholder="Matches DEMO_RUN_PASSCODE on backend"
                  className="w-full rounded-lg border border-slate-200 py-2 pr-10 pl-3 text-xs text-slate-800 focus:border-[#1B365D] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPasscode((prev) => !prev)}
                  aria-label={showPasscode ? "Hide passcode" : "Show passcode"}
                  title={showPasscode ? "Hide passcode" : "Show passcode"}
                  className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
                >
                  {showPasscode ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
              {engineState === "checking" ? (
                <p className="mt-1.5 text-[11px] text-amber-700">
                  Render free tier may take ~30–60s to wake after idle time; you can configure settings while it starts.
                </p>
              ) : null}
            </div>

            {error ? (
              <div className="flex items-start justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">
                <div className="flex items-start gap-2">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setError("")}
                  aria-label="Dismiss error"
                  className="rounded p-0.5 text-rose-500 hover:bg-rose-100"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : null}

            {/* Live Progress & Terminal Stream */}
            {job ? (
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-950 text-slate-100">
                <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
                  <div className="flex min-w-0 items-center gap-2 text-xs font-medium">
                    {job.status === "completed" ? (
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                    ) : job.status === "failed" ? (
                      <XCircle className="h-4 w-4 shrink-0 text-rose-400" />
                    ) : (
                      <Loader2 className="h-4 w-4 shrink-0 animate-spin text-teal-400" />
                    )}
                    <span className="truncate">{job.step}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-3 text-[11px] font-semibold text-slate-400 tabular-nums">
                    <span>
                      {job.runtime_sec ? `${job.runtime_sec}s` : formatElapsed(elapsedSec)}
                    </span>
                    <span>{job.progress_pct}%</span>
                  </div>
                </div>
                <div className="h-1.5 w-full bg-slate-800">
                  <div
                    className={`h-full transition-all duration-300 ${
                      job.status === "failed" ? "bg-rose-500" : "bg-teal-400"
                    }`}
                    style={{ width: `${job.progress_pct}%` }}
                  />
                </div>
                <div className="max-h-44 overflow-y-auto overscroll-contain px-4 py-3 font-mono text-[11px] leading-relaxed text-slate-300">
                  <div className="mb-1 flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-slate-500">
                    <Terminal className="h-3 w-3" />
                    Pipeline log · job {job.job_id}
                  </div>
                  {job.logs.map((line, i) => (
                    <p key={i} className="whitespace-pre-wrap break-words">
                      {line}
                    </p>
                  ))}
                  {job.error ? (
                    <p className="mt-1 text-rose-400">{job.error}</p>
                  ) : null}
                  <div ref={logsEndRef} />
                </div>
              </div>
            ) : null}
          </form>
        </div>

        {/* Sticky Footer */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-slate-200 bg-slate-50/80 px-4 py-3 sm:px-6 sm:py-3.5">
          <p className="text-[11px] text-slate-500">
            {isRunning
              ? "Safe to minimize — pipeline continues in the background."
              : "Press Esc to close."}
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              {isRunning ? "Minimize" : job?.status === "completed" ? "Close" : "Cancel"}
            </button>
            <button
              type="submit"
              form="update-research-form"
              disabled={submitting || isRunning}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-[#132846] disabled:opacity-60"
            >
              {submitting || isRunning ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Running...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  Run Research Update
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}