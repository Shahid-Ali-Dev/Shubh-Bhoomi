// frontend/components/AiInsightsPanel.tsx
"use client";

import {
  AlertTriangle,
  CalendarCheck2,
  CheckCircle2,
  Sparkles,
  Target,
} from "lucide-react";
import type { InsightsData } from "@/lib/types";

interface AiInsightsPanelProps {
  insights: InsightsData | null;
  onOpenUpdateDialog: () => void;
}

export default function AiInsightsPanel({
  insights,
  onOpenUpdateDialog,
}: AiInsightsPanelProps) {
  if (!insights || (!insights.executive_summary && !insights.outreach_priority.length)) {
    return (
      <section className="rounded-xl border border-dashed border-violet-200 bg-violet-50/50 p-5">
        <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-violet-100 text-violet-700">
              <Sparkles className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                AI Go-To-Market Recommendations
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">
                No AI strategy tab (<code className="rounded bg-white px-1 py-0.5">4_AI_Insights</code>) is saved in your Google Sheet yet. Run an update once with{" "}
                <strong>Generate AI Recommendations</strong> checked — it persists in Sheets so future visits load instantaneously without LLM calls.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onOpenUpdateDialog}
            className="shrink-0 rounded-lg bg-violet-700 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-violet-800"
          >
            Generate Insights
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-violet-200/80 bg-gradient-to-br from-white via-white to-violet-50/40 p-5 shadow-xs sm:p-6">
      <div className="flex flex-col gap-2 border-b border-slate-100 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-100 text-violet-700">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-slate-900">
              AI Strategic Recommendations
            </h2>
            {insights.meta ? (
              <p className="text-[11px] text-slate-500">{insights.meta}</p>
            ) : null}
          </div>
        </div>
        <span className="inline-flex w-fit items-center rounded-full bg-violet-50 px-2.5 py-0.5 text-[11px] font-medium text-violet-700 ring-1 ring-inset ring-violet-600/20">
          Cached in Sheet · Zero Live LLM Call
        </span>
      </div>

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