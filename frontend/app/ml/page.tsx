// frontend/app/ml/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BrainCircuit, Play } from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { getStoredPasscode } from "@/lib/api";
import {
  type ClustersResponse,
  type MlStatusResponse,
  fetchMlClusters,
  fetchMlStatus,
  triggerMlTrain,
} from "@/lib/v2-api";

export default function MlStudioPage() {
  const [status, setStatus] = useState<MlStatusResponse | null>(null);
  const [clusters, setClusters] = useState<ClustersResponse | null>(null);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    setPasscode(getStoredPasscode());
  }, []);

  const load = useCallback(async () => {
    try {
      const [s, c] = await Promise.all([fetchMlStatus(), fetchMlClusters()]);
      setStatus(s);
      setClusters(c);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Could not load ML status.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleTrain = async () => {
    setBusy(true);
    setMsg("");
    try {
      const res = await triggerMlTrain(passcode);
      setMsg(`Training result: ${JSON.stringify(res.status || res)}`);
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Training failed.");
    } finally {
      setBusy(false);
    }
  };

  const metrics = status?.lead_scorer_metrics;
  const pctLabels = status
    ? Math.min(100, Math.round((status.human_labeled_count / status.human_label_threshold) * 100))
    : 0;

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold text-slate-900">
            <BrainCircuit className="h-5 w-5 text-[#0F766E]" />
            ML Studio &amp; Buyer Segmentation
          </h1>
          <p className="text-xs text-slate-500">
            Stratified CV lead scoring, honest label-source tracking, feature importances &amp; TF-IDF + KMeans clustering.
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
          <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
          <button
            onClick={() => void handleTrain()}
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-[#0F766E] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#0b5c56] disabled:opacity-60 whitespace-nowrap sm:w-auto"
          >
            <Play className="h-3.5 w-3.5" />
            {busy ? "Training..." : "Retrain & Score Leads"}
          </button>
        </div>
      </div>

      {msg ? <div className="rounded-lg border bg-white px-4 py-2 text-xs text-slate-700">{msg}</div> : null}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <div className="rounded-xl border bg-white p-4">
          <p className="text-[11px] text-slate-500">Buyers in DB</p>
          <p className="mt-1 text-2xl font-bold">{status?.total_buyers ?? 0}</p>
        </div>
        <div className="rounded-xl border bg-white p-4">
          <p className="text-[11px] text-slate-500">ML Scored</p>
          <p className="mt-1 text-2xl font-bold text-[#0F766E]">{status?.ml_scored_count ?? 0}</p>
        </div>
        <div className="rounded-xl border bg-white p-4">
          <p className="text-[11px] text-slate-500">Active Model</p>
          <p className="mt-1 text-sm font-bold text-[#1B365D]">{metrics?.best_model || "Not trained yet"}</p>
          <p className="text-[10.5px] text-slate-500">Source: {metrics?.label_source || "—"}</p>
        </div>
        <div className="rounded-xl border bg-white p-4">
          <p className="text-[11px] text-slate-500">Human Labels ({status?.human_labeled_count ?? 0}/{status?.human_label_threshold ?? 40})</p>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-100">
            <div className="h-full bg-[#0F766E]" style={{ width: `${pctLabels}%` }} />
          </div>
          <p className="mt-1 text-[10.5px] text-slate-500">40+ switches to pure human supervision</p>
        </div>
      </div>

      {metrics ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div className="rounded-xl border bg-white p-5">
            <h2 className="text-sm font-bold text-slate-900">Cross-Validation Model Comparison ({metrics.cv_folds}-fold)</h2>
            <p className="mt-1 text-[11px] text-amber-700">{metrics.honesty_note}</p>
            <table className="mt-3 w-full text-left text-xs">
              <thead className="border-b text-[11px] uppercase text-slate-500">
                <tr>
                  <th className="py-2">Model</th>
                  <th className="py-2">ROC-AUC</th>
                  <th className="py-2">PR-AUC</th>
                  <th className="py-2">F1</th>
                  <th className="py-2">P@20</th>
                  <th className="py-2">Brier</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {metrics.model_comparison.map((m) => (
                  <tr key={m.model} className={m.model === metrics.best_model ? "bg-teal-50/50 font-semibold" : ""}>
                    <td className="py-2">{m.model}</td>
                    <td className="py-2 tabular-nums">{m.roc_auc}</td>
                    <td className="py-2 tabular-nums">{m.pr_auc}</td>
                    <td className="py-2 tabular-nums">{m.f1}</td>
                    <td className="py-2 tabular-nums">{m.precision_at_20}</td>
                    <td className="py-2 tabular-nums">{m.brier_score}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rounded-xl border bg-white p-5">
            <h2 className="text-sm font-bold text-slate-900">Top Feature Importances</h2>
            <div className="mt-3 h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={metrics.feature_importances.slice(0, 8)} layout="vertical" margin={{ left: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis type="number" fontSize={11} />
                  <YAxis dataKey="feature" type="category" width={130} fontSize={10} />
                  <Tooltip />
                  <Bar dataKey="importance" fill="#0F766E" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      ) : null}

      <div className="rounded-xl border bg-white p-5">
        <h2 className="text-sm font-bold text-slate-900">
          Buyer Sector Clusters {clusters?.silhouette_score !== undefined ? `(silhouette: ${clusters.silhouette_score})` : ""}
        </h2>
        {clusters?.clusters?.length ? (
          <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">
            {clusters.clusters.map((cl) => (
              <div key={cl.cluster_id} className="rounded-lg border border-slate-200 p-3.5">
                <p className="text-xs font-bold text-[#1B365D]">{cl.label}</p>
                <p className="text-[11px] text-slate-500">{cl.count} buyer(s)</p>
                <p className="mt-1.5 text-[10.5px] text-slate-600">Keywords: {cl.top_keywords.join(", ")}</p>
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-500">{clusters?.message || "Need 6+ buyers in DB to generate sector clusters."}</p>
        )}
      </div>
    </main>
  );
}
