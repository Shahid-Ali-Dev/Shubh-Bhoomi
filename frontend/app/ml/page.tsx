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
  ExternalLink,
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
import {
  ChartCardSkeleton,
  EmptyState,
  KpiCard,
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

const TIER_COLORS: Record<string, string> = {
  A: "bg-emerald-50 border-emerald-200 text-emerald-800",
  B: "bg-teal-50 border-teal-200 text-[#0F766E]",
  C: "bg-amber-50 border-amber-200 text-amber-800",
  D: "bg-slate-50 border-slate-200 text-slate-600",
};

const SIM_FIELDS: { key: string; label: string }[] = [
  { key: "verified_site", label: "HTTP-200 verified site" },
  { key: "has_email", label: "Direct email found" },
  { key: "mx_valid", label: "Valid DNS MX record" },
  { key: "has_whatsapp", label: "WhatsApp number available" },
  { key: "has_phone", label: "Phone listed" },
  { key: "has_contact_page", label: "Contact page verified" },
  { key: "product_match", label: "Exact product match on site" },
  { key: "bulk_coa_ready", label: "Bulk / COA-ready cues" },
  { key: "local_tld", label: "Target-country local TLD" },
  { key: "is_distributor_or_refinery", label: "Distributor / refinery sector" },
  { key: "foreign_phone", label: "Foreign phone HQ mismatch" },
  { key: "small_pack_cue", label: "Small-pack / retail MOQ cue" },
];

export default function MlStudioPage() {
  const { notify } = useToast();
  const [tab, setTab] = useState<"overview" | "distribution" | "active_learning" | "clusters">("overview");
  const [status, setStatus] = useState<MlStatusResponse | null>(null);
  const [dist, setDist] = useState<MlDistributionResponse | null>(null);
  const [clusters, setClusters] = useState<ClustersResponse | null>(null);
  const [passcode, setPasscode] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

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
    setLoading(true);
    try {
      const [s, d, c] = await Promise.all([
        fetchMlStatus(),
        fetchMlDistribution(),
        fetchMlClusters(),
      ]);
      setStatus(s);
      setDist(d);
      setClusters(c);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load ML status.", "error");
    } finally {
      setLoading(false);
    }
  }, [notify]);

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
      notify("Model retrained & all buyers re-scored!", "success");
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
        notify(`${currentCard.company_name} → ${label}`, "success");
        setDeckIdx((i) => i + 1);
        const s = await fetchMlStatus();
        setStatus(s);
      } catch (err) {
        notify(err instanceof Error ? err.message : "Labeling failed — check passcode.", "error");
      }
    },
    [currentCard, passcode, queue.length, notify]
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
  const pctLabels = status
    ? Math.min(100, Math.round((status.human_labeled_count / status.human_label_threshold) * 100))
    : 0;

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={BrainCircuit}
        title="ML Studio & Buyer Segmentation"
        subtitle="Stratified CV lead scoring, active-learning review deck, score distribution, clustering & what-if simulator."
        badge={
          metrics?.best_model ? (
            <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[10.5px] font-bold text-[#0F766E] ring-1 ring-teal-200">
              {metrics.best_model}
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
              {busy ? "Training…" : "Retrain & Score"}
            </button>
          </>
        }
      />

      {/* KPI Strip */}
      {loading && !status ? (
        <KpiStripSkeleton count={4} />
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <KpiCard label="Buyers in DB" value={status?.total_buyers ?? 0} sub={`${status?.ml_scored_count ?? 0} ML scored`} icon={Layers} tone="navy" />
          <KpiCard
            label="Active Model"
            value={metrics?.best_model || "Untrained"}
            sub={`Source: ${metrics?.label_source || "—"}`}
            icon={BrainCircuit}
            tone="teal"
          />
          <KpiCard
            label="Best ROC-AUC"
            value={metrics?.best_metrics?.roc_auc ?? "—"}
            sub={metrics ? `F1 ${metrics.best_metrics.f1} · P@20 ${metrics.best_metrics.precision_at_20}` : "Train to compute CV"}
            icon={Target}
            tone="emerald"
          />
          <div className="rounded-xl border border-slate-200 border-t-2 border-t-violet-600 bg-white p-4 shadow-xs">
            <div className="flex items-center justify-between gap-2">
              <p className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
                Human Labels ({status?.human_labeled_count ?? 0}/{status?.human_label_threshold ?? 40})
              </p>
              <RefreshingPill show={loading && Boolean(status)} />
            </div>
            <p className="mt-1.5 text-xl font-bold text-slate-900 tabular-nums">{pctLabels}%</p>
            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-100">
              <div className="h-full rounded-full bg-gradient-to-r from-[#1B365D] to-[#0F766E] transition-all" style={{ width: `${pctLabels}%` }} />
            </div>
            <p className="mt-1 text-[10px] text-slate-500">40+ unlocks pure human supervision</p>
          </div>
        </div>
      )}

      {/* Studio Tabs */}
      <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200 bg-white p-1.5 shadow-2xs">
        {[
          { id: "overview" as const, label: "Model Metrics & Features", icon: BrainCircuit },
          { id: "distribution" as const, label: "Score Funnel & Tiers", icon: Target },
          { id: "active_learning" as const, label: `Labeling Deck (${loading && !dist ? "…" : queue.length})`, icon: ListChecks },
          { id: "clusters" as const, label: "Clusters & What-If", icon: Sliders },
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

      {/* TAB 1: OVERVIEW & METRICS */}
      {tab === "overview" ? (
        loading && !status ? (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <ChartCardSkeleton title="Loading Cross-Validation Metrics…" heightClass="h-60" />
              <ChartCardSkeleton title="Loading Feature Importances…" heightClass="h-60" />
            </div>
            <ListRowsSkeleton rows={3} />
          </div>
        ) : metrics ? (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-bold text-slate-900">Cross-Validation Comparison ({metrics.cv_folds}-fold)</h2>
                <p className="mt-1 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">{metrics.honesty_note}</p>
                <div className="mt-4 h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={metrics.model_comparison}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis dataKey="model" fontSize={10} />
                      <YAxis domain={[0, 1]} fontSize={11} />
                      <Tooltip />
                      <Legend />
                      <Bar dataKey="roc_auc" name="ROC-AUC" fill="#1B365D" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="pr_auc" name="PR-AUC" fill="#0F766E" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="f1" name="F1" fill="#D97706" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-bold text-slate-900">Top Feature Importances</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">Strongest predictors driving buyer qualification probability.</p>
                <div className="mt-4 h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={metrics.feature_importances.slice(0, 9)} layout="vertical" margin={{ left: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis type="number" fontSize={11} />
                      <YAxis dataKey="feature" type="category" width={135} fontSize={10} />
                      <Tooltip />
                      <Bar dataKey="importance" fill="#0F766E" radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b bg-slate-50 text-[10.5px] font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Model</th>
                      <th className="px-3 py-3">ROC-AUC</th>
                      <th className="px-3 py-3">PR-AUC</th>
                      <th className="px-3 py-3">F1</th>
                      <th className="px-3 py-3">P@20</th>
                      <th className="px-3 py-3">Brier (lower better)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {metrics.model_comparison.map((m) => (
                      <tr key={m.model} className={m.model === metrics.best_model ? "bg-teal-50/50 font-semibold" : ""}>
                        <td className="px-4 py-3">{m.model} {m.model === metrics.best_model ? <span className="ml-1.5 rounded bg-[#0F766E] px-1.5 py-0.5 text-[9.5px] text-white">Winner</span> : null}</td>
                        <td className="px-3 py-3 tabular-nums">{m.roc_auc}</td>
                        <td className="px-3 py-3 tabular-nums">{m.pr_auc}</td>
                        <td className="px-3 py-3 tabular-nums">{m.f1}</td>
                        <td className="px-3 py-3 tabular-nums">{m.precision_at_20}</td>
                        <td className="px-3 py-3 tabular-nums">{m.brier_score}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : (
          <EmptyState
            icon={BrainCircuit}
            title="Model not trained yet"
            description="Click Retrain & Score above once you have leads in the database to run stratified cross-validation."
            action={<button type="button" onClick={() => void handleTrain()} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">Train Now</button>}
          />
        )
      ) : null}

      {/* TAB 2: SCORE DISTRIBUTION & TIER FUNNEL */}
      {tab === "distribution" ? (
        loading && !dist ? (
          <div className="space-y-5">
            <KpiStripSkeleton count={4} />
            <ChartCardSkeleton title="Loading Probability Histogram…" heightClass="h-72" />
          </div>
        ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(["A", "B", "C", "D"] as const).map((tier) => (
              <Link
                key={tier}
                href={`/leads?ml_tier=${tier}`}
                className={`group rounded-xl border p-4 transition hover:-translate-y-0.5 hover:shadow-sm ${TIER_COLORS[tier]}`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold uppercase">Tier {tier}</span>
                  <ArrowRight className="h-3.5 w-3.5 opacity-60 transition group-hover:translate-x-0.5" />
                </div>
                <p className="mt-2 text-2xl font-bold tabular-nums">{dist?.tiers?.[tier] ?? 0}</p>
                <p className="mt-0.5 text-[10.5px] opacity-80">Click to inspect leads</p>
              </Link>
            ))}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <h2 className="text-sm font-bold text-slate-900">Lead Qualification Probability Histogram</h2>
            <p className="text-[11px] text-slate-500">Leads in 40–60% are the most uncertain — prioritize them in the Labeling Deck.</p>
            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={dist?.histogram || []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="range" fontSize={12} />
                  <YAxis allowDecimals={false} fontSize={11} />
                  <Tooltip />
                  <Bar dataKey="count" name="Leads" radius={[6, 6, 0, 0]}>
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

      {/* TAB 3: ACTIVE LEARNING LABELING DECK */}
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
              <div className="flex items-center justify-between text-[11px] text-slate-500">
                <span className="font-semibold text-[#0F766E]">
                  Review Card {deckIdx + 1} of {queue.length}
                </span>
                <span className="rounded-full bg-amber-50 px-2 py-0.5 font-semibold text-amber-800">
                  Uncertainty: {Math.round((currentCard.uncertainty_score ?? 0.5) * 100)}%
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
                  ) : <span className="text-slate-400">—</span>}
                </div>
                <div>
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Email</p>
                  <p className="truncate font-medium text-slate-800">{currentCard.email || "Missing"}</p>
                </div>
                <div className="sm:col-span-2">
                  <p className="text-[10px] font-semibold uppercase text-slate-400">Audit Notes</p>
                  <p className="text-slate-700">{currentCard.buyer_fit_notes || "—"}</p>
                </div>
              </div>

              <div className="mt-5 grid grid-cols-3 gap-2.5">
                <button
                  type="button"
                  onClick={() => void handleDeckLabel("disqualified")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 py-3 text-xs font-bold text-rose-700 transition hover:bg-rose-100"
                >
                  <ThumbsDown className="h-4 w-4" /> Disqualify <kbd className="hidden rounded bg-white px-1 text-[9px] sm:inline">D</kbd>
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
                  <ThumbsUp className="h-4 w-4" /> Qualify <kbd className="hidden rounded bg-emerald-800/50 px-1 text-[9px] sm:inline">Q</kbd>
                </button>
              </div>
              <p className="mt-3 text-center text-[10.5px] text-slate-400">
                Keyboard shortcuts: <strong>Q</strong> Qualify · <strong>D</strong> Disqualify · <strong>S</strong> Skip
              </p>
            </div>
          ) : (
            <EmptyState
              icon={CheckCircle2}
              title="Review queue complete!"
              description="Great work. Retrain & Score above to fold your new human labels into the ML model."
              action={<button type="button" onClick={() => void handleTrain()} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">Retrain Model</button>}
            />
          )}
        </div>
      ) : null}

      {/* TAB 4: CLUSTERS & WHAT-IF SIMULATOR */}
      {tab === "clusters" ? (
        <div className="space-y-5">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-slate-900">Buyer Sector Clusters (TF-IDF + KMeans)</h2>
              {clusters?.silhouette_score !== undefined ? (
                <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[10.5px] font-bold text-[#0F766E]">
                  Silhouette: {clusters.silhouette_score}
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
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10.5px] font-bold text-slate-700 ring-1 ring-slate-200">{cl.count}</span>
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
              <p className="mt-2 text-xs text-slate-500">{clusters?.message || "Need 6+ buyers in DB to generate sector clusters."}</p>
            )}
          </div>

          {/* Interactive What-If Scorer */}
          <div className="grid grid-cols-1 gap-5 rounded-xl border border-slate-200 bg-white p-5 shadow-2xs lg:grid-cols-12">
            <div className="lg:col-span-7">
              <h2 className="text-sm font-bold text-slate-900">What-If Lead Score Simulator</h2>
              <p className="text-[11px] text-slate-500">Toggle buyer signals to see how the qualification score and tier shift.</p>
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
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Predicted Output</p>
                <div className="mt-2 flex items-baseline gap-3">
                  <span className="text-4xl font-bold text-[#1B365D] tabular-nums">{simResult?.percent ?? "—"}%</span>
                  {simResult ? (
                    <span className={`rounded-full border px-3 py-0.5 text-xs font-bold ${TIER_COLORS[simResult.tier] || ""}`}>
                      Tier {simResult.tier}
                    </span>
                  ) : null}
                </div>
                <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div className="h-full rounded-full bg-gradient-to-r from-amber-500 via-[#0F766E] to-emerald-600 transition-all" style={{ width: `${simResult?.percent ?? 0}%` }} />
                </div>
                <div className="mt-4 space-y-1 text-[11px]">
                  {simResult?.factors.slice(0, 6).map((fc) => (
                    <div key={fc.label} className="flex justify-between">
                      <span className="text-slate-600">{fc.label}</span>
                      <span className={`font-semibold tabular-nums ${fc.impact >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                        {fc.impact >= 0 ? `+${fc.impact}` : fc.impact}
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
