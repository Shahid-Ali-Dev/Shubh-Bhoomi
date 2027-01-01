// frontend/components/AiInsightsPanel.tsx
"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CalendarCheck2,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  RefreshCw,
  RotateCcw,
  BrainCircuit,
  Target,
  X,
} from "lucide-react";
import {
  getStoredPasscode,
  refreshAiInsights,
  setStoredPasscode,
} from "@/lib/api";
import type { BackendStatus, InsightsData } from "@/lib/types";
import AiMascot from "./AiMascot";

interface AiInsightsPanelProps {
  insights: InsightsData | null;
  hsCode?: string;
  backendStatus: BackendStatus;
  passcodeRequired: boolean;
  onOpenUpdateDialog: () => void;
  onOpenChat: () => void;
  onRetryBackend: () => void;
  onInsightsUpdated: (insights: InsightsData) => void;
  onNotify?: (message: string) => void;
}

export default function AiInsightsPanel({
  insights,
  hsCode = "",
  backendStatus,
  passcodeRequired,
  onOpenUpdateDialog,
  onOpenChat,
  onRetryBackend,
  onInsightsUpdated,
  onNotify,
}: AiInsightsPanelProps) {
  const [refreshing, setRefreshing] = useState(false);
  const [showRefreshBar, setShowRefreshBar] = useState(false);
  const [focusPrompt, setFocusPrompt] = useState("");
  const [passcodeInput, setPasscodeInput] = useState(() => getStoredPasscode());
  const [showPasscode, setShowPasscode] = useState(false);
  const [error, setError] = useState("");
  const [lastModel, setLastModel] = useState("");

  const backendReady = backendStatus === "ready";

  async function executeRefresh(codeToUse: string, angle: string) {
    if (!backendReady || refreshing) return;
    setError("");
    setRefreshing(true);
    try {
      const res = await refreshAiInsights(codeToUse, angle, hsCode);
      if (codeToUse) setStoredPasscode(codeToUse);
      onInsightsUpdated(res.insights);
      setLastModel(res.model_used);
      setShowRefreshBar(false);
      setFocusPrompt("");
      onNotify?.(
        res.synced_to_sheet
          ? `Refreshed AI strategy via ${res.model_used} & synced to Google Sheets.`
          : `Refreshed AI strategy via ${res.model_used}.`
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to refresh AI insights.";
      setError(msg);
      if (msg.toLowerCase().includes("passcode")) {
        setShowRefreshBar(true);
      }
    } finally {
      setRefreshing(false);
    }
  }

  function handleQuickRefreshClick() {
    if (!backendReady || refreshing) return;
    const saved = getStoredPasscode();
    if (passcodeRequired && !saved) {
      setPasscodeInput("");
      setShowRefreshBar(true);
      return;
    }
    void executeRefresh(saved, focusPrompt);
  }

  const refreshBar = showRefreshBar ? (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void executeRefresh(passcodeInput, focusPrompt);
      }}
      className="mt-3 rounded-xl border border-violet-200 bg-white p-3.5 shadow-2xs"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold text-slate-800">
          Regenerate AI Strategy (Synced to Google Sheets)
        </p>
        <button
          type="button"
          onClick={() => {
            setShowRefreshBar(false);
            setError("");
          }}
          className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-12">
        <input
          type="text"
          value={focusPrompt}
          onChange={(e) => setFocusPrompt(e.target.value)}
          placeholder="Optional focus angle (e.g., WhatsApp-first outreach or Nigeria soap buyers)"
          maxLength={300}
          className={`rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-violet-600 focus:outline-none ${
            passcodeRequired ? "sm:col-span-6" : "sm:col-span-9"
          }`}
        />
        {passcodeRequired ? (
          <div className="relative sm:col-span-3">
            <Lock className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type={showPasscode ? "text" : "password"}
              value={passcodeInput}
              onChange={(e) => setPasscodeInput(e.target.value)}
              placeholder="Demo passcode"
              required
              className="w-full rounded-lg border border-slate-200 py-1.5 pr-8 pl-8 text-xs text-slate-800 focus:border-violet-600 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => setShowPasscode((v) => !v)}
              className="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
            >
              {showPasscode ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            </button>
          </div>
        ) : null}
        <button
          type="submit"
          disabled={!backendReady || refreshing}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-violet-700 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-violet-800 disabled:opacity-50 sm:col-span-3"
        >
          {refreshing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BrainCircuit className="h-3.5 w-3.5" />}
          {refreshing ? "Generating..." : "Generate New AI"}
        </button>
      </div>
      {error ? <p className="mt-2 text-[11.5px] font-medium text-rose-600">{error}</p> : null}
    </form>
  ) : error ? (
    <div className="mt-3 flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
      <span>{error}</span>
      <button type="button" onClick={() => setError("")} className="text-rose-500 hover:text-rose-700">
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  ) : null;

  if (!insights || (!insights.executive_summary && !insights.outreach_priority.length)) {
    return (
      <section className="rounded-xl border border-dashed border-violet-200 bg-violet-50/50 p-5">
        <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-violet-100 text-violet-700">
              <BrainCircuit className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                AI Go-To-Market Recommendations
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">
                No AI strategy tab (<code className="rounded bg-white px-1 py-0.5">{hsCode ? `${hsCode}_*_Insights` : "Insights"}</code>) is saved for this HS code yet.
                {backendReady
                  ? " Generate it directly from your active Sheet data or run a full pipeline update."
                  : " Wake the backend API to generate AI insights."}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleQuickRefreshClick}
              disabled={!backendReady || refreshing}
              title={backendReady ? "Generate AI insights from current Sheet data" : "Backend offline — wake API first"}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-violet-700 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-violet-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {refreshing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BrainCircuit className="h-3.5 w-3.5" />}
              {refreshing ? "Generating..." : "Generate Insights"}
            </button>
            <button
              type="button"
              onClick={onOpenUpdateDialog}
              className="shrink-0 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              Full Pipeline
            </button>
          </div>
        </div>
        {refreshBar}
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-violet-200/80 bg-gradient-to-br from-white via-white to-violet-50/40 p-5 shadow-xs sm:p-6">
      <div className="flex flex-col gap-3 border-b border-slate-100 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-100 text-violet-700">
            <BrainCircuit className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-slate-900">
              AI Strategic Recommendations
            </h2>
            {insights.meta ? (
              <p className="text-[11px] text-slate-500">
                {insights.meta}
                {lastModel ? ` · ${lastModel}` : ""}
              </p>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex w-fit items-center rounded-full bg-violet-50 px-2.5 py-0.5 text-[11px] font-medium text-violet-700 ring-1 ring-inset ring-violet-600/20">
            Cached in Sheet · Zero Load Cost
          </span>

          <button
            type="button"
            onClick={handleQuickRefreshClick}
            disabled={!backendReady || refreshing}
            title={
              backendReady
                ? "Regenerate AI insights using active backend"
                : "Backend offline — only active when backend is online"
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-violet-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-violet-700 shadow-2xs transition hover:bg-violet-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400 disabled:hover:bg-white"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            {refreshing ? "Refreshing AI..." : "Refresh AI"}
          </button>

          {backendReady ? (
            <button
              type="button"
              onClick={() => setShowRefreshBar((v) => !v)}
              title="Customize focus angle or passcode"
              className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-[11px] font-medium text-slate-600 transition hover:bg-slate-50"
            >
              Angle
            </button>
          ) : backendStatus === "sleeping" ? (
            <button
              type="button"
              onClick={onRetryBackend}
              className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-semibold text-amber-800 hover:bg-amber-100"
            >
              <RotateCcw className="h-3 w-3" />
              Wake Backend
            </button>
          ) : null}

          <button
            type="button"
            onClick={onOpenChat}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-2.5 py-1.5 text-xs font-semibold text-white shadow-2xs transition hover:bg-[#0d625b]"
          >
            <AiMascot
              size="xs"
              mood={
                backendStatus === "ready"
                  ? "online"
                  : backendStatus === "checking"
                    ? "thinking"
                    : "offline"
              }
            />
            Ask Bhoomi AI
          </button>
        </div>
      </div>

      {refreshBar}

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200/80 bg-white p-4 lg:col-span-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Executive Summary
          </p>
          <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
            {insights.executive_summary}
          </p>
        </div>

        <div className="rounded-lg border border-teal-200/80 bg-teal-50/60 p-4">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#0F766E]">
            <Target className="h-3.5 w-3.5" />
            Lead Priority Market
          </div>
          <p className="mt-1.5 text-xs leading-relaxed font-medium text-slate-800">
            {insights.top_priority_market}
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200/80 bg-white p-4">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-900">
            <CheckCircle2 className="h-3.5 w-3.5 text-[#0F766E]" />
            Outreach Priority Order
          </div>
          <ul className="space-y-2">
            {insights.outreach_priority.map((item, i) => (
              <li key={i} className="text-xs leading-relaxed text-slate-600">
                <span className="mr-1.5 font-semibold text-[#1B365D]">{i + 1}.</span>
                {item}
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-lg border border-slate-200/80 bg-white p-4">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-900">
            <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
            Risks &amp; Data Gaps
          </div>
          <ul className="space-y-2">
            {insights.risks_and_gaps.map((item, i) => (
              <li key={i} className="flex items-start gap-2 text-xs leading-relaxed text-slate-600">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-lg border border-slate-200/80 bg-white p-4">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-900">
            <CalendarCheck2 className="h-3.5 w-3.5 text-violet-700" />
            30-Day Validation Plan
          </div>
          <ul className="space-y-2">
            {insights.thirty_day_plan.map((item, i) => (
              <li key={i} className="flex items-start gap-2 text-xs leading-relaxed text-slate-600">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-violet-600" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}