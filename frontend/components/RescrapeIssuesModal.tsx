// frontend/components/RescrapeIssuesModal.tsx
"use client";

import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Loader2,
  Play,
  RefreshCw,
  Square,
  Terminal,
  X,
} from "lucide-react";
import {
  type RescrapeScope,
  type RescrapeSummary,
  organizeSheetBuyersApi,
  streamRescrapeIssues,
} from "@/lib/v2-api";
import { ConfirmDialog } from "./shell/PagePrimitives";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

let _globalLogId = 0;

function makeLogId(): string {
  _globalLogId += 1;
  return `${Date.now()}-${_globalLogId}-${Math.random().toString(36).slice(2, 7)}`;
}

interface LogEntry {
  id: string;
  level: "info" | "ok" | "warn" | "error" | "dim";
  line: string;
  ts: string;
}

const SCOPE_OPTIONS: { id: RescrapeScope; label: string; desc: string }[] = [
  { id: "issues", label: "All Issue Sites", desc: "Unreachable, timeouts, SSL, 403 & skipped" },
  { id: "unreachable", label: "Unreachable Only", desc: "Timeouts, DNS, SSL & 404/5xx errors" },
  { id: "bot_protected", label: "Bot-Protected / 403", desc: "WAF or challenge pages" },
  { id: "missing_contacts", label: "Missing Contacts", desc: "Sites without email or phone" },
];

