// frontend/app/markets/page.tsx
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import {
  ArrowRight,
  Award,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  DollarSign,
  Globe2,
  Loader2,
  RefreshCw,
  TrendingUp,
  Trophy,
  Wand2,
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
import { formatUsdCompact, getStoredPasscode } from "@/lib/api";
import {
  type MarketBriefResponse,
  type MarketForecastResponse,
  type MarketTimeseriesResponse,
  fetchMarketBrief,
  fetchMarketForecast,
  fetchMarketTimeseries,
  triggerMarketBackfill,
} from "@/lib/v2-api";

const COLORS = ["#1B365D", "#0F766E", "#D97706", "#7C3AED", "#DC2626"];
const HS_OPTIONS = [
  { code: "281511", label: "HS 281511 · Caustic Soda" },
  { code: "2840", label: "HS 2840 · Borax" },
  { code: "130120", label: "HS 130120 · Gum Arabic" },
];

export default function MarketsForecastPage() {
  const { notify } = useToast();
  const { activeHsCode, hydrated, products, setActiveHsCode } = useProduct();
  const [hsCode, setHsCode] = useState(activeHsCode || "281511");
  const [horizon, setHorizon] = useState(2);

  useEffect(() => {
    if (!hydrated) return;
    const t = window.setTimeout(() => {
      if (activeHsCode && activeHsCode !== hsCode) {
        setHsCode(activeHsCode);
        setBrief(null);
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, [hydrated, activeHsCode, hsCode]);

  const dynamicHsOptions = useMemo(() => {
    if (products.length > 0) {
      return products.map((p) => ({
        code: p.hs_code,
        label: `HS ${p.hs_code} · ${p.label}`,
      }));
    }
    return HS_OPTIONS;
  }, [products]);
  const [ts, setTs] = useState<MarketTimeseriesResponse | null>(null);
  const [fc, setFc] = useState<MarketForecastResponse | null>(null);
  const [brief, setBrief] = useState<MarketBriefResponse | null>(null);
  const [briefBusy, setBriefBusy] = useState(false);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [focusCountry, setFocusCountry] = useState<string>("");
  const [expandedCountry, setExpandedCountry] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setPasscode(getStoredPasscode()), 0);
    return () => window.clearTimeout(t);
  }, []);

  const load = useCallback(async () => {
    if (!hydrated) return;
    setLoading(true);
    try {
      const [tRes, fRes] = await Promise.all([
        fetchMarketTimeseries(hsCode),
        fetchMarketForecast(hsCode, horizon),
      ]);
      setTs(tRes);
      setFc(fRes);
      if (tRes.countries.length > 0 && !tRes.countries.some((c) => c.country === focusCountry)) {
        const sorted = [...tRes.countries].sort((a, b) => b.metrics.opportunity_index - a.metrics.opportunity_index);
        setFocusCountry(sorted[0].country);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load market history.", "error");
    } finally {
      setLoading(false);
    }
  }, [hydrated, hsCode, horizon, focusCountry, notify]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const handleBackfill = async () => {
    setBusy(true);
    try {
      await triggerMarketBackfill(passcode, hsCode);
      notify(`Backfilled 2019–2024 UN Comtrade history for HS ${hsCode}.`, "success");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Backfill failed — check passcode.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateBrief = async () => {
    setBriefBusy(true);
    try {
      const res = await fetchMarketBrief(hsCode);
      setBrief(res);
      notify("Generated AI market entry brief.", "success");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not generate brief.", "error");
    } finally {
      setBriefBusy(false);
    }
  };

  const ranked = useMemo(
    () => [...(ts?.countries || [])].sort((a, b) => b.metrics.opportunity_index - a.metrics.opportunity_index),
    [ts]
  );

  const summary = useMemo(() => {
    if (!ranked.length) return null;
    const totalUsd = ranked.reduce((s, c) => s + (c.metrics.latest_value_usd || 0), 0);
    const avgShare = ranked.reduce((s, c) => s + (c.metrics.latest_india_share_pct || 0), 0) / ranked.length;
    const fastest = [...ranked].sort((a, b) => (b.metrics.cagr_3y_pct ?? -999) - (a.metrics.cagr_3y_pct ?? -999))[0];
    const beatsCount = (fc?.countries || []).filter((x) => x.beats_naive_baseline).length;
    return { totalUsd, avgShare, fastest, top: ranked[0], beatsCount };
  }, [ranked, fc]);

  // Fan chart for selected single country (Historical + Forecast + 80% CI band)
  const fanChartData = useMemo(() => {
    if (!focusCountry || !fc) return [];
    const target = fc.countries.find((x) => x.country === focusCountry);
    if (!target) return [];
    const rows: Record<string, string | number | number[] | null>[] = target.history.map((h) => ({
      year: h.year,
      actual: h.import_value_usd,
      forecast: null,
      band: null,
    }));
    const lastHist = target.history[target.history.length - 1];
    if (lastHist && target.forecasts.length > 0 && rows.length > 0) {
      rows[rows.length - 1].forecast = lastHist.import_value_usd;
    }
    target.forecasts.forEach((f) => {
      rows.push({
        year: f.year,
        actual: null,
        forecast: f.forecast_usd,
        band: [f.low_80_usd, f.high_80_usd],
      });
    });
    return rows;
  }, [focusCountry, fc]);

  // Multi-country comparison chart (India Share %)
  const shareChartData = useMemo(() => {
    return (ts?.years || []).map((yr) => {
      const row: Record<string, string | number> = { year: yr };
      ranked.slice(0, 5).forEach((c) => {
        const pt = c.series.find((s) => s.period_year === yr);
        if (pt) row[c.country] = pt.india_share_pct;
      });
      return row;
    });
  }, [ts, ranked]);

  // Scatter matrix data
  const scatterData = useMemo(
    () =>
      ranked.map((c) => ({
        country: c.country,
        cagr: c.metrics.cagr_3y_pct ?? 0,
        indiaShare: c.metrics.latest_india_share_pct,
        valueUsd: Math.max(100000, c.metrics.latest_value_usd),
        opp: c.metrics.opportunity_index,
      })),
    [ranked]
  );

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={TrendingUp}
        title="Market Forecasts & Trade Intelligence"
        subtitle="Multi-year UN Comtrade history (2019–2024), rolling-origin backtested forecasts, 80% confidence bands & opportunity ranking."
        actions={
          <>
            <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
            <button
              type="button"
              onClick={() => void handleGenerateBrief()}
              disabled={briefBusy || !ranked.length}
              className="inline-flex items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-50"
            >
              {briefBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
              AI Trade Brief
            </button>
            <button
              type="button"
              onClick={() => void handleBackfill()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#132846] disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
              Backfill 2019–2024
            </button>
          </>
        }
      />

      {/* HS Code & Horizon Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {dynamicHsOptions.map((opt) => (
            <button
              key={opt.code}
              type="button"
              onClick={() => {
                setHsCode(opt.code);
                setActiveHsCode(opt.code);
                setBrief(null);
              }}
              className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
                hsCode === opt.code
                  ? "bg-[#1B365D] text-white shadow-2xs"
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <RefreshingPill show={loading && ranked.length > 0} />
          <div className="inline-flex items-center rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
          {[1, 2, 3].map((h) => (
            <button
              key={h}
              type="button"
              onClick={() => setHorizon(h)}
              className={`rounded-md px-2.5 py-1 font-semibold transition ${horizon === h ? "bg-[#0F766E] text-white" : "text-slate-500 hover:text-slate-800"}`}
            >
              +{h}Y Forecast
            </button>
          ))}
        </div>
        </div>
      </div>

      {/* KPI Strip */}
      {loading && !summary ? (
        <KpiStripSkeleton count={4} />
      ) : summary ? (
        <KpiRibbon count={4}>
          <KpiCard label="Addressable Imports" value={formatUsdCompact(summary.totalUsd)} sub={`${ranked.length} tracked markets`} icon={DollarSign} tone="navy" />
          <KpiCard label="Top Opportunity" value={summary.top.country} sub={`Index ${summary.top.metrics.opportunity_index} / 100`} icon={Award} tone="teal" />
          <KpiCard label="Fastest 3Y CAGR" value={summary.fastest.metrics.cagr_3y_pct !== null ? `${summary.fastest.metrics.cagr_3y_pct}%` : "—"} sub={summary.fastest.country} icon={TrendingUp} tone="emerald" />
          <KpiCard label="Avg India Share" value={`${summary.avgShare.toFixed(1)}%`} sub={`${summary.beatsCount}/${ranked.length} models beat naive`} icon={Globe2} tone="violet" />
        </KpiRibbon>
      ) : null}

      {/* AI Trade Brief Card */}
      {brief ? (
        <div className="rounded-xl border border-teal-200 bg-gradient-to-br from-teal-50/80 to-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[#0F766E]">
              <Wand2 className="h-4 w-4" /> AI Market Entry Brief
            </span>
            <span className="rounded bg-white px-2 py-0.5 font-mono text-[10px] text-slate-500">{brief.model_used}</span>
          </div>
          <h2 className="mt-2 text-base font-bold text-slate-900">{brief.headline}</h2>
          <p className="mt-1 text-xs leading-relaxed text-slate-700">{brief.summary}</p>
          <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-teal-100 bg-white p-3 text-xs">
              <p className="font-bold text-[#1B365D]">Recommended Entry Order</p>
              <ol className="mt-1.5 list-decimal space-y-1 pl-4 text-slate-700">
                {brief.entry_order.map((e, i) => <li key={i}>{e}</li>)}
              </ol>
            </div>
            <div className="rounded-lg border border-amber-100 bg-amber-50/40 p-3 text-xs">
              <p className="font-bold text-amber-900">Watchouts &amp; Risks</p>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-amber-900/90">
                {brief.watchouts.map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            </div>
          </div>
        </div>
      ) : null}

      {loading && ranked.length === 0 ? (
        <div className="space-y-5">
          <ChartCardSkeleton title="Loading Demand Forecast & 80% Confidence Band…" heightClass="h-72" />
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <ChartCardSkeleton title="India Supply Share Trajectory (%)" heightClass="h-60" />
            <ChartCardSkeleton title="Opportunity Matrix" heightClass="h-60" />
          </div>
          <ListRowsSkeleton rows={5} />
        </div>
      ) : ranked.length === 0 ? (
        <EmptyState
          icon={BarChart3}
          title="No multi-year trade history yet"
          description="Click Backfill 2019–2024 above to ingest UN Comtrade data and generate backtested demand forecasts."
          action={
            <button type="button" onClick={() => void handleBackfill()} className="rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white">
              Backfill 2019–2024
            </button>
          }
        />
      ) : (
        <div className={`space-y-5 transition-opacity duration-200 ${loading ? "opacity-65" : "opacity-100"}`}>
          {/* Forecast Fan Chart (80% CI) */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-sm font-bold text-slate-900">Demand Forecast &amp; 80% Confidence Band</h2>
                <p className="text-[11px] text-slate-500">Solid navy = actual UN Comtrade imports · Dashed teal = selected model forecast · Shaded = 80% CI</p>
              </div>
              <div className="flex flex-wrap gap-1">
                {ranked.slice(0, 5).map((c) => (
                  <button
                    key={c.country}
                    type="button"
                    onClick={() => setFocusCountry(c.country)}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                      focusCountry === c.country ? "bg-[#0F766E] text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {c.country}
                  </button>
                ))}
              </div>
            </div>
            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={fanChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="year" fontSize={12} />
                  <YAxis tickFormatter={(v) => formatUsdCompact(Number(v))} fontSize={11} />
                  <Tooltip
                    formatter={(val, name) => {
                      if (Array.isArray(val)) return [`${formatUsdCompact(Number(val[0]))} – ${formatUsdCompact(Number(val[1]))}`, "80% CI Band"];
                      return [formatUsdCompact(Number(val)), String(name)];
                    }}
                  />
                  <Legend />
                  <Area type="monotone" dataKey="band" name="80% CI Band" stroke="none" fill="#0F766E" fillOpacity={0.14} />
                  <Line type="monotone" dataKey="actual" name="Actual Imports" stroke="#1B365D" strokeWidth={2.8} dot={{ r: 4 }} connectNulls={false} />
                  <Line type="monotone" dataKey="forecast" name="Forecast" stroke="#0F766E" strokeWidth={2.5} strokeDasharray="5 4" dot={{ r: 4 }} connectNulls={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* 2-Column Analytical Grid: India Share + Opportunity Matrix */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
              <h2 className="text-sm font-bold text-slate-900">India Supply Share Trajectory (%)</h2>
              <p className="text-[11px] text-slate-500">Where Indian exporters are gaining or losing wallet share over time.</p>
              <div className="mt-4 h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={shareChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis dataKey="year" fontSize={11} />
                    <YAxis unit="%" fontSize={11} />
                    <Tooltip formatter={(v) => `${Number(v).toFixed(1)}%`} />
                    <Legend />
                    {ranked.slice(0, 5).map((c, i) => (
                      <Line key={c.country} type="monotone" dataKey={c.country} stroke={COLORS[i % COLORS.length]} strokeWidth={2.2} dot={{ r: 3 }} />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
              <h2 className="text-sm font-bold text-slate-900">Opportunity Matrix (Growth vs India Share)</h2>
              <p className="text-[11px] text-slate-500">Bubble size reflects annual import market value (USD).</p>
              <div className="mt-4 h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 10, right: 16, bottom: 10, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis type="number" dataKey="indiaShare" name="India Share" unit="%" fontSize={11} />
                    <YAxis type="number" dataKey="cagr" name="3Y CAGR" unit="%" fontSize={11} />
                    <ZAxis type="number" dataKey="valueUsd" range={[90, 550]} name="Import Value" />
                    <Tooltip
                      cursor={{ strokeDasharray: "3 3" }}
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null;
                        const d = payload[0].payload as { country: string; indiaShare: number; cagr: number; valueUsd: number; opp: number };
                        return (
                          <div className="rounded-lg border border-slate-200 bg-white p-2.5 text-[11px] shadow-lg">
                            <p className="font-bold text-slate-900">{d.country}</p>
                            <p>Opportunity: <strong>{d.opp}/100</strong></p>
                            <p>Imports: {formatUsdCompact(d.valueUsd)}</p>
                            <p>India Share: {d.indiaShare}% · CAGR: {d.cagr}%</p>
                          </div>
                        );
                      }}
                    />
                    <Scatter data={scatterData} fill="#0F766E" fillOpacity={0.78} />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Expandable Ranking Table with Backtest Drawer */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
            <div className="border-b px-5 py-3.5">
              <h2 className="text-sm font-bold text-slate-900">Opportunity Index &amp; Backtest Leaderboard</h2>
              <p className="text-[11px] text-slate-500">Click any row to inspect rolling-origin backtest error metrics (Naive vs Ridge vs Damped Holt).</p>
            </div>
            <div className="divide-y divide-slate-100">
              {ranked.map((c) => {
                const f = fc?.countries.find((x) => x.country === c.country);
                const next = f?.forecasts?.[0];
                const isExp = expandedCountry === c.country;
                return (
                  <div key={c.country}>
                    <div
                      onClick={() => setExpandedCountry(isExp ? null : c.country)}
                      className="flex cursor-pointer flex-col gap-3 px-5 py-4 text-xs transition hover:bg-slate-50 lg:flex-row lg:items-center lg:justify-between"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <div className="w-32 shrink-0">
                          <p className="font-bold text-slate-900">{c.country}</p>
                          <div className="mt-1 flex items-center gap-1.5">
                            <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-100">
                              <div className="h-full rounded-full bg-[#0F766E]" style={{ width: `${c.metrics.opportunity_index}%` }} />
                            </div>
                            <span className="text-[10.5px] font-bold text-[#0F766E] tabular-nums">{c.metrics.opportunity_index}</span>
                          </div>
                        </div>
                        <div className="grid flex-1 grid-cols-2 gap-3 sm:grid-cols-4">
                          <div>
                            <p className="text-[10px] text-slate-400">Latest USD</p>
                            <p className="font-semibold text-slate-800 tabular-nums">{formatUsdCompact(c.metrics.latest_value_usd)}</p>
                          </div>
                          <div>
                            <p className="text-[10px] text-slate-400">India Share</p>
                            <p className="font-semibold text-slate-800 tabular-nums">{c.metrics.latest_india_share_pct}%</p>
                          </div>
                          <div>
                            <p className="text-[10px] text-slate-400">3Y CAGR</p>
                            <p className={`font-semibold tabular-nums ${(c.metrics.cagr_3y_pct ?? 0) >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                              {c.metrics.cagr_3y_pct !== null ? `${c.metrics.cagr_3y_pct}%` : "—"}
                            </p>
                          </div>
                          <div>
                            <p className="text-[10px] text-slate-400">Next Forecast</p>
                            <p className="font-semibold text-[#1B365D] tabular-nums">
                              {next ? formatUsdCompact(next.forecast_usd) : "Need 3+ yrs"}
                            </p>
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {f?.selected_model ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[10.5px] font-semibold text-slate-700">
                            {f.beats_naive_baseline ? <CheckCircle2 className="h-3 w-3 text-emerald-600" /> : null}
                            {f.selected_model}
                          </span>
                        ) : null}
                        <Link
                          href={`/leads?country=${encodeURIComponent(c.country)}`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#0F766E]/30 bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-[#0F766E] hover:bg-teal-100"
                        >
                          View Buyers <ArrowRight className="h-3 w-3" />
                        </Link>
                        {isExp ? <ChevronUp className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                      </div>
                    </div>

                    {isExp && f?.backtest ? (
                      <div className="border-t border-slate-100 bg-slate-50/70 px-5 py-3 text-xs">
                        <p className="mb-2 text-[11px] font-bold text-slate-700">Rolling-Origin Backtest Error Comparison ({c.country})</p>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          {Object.entries(f.backtest).map(([modelName, m]) => (
                            <div
                              key={modelName}
                              className={`rounded-lg border p-3 ${modelName === f.selected_model ? "border-[#0F766E] bg-white" : "border-slate-200 bg-white/70"}`}
                            >
                              <p className="flex items-center gap-1.5 font-bold text-slate-900">
                                {modelName}
                                {modelName === f.selected_model ? (
                                  <span className="inline-flex items-center gap-0.5 rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold text-[#0F766E]">
                                    <Trophy className="h-2.5 w-2.5" /> Winner
                                  </span>
                                ) : null}
                              </p>
                              <p className="mt-1 text-[11px] text-slate-600 tabular-nums">MAPE: <strong>{m.mape_pct}%</strong></p>
                              <p className="text-[11px] text-slate-500 tabular-nums">MAE: {formatUsdCompact(m.mae_usd)} · RMSE: {formatUsdCompact(m.rmse_usd)}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
