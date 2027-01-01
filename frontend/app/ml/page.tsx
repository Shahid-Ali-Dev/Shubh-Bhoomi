// frontend/app/ml/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  HelpCircle,
  Layers,
  ListChecks,
  Loader2,
  Play,
  SkipForward,
  Sliders,
  Target,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { useProduct } from "@/components/ProductContext";
import {
  ChartCardSkeleton,
  EmptyState,
  KpiCard,
  KpiRibbon,
  KpiStripSkeleton,
  ListRowsSkeleton,
  PageHeader,
  RefreshingPill,
} from "@/components/shell/PagePrimitives";
import { useToast } from "@/components/shell/ToastProvider";
import { getStoredPasscode } from "@/lib/api";
import {
  type ClustersResponse,
  type MlDistributionResponse,
  type MlStatusResponse,
  type SimulateLeadResult,
  fetchMlClusters,
  fetchMlDistribution,
  fetchMlStatus,
  postBuyerLabel,
  simulateLeadScore,
  triggerMlTrain,
} from "@/lib/v2-api";

const TIER_META: Record<string, { style: string; title: string; meaning: string }> = {
  A: {
    style: "bg-emerald-50 border-emerald-200 text-emerald-800",
    title: "Tier A · Top Priority",
    meaning: "Strong match & contact info — reach out first",
  },
  B: {
    style: "bg-teal-50 border-teal-200 text-[#0F766E]",
    title: "Tier B · Good Leads",
    meaning: "Solid fit — great follow-up batch",
  },
  C: {
    style: "bg-amber-50 border-amber-200 text-amber-800",
    title: "Tier C · Review First",
    meaning: "Mixed signals — check quickly before emailing",
  },
  D: {
    style: "bg-slate-50 border-slate-200 text-slate-600",
    title: "Tier D · Low Priority",
    meaning: "Weak match or missing details — hold for later",
  },
};

const SIM_FIELDS: { key: string; label: string }[] = [
  { key: "verified_site", label: "Company website works properly" },
  { key: "has_email", label: "Direct email found on site" },
  { key: "mx_valid", label: "Email address can receive mail" },
  { key: "has_whatsapp", label: "WhatsApp number available" },
  { key: "has_phone", label: "Phone number listed" },
  { key: "has_contact_page", label: "Dedicated contact page exists" },
  { key: "product_match", label: "Site mentions our exact product" },
  { key: "bulk_coa_ready", label: "Mentions bulk orders / certificates" },
  { key: "local_tld", label: "Local country domain (e.g. .co.ke)" },
  { key: "is_distributor_or_refinery", label: "Factory, refinery or distributor" },
  { key: "foreign_phone", label: "Phone belongs to another country" },
  { key: "small_pack_cue", label: "Looks like small retail / DIY shop" },
];

function friendlyAccuracyBadge(rocAuc?: number): { pct: string; label: string } {
  if (rocAuc === undefined || Number.isNaN(rocAuc)) return { pct: "—", label: "Train to measure" };
  const pct = `${Math.round(rocAuc * 100)}%`;
  if (rocAuc >= 0.92) return { pct, label: "Excellent ranking" };
  if (rocAuc >= 0.82) return { pct, label: "Strong ranking" };
  if (rocAuc >= 0.72) return { pct, label: "Good baseline" };
  return { pct, label: "Needs more reviews" };
}