export default function RescrapeIssuesModal({
  open,
  passcode,
  selectedIds = [],
  initialScope = "issues",
  issueCount,
  onClose,
  onComplete,
}: {
  open: boolean;
  passcode: string;
  selectedIds?: number[];
  initialScope?: RescrapeScope;
  issueCount?: number;
  onClose: () => void;
  onComplete?: (summary: RescrapeSummary | null) => void;
}) {
  useBodyScrollLock(open);
  const [scope, setScope] = useState<RescrapeScope>(initialScope);
  const [syncSheets, setSyncSheets] = useState(true);
  const [moveIssuesToTab, setMoveIssuesToTab] = useState(true);
  const [organizing, setOrganizing] = useState(false);
  const [confirmOrganizeOpen, setConfirmOrganizeOpen] = useState(false);
  const [verifyMx, setVerifyMx] = useState(true);
  const [checkRobots, setCheckRobots] = useState(true);
  const [running, setRunning] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [progress, setProgress] = useState<{ done: number; total: number }>({ done: 0, total: 0 });
  const [summary, setSummary] = useState<RescrapeSummary | null>(null);
  const [errorMsg, setErrorMsg] = useState("");

  const abortRef = useRef<AbortController | null>(null);
  const logEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      setScope(selectedIds.length > 0 && initialScope === "selected" ? "selected" : initialScope);
      setErrorMsg("");
    }, 0);
    return () => {
      window.clearTimeout(t);
      abortRef.current?.abort();
    };
  }, [open, initialScope, selectedIds.length]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs]);

  if (!open) return null;

  const pushLog = (level: LogEntry["level"], line: string) => {
    const now = new Date();
    const ts = now.toTimeString().slice(0, 8);
    setLogs((prev) => [...prev.slice(-400), { id: makeLogId(), level, line, ts }]);
  };

  const handleStart = async () => {
    setErrorMsg("");
    setSummary(null);
    setLogs([]);
    setProgress({ done: 0, total: 0 });
    setRunning(true);
    const controller = new AbortController();
    abortRef.current = controller;
    let finalSummary: RescrapeSummary | null = null;

    try {
      await streamRescrapeIssues(
        {
          scope,
          buyer_ids: scope === "selected" ? selectedIds : undefined,
          sync_sheets: syncSheets,
          move_issues_to_tab: moveIssuesToTab,
          verify_mx: verifyMx,
          check_robots: checkRobots,
          max_items: 150,
        },
        passcode,
        (evt) => {
          if (evt.type === "start") {
            setProgress({ done: 0, total: evt.total || 0 });
          } else if (evt.type === "item") {
            setProgress({ done: evt.done || 0, total: evt.total || 0 });
            if (evt.line) pushLog(evt.level || "info", evt.line);
          } else if (evt.type === "log" && evt.line) {
            pushLog(evt.level || "info", evt.line);
          } else if (evt.type === "done" && evt.summary) {
            finalSummary = evt.summary;
            setSummary(evt.summary);
          }
        },
        controller.signal
      );
      onComplete?.(finalSummary);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        pushLog("warn", "[Stopped] Re-scrape cancelled by user. Rows already completed remain saved.");
      } else {
        const msg = err instanceof Error ? err.message : "Failed to re-scrape issue sites.";
        setErrorMsg(msg);
        pushLog("error", `[Error] ${msg}`);
      }
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleOrganizeOnly = async () => {
    setConfirmOrganizeOpen(false);
    setOrganizing(true);
    setErrorMsg("");
    pushLog("info", "[Sheets] Sorting 2_Verified_Buyers vs 6_Manual_Check_Issues (no rows deleted)...");
    try {
      const res = await organizeSheetBuyersApi(passcode);
      if (res.skipped) {
        pushLog("warn", `[Sheets] ${res.skipped}`);
      } else {
        pushLog(
          "ok",
          `[Sheets] Done! ${res.verified_count} clean in 2_Verified_Buyers · ${res.manual_count} in 6_Manual_Check_Issues (moved ${res.moved_to_manual}→manual, ${res.moved_to_verified}→verified).`
        );
      }
      onComplete?.(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to organize sheet tabs.";
      setErrorMsg(msg);
      pushLog("error", `[Sheets] ${msg}`);
    } finally {
      setOrganizing(false);
    }
  };

  const pct = progress.total > 0 ? Math.min(100, Math.round((progress.done / progress.total) * 100)) : 0;

  const levelClass = (lv: LogEntry["level"]) => {
    if (lv === "ok") return "text-emerald-300";
    if (lv === "warn") return "text-amber-300";
    if (lv === "error") return "text-rose-300";
    if (lv === "dim") return "text-slate-400";
    return "text-sky-200";
  };

  return (
    <div
      className="fixed inset-0 z-[65] flex items-center justify-center bg-slate-900/60 p-3 sm:p-5"
      onClick={() => !running && onClose()}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div className="flex items-start gap-2.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-[#0F766E]">
              <RefreshCw className={`h-4.5 w-4.5 ${running ? "animate-spin" : ""}`} />
            </span>
            <div>
              <h2 className="text-sm font-bold text-slate-900 sm:text-base">
                Retry Issue Websites Only
              </h2>
              <p className="text-[11.5px] text-slate-500">
                Re-scrapes only failed/flagged rows, keeps healthy leads untouched, and updates matching rows in Google Sheets without wiping it.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={running}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Controls */}
        <div className="space-y-3 border-b border-slate-200 bg-slate-50/70 px-5 py-3.5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {SCOPE_OPTIONS.map((opt) => {
              const active = scope === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  disabled={running}
                  onClick={() => setScope(opt.id)}
                  className={`rounded-xl border px-3 py-2 text-left transition ${
                    active
                      ? "border-[#0F766E] bg-teal-50/70 ring-1 ring-[#0F766E]/30"
                      : "border-slate-200 bg-white hover:border-slate-300"
                  } disabled:opacity-60`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900">{opt.label}</span>
                    {opt.id === "issues" && typeof issueCount === "number" ? (
                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800 tabular-nums">
                        {issueCount}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-[10.5px] text-slate-500">{opt.desc}</p>
                </button>
              );
            })}
            {selectedIds.length > 0 ? (
              <button
                type="button"
                disabled={running}
                onClick={() => setScope("selected")}
                className={`rounded-xl border px-3 py-2 text-left transition sm:col-span-2 ${
                  scope === "selected"
                    ? "border-[#1B365D] bg-blue-50/70 ring-1 ring-[#1B365D]/30"
                    : "border-slate-200 bg-white hover:border-slate-300"
                } disabled:opacity-60`}
              >
                <span className="text-xs font-bold text-slate-900">
                  Selected Leads Only ({selectedIds.length})
                </span>
                <p className="mt-0.5 text-[10.5px] text-slate-500">
                  Retry only the exact rows you checked in the table.
                </p>
              </button>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[11.5px] text-slate-700">
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={syncSheets}
                disabled={running}
                onChange={(e) => setSyncSheets(e.target.checked)}
                className="accent-[#0F766E]"
              />
              <span>Update matching rows in Google Sheet (in place)</span>
            </label>
            <label
              className="inline-flex cursor-pointer items-center gap-1.5"
              title="Automatically move issue rows into the 6_Manual_Check_Issues tab and keep 2_Verified_Buyers clean"
            >
              <input
                type="checkbox"
                checked={moveIssuesToTab}
                disabled={running || !syncSheets}
                onChange={(e) => setMoveIssuesToTab(e.target.checked)}
                className="accent-[#0F766E]"
              />
              <span>Sort issues → Manual tab</span>
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={verifyMx}
                disabled={running}
                onChange={(e) => setVerifyMx(e.target.checked)}
                className="accent-[#0F766E]"
              />
              <span>Verify email MX</span>
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={checkRobots}
                disabled={running}
                onChange={(e) => setCheckRobots(e.target.checked)}
                className="accent-[#0F766E]"
              />
              <span>Respect robots.txt</span>
            </label>
          </div>
        </div>

        {/* Progress Bar & Summary */}
        {(running || progress.total > 0 || summary) ? (
          <div className="border-b border-slate-200 bg-white px-5 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
              <span className="font-semibold text-slate-700 tabular-nums">
                {running ? `Checking ${progress.done} of ${progress.total} sites…` : summary ? "Completed" : "Ready"}
              </span>
              {summary ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700">
                    {summary.fixed} fixed
                  </span>
                  <span className="rounded-full bg-blue-50 px-2 py-0.5 font-semibold text-blue-700">
                    +{summary.new_emails} emails
                  </span>
                  <span className="rounded-full bg-violet-50 px-2 py-0.5 font-semibold text-violet-700">
                    +{summary.new_phones} phones
                  </span>
                  <span className="rounded-full bg-teal-50 px-2 py-0.5 font-semibold text-[#0F766E]">
                    {summary.sheets_updated} sheet rows
                  </span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600 tabular-nums">
                    {summary.elapsed_sec}s
                  </span>
                </div>
              ) : (
                <span className="font-semibold text-[#0F766E] tabular-nums">{pct}%</span>
              )}
            </div>
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#1B365D] to-[#0F766E] transition-all duration-300"
                style={{ width: `${summary ? 100 : pct}%` }}
              />
            </div>
          </div>
        ) : null}

        {/* Live Terminal Output */}
        <div className="flex min-h-[240px] flex-1 flex-col bg-slate-950 p-4 font-mono text-[11px] leading-relaxed text-slate-200">
          <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2 text-[10.5px] text-slate-400">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-300">
              <Terminal className="h-3.5 w-3.5 text-emerald-400" />
              Live Scraper Terminal
            </span>
            <span>{logs.length} lines</span>
          </div>
          <div className="flex-1 overflow-y-auto overscroll-contain space-y-1 pr-1">
            {logs.length === 0 ? (
              <p className="text-slate-500">
                Click <span className="text-slate-300">Start Re-scrape</span> below to stream live progress for each website, contact recovery, and Google Sheet row updates.
              </p>
            ) : (
              logs.map((entry) => (
                <div key={entry.id} className="flex gap-2 break-words">
                  <span className="shrink-0 text-slate-600">{entry.ts}</span>
                  <span className={levelClass(entry.level)}>{entry.line}</span>
                </div>
              ))
            )}
            <div ref={logEndRef} />
          </div>
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-white px-5 py-3">
          {errorMsg ? (
            <span className="text-[11px] font-medium text-rose-600">{errorMsg}</span>
          ) : summary ? (
            <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Database & sheet updated — only targeted rows were touched.
            </span>
          ) : (
            <span className="text-[11px] text-slate-500">
              Uses the upgraded HTTP/2, gzip, SSL, HTTP & JSON-LD scraper ladder.
            </span>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {running ? (
              <button
                type="button"
                onClick={handleStop}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-slate-200 px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Close
                </button>
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#0b5c56]"
                >
                  {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                  {summary ? "Run Again" : "Start Re-scrape"}
                </button>
                <span className="mx-1 hidden h-5 w-px bg-slate-200 sm:inline-block" aria-hidden="true" />
                <button
                  type="button"
                  disabled={organizing}
                  onClick={() => setConfirmOrganizeOpen(true)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px] font-medium text-slate-600 hover:border-amber-300 hover:bg-amber-50 hover:text-amber-900 disabled:opacity-60"
                  title="Rare utility: move all manual-check / issue rows out of 2_Verified_Buyers into 6_Manual_Check_Issues (asks confirmation first)"
                >
                  {organizing ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
                  Move Manual → Tab
                </button>
              </>
            )}
          </div>
        </div>
      </div>
      <ConfirmDialog
        open={confirmOrganizeOpen}
        title="Move Manual Entries to Separate Tab?"
        message="All unreachable, bot-protected, foreign-phone, or missing-contact rows will be sorted from 2_Verified_Buyers into 6_Manual_Check_Issues. Zero rows will be deleted and all clickable links and phone numbers are preserved."
        confirmLabel="Move to Manual Tab"
        busy={organizing}
        onCancel={() => setConfirmOrganizeOpen(false)}
        onConfirm={() => void handleOrganizeOnly()}
      />
    </div>
  );
}