function friendlyFeatureName(raw: string): string {
  const map: Record<string, string> = {
    verified_site: "Working website",
    has_email: "Has email address",
    mx_valid: "Verified email inbox",
    has_whatsapp: "Has WhatsApp",
    has_phone: "Has phone number",
    has_contact_page: "Has contact page",
    product_match: "Exact product match",
    bulk_coa_ready: "Bulk / COA ready",
    local_tld: "Local country domain",
    is_distributor_or_refinery: "Distributor / factory",
    foreign_phone: "Foreign phone warning",
    small_pack_cue: "Small retail pack cue",
    fit_score_rule: "Overall audit score",
    has_direct_contact: "Direct contact ready",
    sector_distributor: "Chemical distributor",
    sector_soap: "Soap / detergent maker",
    sector_oil: "Edible oil refinery",
    sector_water: "Water / mining",
  };
  return map[raw] || raw.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function MlStudioPage() {
  const { notify } = useToast();
  const { activeHsCode, hydrated } = useProduct();
  const [tab, setTab] = useState<"overview" | "distribution" | "active_learning" | "clusters">("overview");
  const [status, setStatus] = useState<MlStatusResponse | null>(null);
  const [dist, setDist] = useState<MlDistributionResponse | null>(null);
  const [clusters, setClusters] = useState<ClustersResponse | null>(null);
  const [passcode, setPasscode] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [showTech, setShowTech] = useState(false);

  // Active Learning Deck state
  const [deckIdx, setDeckIdx] = useState(0);

  // What-If Simulator state
  const [simFlags, setSimFlags] = useState<Record<string, boolean>>({
    verified_site: true,
    has_email: true,
    mx_valid: true,
    has_whatsapp: true,
    has_phone: true,
    has_contact_page: true,
    product_match: true,
    bulk_coa_ready: true,
    local_tld: true,
    is_distributor_or_refinery: true,
    foreign_phone: false,
    small_pack_cue: false,
  });
  const [simResult, setSimResult] = useState<SimulateLeadResult | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setPasscode(getStoredPasscode()), 0);
    return () => window.clearTimeout(t);
  }, []);

  const load = useCallback(async () => {
    if (!hydrated) return;
    setLoading(true);
    try {
      const [s, d, c] = await Promise.all([
        fetchMlStatus(activeHsCode),
        fetchMlDistribution(activeHsCode),
        fetchMlClusters(activeHsCode),
      ]);
      setStatus(s);
      setDist(d);
      setClusters(c);
      setDeckIdx(0);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load ML status.", "error");
    } finally {
      setLoading(false);
    }
  }, [hydrated, activeHsCode, notify]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  useEffect(() => {
    let active = true;
    simulateLeadScore(simFlags)
      .then((res) => { if (active) setSimResult(res); })
      .catch(() => {});
    return () => { active = false; };
  }, [simFlags]);

  const handleTrain = async () => {
    setBusy(true);
    try {
      await triggerMlTrain(passcode);
      notify("Lead scorer updated & every buyer re-ranked!", "success");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Training failed — check passcode.", "error");
    } finally {
      setBusy(false);
    }
  };

  const queue = dist?.active_learning_queue || [];
  const currentCard = queue[deckIdx] || null;

  const handleDeckLabel = useCallback(
    async (label: "qualified" | "disqualified" | "skip") => {
      if (!currentCard) return;
      if (label === "skip") {
        setDeckIdx((i) => Math.min(queue.length, i + 1));
        return;
      }
      try {
        await postBuyerLabel(currentCard.id, label, passcode);
        notify(`${currentCard.company_name} marked as ${label === "qualified" ? "Good Buyer" : "Not a Fit"}`, "success");
        setDeckIdx((i) => i + 1);
        const s = await fetchMlStatus(activeHsCode);
        setStatus(s);
      } catch (err) {
        notify(err instanceof Error ? err.message : "Could not save review — check passcode.", "error");
      }
    },
    [currentCard, passcode, queue.length, activeHsCode, notify]
  );

  useEffect(() => {
    if (tab !== "active_learning") return;
    const onKey = (e: KeyboardEvent) => {
      if (document.activeElement?.tagName === "INPUT") return;
      if (e.key.toLowerCase() === "q") void handleDeckLabel("qualified");
      if (e.key.toLowerCase() === "d") void handleDeckLabel("disqualified");
      if (e.key.toLowerCase() === "s") void handleDeckLabel("skip");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tab, handleDeckLabel]);

  const metrics = status?.lead_scorer_metrics;
  const accuracy = friendlyAccuracyBadge(metrics?.best_metrics?.roc_auc);
  const top20Hit = metrics?.best_metrics
    ? `${Math.round(metrics.best_metrics.precision_at_20 * 20)}/20`
    : "—";
  const pctLabels = status
    ? Math.min(100, Math.round(((status.global_human_labeled_count ?? status.human_labeled_count) / status.human_label_threshold) * 100))
    : 0;
  const chartComparison = (metrics?.model_comparison || []).map((m) => ({
    model: m.model,
    ranking_pct: Math.round((m.roc_auc || 0) * 100),
    buyer_find_pct: Math.round((m.pr_auc || 0) * 100),
    balance_pct: Math.round((m.f1 || 0) * 100),
  }));
  const chartFeatures = (metrics?.feature_importances || []).slice(0, 8).map((f) => ({
    ...f,
    label: friendlyFeatureName(f.feature),
    weight_pct: Math.round((f.importance || 0) * 100),
  }));

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={BrainCircuit}
        title="Lead Scoring & Smart Insights"
        subtitle="Automatically ranks your best potential buyers first, groups them by industry, and improves as you review leads."
        badge={
          metrics?.best_model ? (
            <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[10.5px] font-bold text-[#0F766E] ring-1 ring-teal-200">
              Ready · Auto-selected
            </span>
          ) : null
        }
        actions={
          <>
            <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
            <button
              type="button"
              onClick={() => void handleTrain()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#0b5c56] disabled:opacity-60"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {busy ? "Updating scores…" : "Update Lead Scores"}
            </button>
          </>
        }
      />

      {/* Unified Single-Row KPI Ribbon */}
      {loading && !status ? (
        <KpiStripSkeleton count={4} />
      ) : (
        <KpiRibbon count={4}>
          <KpiCard
            label={`HS ${activeHsCode} Buyers`}
            value={status?.total_buyers ?? 0}
            sub={`${status?.ml_scored_count ?? 0} scored · ${status?.global_total_buyers ?? status?.total_buyers ?? 0} global`}
            icon={Layers}
            tone="navy"
          />
          <KpiCard
            label="Ranking Quality"
            value={accuracy.pct}
            sub={accuracy.label}
            icon={BrainCircuit}
            tone="teal"
          />
          <KpiCard
            label="Top 20 Hit Rate"
            value={top20Hit}
            sub="Likely real buyers in top 20"
            icon={Target}
            tone="emerald"
          />
          <div className="flex flex-col justify-between bg-white px-3.5 py-3 sm:px-4 sm:py-3.5">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Global Reviews ({status?.global_human_labeled_count ?? status?.human_labeled_count ?? 0}/{status?.human_label_threshold ?? 40})
              </p>
              <RefreshingPill show={loading && Boolean(status)} />
            </div>
            <p className="mt-1 text-lg font-bold leading-tight text-slate-900 tabular-nums sm:text-xl">
              {pctLabels}%
            </p>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#1B365D] to-[#0F766E] transition-all"
                style={{ width: `${pctLabels}%` }}
              />
            </div>
            <p className="mt-1 truncate text-[10px] text-slate-500">
              {pctLabels >= 100 ? "Fully trained on your feedback" : "40 reviews unlocks custom AI"}
            </p>
          </div>
        </KpiRibbon>
      )}

      {/* Scope Banner: Global Lead Scorer vs HS-Scoped Views */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-[11.5px] text-slate-600 shadow-2xs">
        <p>
          <strong className="text-slate-900">Viewing HS {activeHsCode}:</strong> Tiers (A–D), Review Queue, and Industry Groups show{" "}
          <strong className="text-[#0F766E]">{status?.total_buyers ?? 0}</strong> buyer(s) in this chemical.
          {" "}The lead-scoring model trains <strong className="text-slate-900">globally across all {status?.global_total_buyers ?? status?.total_buyers ?? 0} buyers</strong> because website health, MX, and contact signals apply to every export commodity.
        </p>
        {status && status.total_buyers === 0 ? (
          <Link href="/" className="shrink-0 font-semibold text-[#1B365D] hover:underline">
            Run research for HS {activeHsCode} →
          </Link>
        ) : null}
      </div>

      {/* Plain-English Quick Guide */}
      <div className="grid grid-cols-1 gap-2.5 rounded-xl border border-blue-100 bg-gradient-to-r from-blue-50/70 via-white to-teal-50/60 px-4 py-3 text-[11.5px] text-slate-700 sm:grid-cols-3">
        <div className="flex items-start gap-2">
          <HelpCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#1B365D]" />
          <p>
            <strong className="text-slate-900">What it does:</strong> Looks at every company&apos;s website, emails, WhatsApp, and product match to rank who you should contact first.
          </p>
        </div>
        <div className="flex items-start gap-2">
          <Target className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" />
          <p>
            <strong className="text-slate-900">How to read tiers:</strong> Start with <strong>Tier A</strong> (best ready-to-buy leads), then move to <strong>Tier B</strong>.
          </p>
        </div>
        <div className="flex items-start gap-2">
          <ListChecks className="mt-0.5 h-4 w-4 shrink-0 text-violet-700" />
          <p>
            <strong className="text-slate-900">Make it smarter:</strong> Mark a few leads as <em>Good Buyer</em> or <em>Skip</em> in the Review Queue, then press <strong>Update Lead Scores</strong>.
          </p>
        </div>
      </div>

      {/* Studio Tabs */}
      <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200 bg-white p-1.5 shadow-2xs">
        {[
          { id: "overview" as const, label: "What Matters Most", icon: BrainCircuit },
          { id: "distribution" as const, label: "Priority Tiers (A–D)", icon: Target },
          { id: "active_learning" as const, label: `Review Queue (${loading && !dist ? "…" : queue.length})`, icon: ListChecks },
          { id: "clusters" as const, label: "Groups & Simulator", icon: Sliders },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition ${
              tab === id ? "bg-[#1B365D] text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: PLAIN-ENGLISH OVERVIEW */}
      {tab === "overview" ? (
        loading && !status ? (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <ChartCardSkeleton title="Loading Buyer Ranking Insights…" heightClass="h-60" />
              <ChartCardSkeleton title="Loading Key Signals…" heightClass="h-60" />
            </div>
            <ListRowsSkeleton rows={3} />
          </div>
        ) : metrics ? (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-bold text-slate-900">What Signals Make a Good Buyer?</h2>
                <p className="mt-0.5 text-[11.5px] text-slate-500">
                  Longer bars mean that clue plays a bigger role in pushing a company to the top of your list.
                </p>
                <div className="mt-4 h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartFeatures} layout="vertical" margin={{ left: 10, right: 16 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis type="number" fontSize={11} unit="%" />
                      <YAxis dataKey="label" type="category" width={145} fontSize={10.5} />
                      <Tooltip formatter={(val) => [`${val}% influence`, "Weight"]} />
                      <Bar dataKey="weight_pct" fill="#0F766E" radius={[0, 5, 5, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-bold text-slate-900">How Reliable Is the Current Ranking?</h2>
                <p className="mt-0.5 text-[11.5px] text-slate-500">
                  We tested {metrics.model_comparison.length} scoring methods automatically and picked <strong>{metrics.best_model}</strong> because it scored highest.
                </p>
                <div className="mt-4 h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartComparison}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis dataKey="model" fontSize={10} />
                      <YAxis domain={[0, 100]} fontSize={11} unit="%" />
                      <Tooltip formatter={(val) => [`${val}%`, ""]} />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="ranking_pct" name="Overall Ranking" fill="#1B365D" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="buyer_find_pct" name="Finding Real Buyers" fill="#0F766E" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="balance_pct" name="Consistency" fill="#D97706" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>

            {/* Plain-English Summary Callout */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5 text-xs text-slate-700">
                  <p className="font-bold text-slate-900">In plain English:</p>
                  <p>
                    Out of your top 20 ranked companies, roughly <strong>{top20Hit}</strong> look like strong real buyers.
                    Right now, scoring is based on{" "}
                    <strong>
                      {metrics.label_source === "human" ? "your own manual reviews" : "automated quality rules + website verification"}
                    </strong>.
                  </p>
                  {metrics.honesty_note ? (
                    <p className="mt-1 text-[11px] text-amber-800">{metrics.honesty_note}</p>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => setShowTech((v) => !v)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                >
                  {showTech ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                  {showTech ? "Hide technical numbers" : "Show technical numbers"}
                </button>
              </div>

              {showTech ? (
                <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b bg-slate-50 text-[10.5px] font-semibold uppercase text-slate-500">
                      <tr>
                        <th className="px-4 py-2.5">Model ({metrics.cv_folds}-fold CV)</th>
                        <th className="px-3 py-2.5">ROC-AUC</th>
                        <th className="px-3 py-2.5">PR-AUC</th>
                        <th className="px-3 py-2.5">F1</th>
                        <th className="px-3 py-2.5">Precision@20</th>
                        <th className="px-3 py-2.5">Brier (lower better)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {metrics.model_comparison.map((m) => (
                        <tr key={m.model} className={m.model === metrics.best_model ? "bg-teal-50/50 font-semibold" : ""}>
                          <td className="px-4 py-2.5">
                            {m.model}
                            {m.model === metrics.best_model ? (
                              <span className="ml-1.5 rounded bg-[#0F766E] px-1.5 py-0.5 text-[9.5px] text-white">Winner</span>
                            ) : null}
                          </td>
                          <td className="px-3 py-2.5 tabular-nums">{m.roc_auc}</td>
                          <td className="px-3 py-2.5 tabular-nums">{m.pr_auc}</td>
                          <td className="px-3 py-2.5 tabular-nums">{m.f1}</td>
                          <td className="px-3 py-2.5 tabular-nums">{m.precision_at_20}</td>
                          <td className="px-3 py-2.5 tabular-nums">{m.brier_score}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          </div>
        ) : (
          <EmptyState
            icon={BrainCircuit}
            title="Scores haven't been calculated yet"
            description="Press Update Lead Scores above once you have buyers in your database to automatically rank every lead."
            action={
              <button type="button" onClick={() => void handleTrain()} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">
                Calculate Scores Now
              </button>
            }
          />
        )
      ) : null}

      {/* TAB 2: PRIORITY TIERS */}
      {tab === "distribution" ? (
        loading && !dist ? (
          <div className="space-y-5">
            <KpiStripSkeleton count={4} />
            <ChartCardSkeleton title="Loading Buyer Confidence Chart…" heightClass="h-72" />
          </div>
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {(["A", "B", "C", "D"] as const).map((tier) => {
                const meta = TIER_META[tier];
                return (
                  <Link
                    key={tier}
                    href={`/leads?ml_tier=${tier}`}
                    className={`group rounded-xl border p-4 transition hover:-translate-y-0.5 hover:shadow-sm ${meta.style}`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-bold uppercase tracking-wide">{meta.title}</span>
                      <ArrowRight className="h-3.5 w-3.5 opacity-60 transition group-hover:translate-x-0.5" />
                    </div>
                    <p className="mt-2 text-2xl font-bold tabular-nums">{dist?.tiers?.[tier] ?? 0}</p>
                    <p className="mt-1 text-[11px] opacity-85">{meta.meaning}</p>
                  </Link>
                );
              })}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
              <h2 className="text-sm font-bold text-slate-900">How Confident Is the App About Each Lead?</h2>
              <p className="text-[11.5px] text-slate-500">
                Leads in the middle (40–60%) are borderline — quickly checking those in the <strong>Review Queue</strong> improves accuracy the fastest.
              </p>
              <div className="mt-4 h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={dist?.histogram || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis dataKey="range" fontSize={12} />
                    <YAxis allowDecimals={false} fontSize={11} />
                    <Tooltip formatter={(val) => [`${val} companies`, "Count"]} />
                    <Bar dataKey="count" name="Companies" radius={[6, 6, 0, 0]}>
                      {(dist?.histogram || []).map((entry, idx) => (
                        <Cell key={entry.range} fill={["#94A3B8", "#D97706", "#3B82F6", "#0F766E", "#059669"][idx] || "#0F766E"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        )
      ) : null}

      {/* TAB 3: REVIEW QUEUE */}
      {tab === "active_learning" ? (
        <div className="mx-auto max-w-2xl">
          {loading && !dist ? (
            <div className="h-72 animate-pulse rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="h-3 w-36 rounded bg-slate-200" />
              <div className="mt-4 h-6 w-56 rounded bg-slate-200" />
              <div className="mt-6 h-24 rounded-xl bg-slate-100" />
              <div className="mt-5 grid grid-cols-3 gap-2.5">
                <div className="h-10 rounded-xl bg-slate-100" />
                <div className="h-10 rounded-xl bg-slate-100" />
                <div className="h-10 rounded-xl bg-slate-100" />
              </div>
            </div>
          ) : currentCard ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-md">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                <span className="font-semibold text-[#0F766E]">
                  Company {deckIdx + 1} of {queue.length} needing your opinion
                </span>
                <span className="rounded-full bg-amber-50 px-2.5 py-0.5 font-semibold text-amber-800">
                  Borderline match — help decide
                </span>
              </div>

              <h2 className="mt-3 text-lg font-bold text-slate-900">{currentCard.company_name}</h2>
              <p className="text-xs text-slate-500">{currentCard.country} · {currentCard.industry_sector}</p>

              <div className="mt-4 grid grid-cols-1 gap-2 rounded-xl bg-slate-50 p-3.5 text-xs sm:grid-cols-2">
                <div>
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Website</p>
                  {currentCard.website_url ? (
                    <a href={currentCard.website_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline">
                      {currentCard.website_label} <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : <span className="text-slate-400">Not listed</span>}
                </div>
                <div>
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Email</p>
                  <p className="truncate font-medium text-slate-800">{currentCard.email || "Not found"}</p>
                </div>
                <div className="sm:col-span-2">
                  <p className="text-[10px] font-semibold uppercase text-slate-400">What we found</p>
                  <p className="text-slate-700">{currentCard.buyer_fit_notes || "No extra notes yet"}</p>
                </div>
              </div>

              <div className="mt-5 grid grid-cols-3 gap-2.5">
                <button
                  type="button"
                  onClick={() => void handleDeckLabel("disqualified")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 py-3 text-xs font-bold text-rose-700 transition hover:bg-rose-100"
                >
                  <ThumbsDown className="h-4 w-4" /> Not a Fit <kbd className="hidden rounded bg-white px-1 text-[9px] sm:inline">D</kbd>
                </button>
                <button
                  type="button"
                  onClick={() => void handleDeckLabel("skip")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white py-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-50"
                >
                  <SkipForward className="h-4 w-4" /> Skip <kbd className="hidden rounded bg-slate-100 px-1 text-[9px] sm:inline">S</kbd>
                </button>
                <button
                  type="button"
                  onClick={() => void handleDeckLabel("qualified")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 py-3 text-xs font-bold text-white transition hover:bg-emerald-700"
                >
                  <ThumbsUp className="h-4 w-4" /> Good Buyer <kbd className="hidden rounded bg-emerald-800/50 px-1 text-[9px] sm:inline">Q</kbd>
                </button>
              </div>
              <p className="mt-3 text-center text-[10.5px] text-slate-400">
                Shortcuts: <strong>Q</strong> Good Buyer · <strong>D</strong> Not a Fit · <strong>S</strong> Skip
              </p>
            </div>
          ) : (
            <EmptyState
              icon={CheckCircle2}
              title="All caught up!"
              description="Press Update Lead Scores so your feedback immediately improves future buyer rankings."
              action={<button type="button" onClick={() => void handleTrain()} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">Update Lead Scores</button>}
            />
          )}
        </div>
      ) : null}

      {/* TAB 4: BUYER GROUPS & SIMULATOR */}
      {tab === "clusters" ? (
        <div className="space-y-5">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-bold text-slate-900">Automatic Buyer Groups</h2>
                <p className="text-[11.5px] text-slate-500">
                  Similar companies are grouped together automatically so you can target one industry at a time.
                </p>
              </div>
              {clusters?.silhouette_score !== undefined ? (
                <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[10.5px] font-semibold text-[#0F766E]">
                  {clusters.silhouette_score >= 0.25 ? "Clear groups" : "Mixed industries"}
                </span>
              ) : null}
            </div>
            {loading && !clusters ? (
              <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
                {Array.from({ length: 3 }).map((_, i) => (
                  <div key={i} className="h-32 animate-pulse rounded-xl border border-slate-200 bg-slate-50" />
                ))}
              </div>
            ) : clusters?.clusters?.length ? (
              <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
                {clusters.clusters.map((cl) => (
                  <div key={cl.cluster_id} className="rounded-xl border border-slate-200 bg-slate-50/50 p-4">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-bold text-[#1B365D]">{cl.label}</p>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10.5px] font-bold text-slate-700 ring-1 ring-slate-200">
                        {cl.count} firms
                      </span>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1">
                      {cl.top_keywords.map((kw) => (
                        <span key={kw} className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200">{kw}</span>
                      ))}
                    </div>
                    <div className="mt-3 space-y-1 text-[10.5px] text-slate-600">
                      {cl.sample_companies.slice(0, 3).map((co) => (
                        <Link key={co.id} href={`/leads?search=${encodeURIComponent(co.company_name)}`} className="block truncate hover:text-[#0F766E] hover:underline">
                          → {co.company_name} ({co.country})
                        </Link>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-2 text-xs text-slate-500">{clusters?.message || "Add at least 6 buyers to automatically group industries."}</p>
            )}
          </div>

          {/* Interactive What-If Scorer */}
          <div className="grid grid-cols-1 gap-5 rounded-xl border border-slate-200 bg-white p-5 shadow-2xs lg:grid-cols-12">
            <div className="lg:col-span-7">
              <h2 className="text-sm font-bold text-slate-900">Try a Hypothetical Buyer (Score Simulator)</h2>
              <p className="text-[11.5px] text-slate-500">
                Turn clues on or off to instantly see whether a company like that would rank as a Tier A priority or be skipped.
              </p>
              <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {SIM_FIELDS.map((f) => (
                  <label
                    key={f.key}
                    className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs transition ${
                      simFlags[f.key] ? "border-teal-300 bg-teal-50/50 text-slate-900" : "border-slate-200 bg-white text-slate-500"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(simFlags[f.key])}
                      onChange={(e) => setSimFlags((prev) => ({ ...prev, [f.key]: e.target.checked }))}
                      className="accent-[#0F766E]"
                    />
                    {f.label}
                  </label>
                ))}
              </div>
            </div>

            <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50 p-5 lg:col-span-5">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Estimated Match Score</p>
                <div className="mt-2 flex flex-wrap items-baseline gap-2.5">
                  <span className="text-4xl font-bold text-[#1B365D] tabular-nums">{simResult?.percent ?? "—"}%</span>
                  {simResult ? (
                    <span className={`rounded-full border px-3 py-0.5 text-xs font-bold ${TIER_META[simResult.tier]?.style || ""}`}>
                      {TIER_META[simResult.tier]?.title || `Tier ${simResult.tier}`}
                    </span>
                  ) : null}
                </div>
                {simResult && TIER_META[simResult.tier] ? (
                  <p className="mt-1.5 text-[11.5px] font-medium text-slate-600">{TIER_META[simResult.tier].meaning}</p>
                ) : null}
                <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div className="h-full rounded-full bg-gradient-to-r from-amber-500 via-[#0F766E] to-emerald-600 transition-all" style={{ width: `${simResult?.percent ?? 0}%` }} />
                </div>
                <div className="mt-4 space-y-1 text-[11px]">
                  {simResult?.factors.slice(0, 6).map((fc) => (
                    <div key={fc.label} className="flex justify-between gap-2">
                      <span className="text-slate-600">{fc.label}</span>
                      <span className={`shrink-0 font-semibold tabular-nums ${fc.impact >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                        {fc.impact >= 0 ? `+${fc.impact}` : fc.impact} pts
                      </span>
                    </div>
                  ))}
                </div>
              </div>
              <p className="mt-3 text-[10px] text-slate-400">{simResult?.note}</p>
            </div>
          </div>
        </div>
      ) : null}
    </main>
  );
}
