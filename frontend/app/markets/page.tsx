// frontend/app/markets/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { RefreshCw } from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { formatUsdCompact, getStoredPasscode } from "@/lib/api";
import {
  type MarketForecastResponse,
  type MarketTimeseriesResponse,
  fetchMarketForecast,
  fetchMarketTimeseries,
  triggerMarketBackfill,
} from "@/lib/v2-api";

const COLORS = ["#1B365D", "#0F766E", "#D97706", "#7C3AED", "#DC2626"];

export default function MarketsForecastPage() {
  const [hsCode, setHsCode] = useState("281511");
  const [ts, setTs] = useState<MarketTimeseriesResponse | null>(null);
  const [fc, setFc] = useState<MarketForecastResponse | null>(null);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    setPasscode(getStoredPasscode());
  }, []);

  const load = useCallback(async () => {
    setMsg("");
    try {
      const [tRes, fRes] = await Promise.all([
        fetchMarketTimeseries(hsCode),
        fetchMarketForecast(hsCode),
      ]);
      setTs(tRes);
      setFc(fRes);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Could not load market history.");
    }
  }, [hsCode]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleBackfill = async () => {
    setBusy(true);
    setMsg("");
    try {
      const res = await triggerMarketBackfill(passcode, hsCode);
      setMsg(`Backfill complete: ${JSON.stringify(res)}`);
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Backfill failed.");
    } finally {
      setBusy(false);
    }
  };

  // Pivot multi-year series for Recharts LineChart
  const chartData = (ts?.years || []).map((yr) => {
    const row: Record<string, string | number> = { year: yr };
    ts?.countries.forEach((c) => {
      const pt = c.series.find((s) => s.period_year === yr);
      if (pt) row[c.country] = pt.import_value_usd;
    });
    return row;
  });

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Market Time-Series &amp; Demand Forecasts</h1>
          <p className="text-xs text-slate-500">
            Multi-year UN Comtrade import history (2019–2024) with rolling-origin backtested forecasts &amp; 80% CI bands.
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
          <select value={hsCode} onChange={(e) => setHsCode(e.target.value)} className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs sm:w-auto">
            <option value="281511">HS 281511 · Caustic Soda</option>
            <option value="2840">HS 2840 · Borax</option>
            <option value="130120">HS 130120 · Gum Arabic</option>
          </select>
          <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
          <button
            onClick={() => void handleBackfill()}
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-[#1B365D] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#132846] disabled:opacity-60 whitespace-nowrap sm:w-auto"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
            Backfill 2019–2024
          </button>
        </div>
      </div>

      {msg ? <div className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs text-slate-700">{msg}</div> : null}

      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-bold text-slate-900">Historical Annual Imports (USD)</h2>
        {chartData.length > 0 ? (
          <div className="mt-4 h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="year" fontSize={12} />
                <YAxis tickFormatter={(v) => formatUsdCompact(Number(v))} fontSize={11} />
                <Tooltip formatter={(v) => formatUsdCompact(Number(v))} />
                <Legend />
                {ts?.countries.slice(0, 5).map((c, i) => (
                  <Line key={c.country} type="monotone" dataKey={c.country} stroke={COLORS[i % COLORS.length]} strokeWidth={2.5} dot={{ r: 3 }} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="mt-4 text-xs text-slate-500">No multi-year trade rows in DB yet. Click &ldquo;Backfill 2019–2024&rdquo; above.</p>
        )}
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b px-5 py-3">
          <h2 className="text-sm font-bold text-slate-900">Opportunity Index &amp; Backtested Forecasts</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Country</th>
                <th className="px-3 py-3">Opportunity Idx</th>
                <th className="px-3 py-3">Latest USD</th>
                <th className="px-3 py-3">India Share</th>
                <th className="px-3 py-3">3Y CAGR</th>
                <th className="px-3 py-3">Selected Model</th>
                <th className="px-3 py-3">Next-Year Forecast (80% CI)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ts?.countries.map((c) => {
                const f = fc?.countries.find((x) => x.country === c.country);
                const next = f?.forecasts?.[0];
                return (
                  <tr key={c.country}>
                    <td className="px-4 py-3 font-semibold text-slate-900">{c.country}</td>
                    <td className="px-3 py-3 font-bold text-[#0F766E]">{c.metrics.opportunity_index} / 100</td>
                    <td className="px-3 py-3 tabular-nums">{formatUsdCompact(c.metrics.latest_value_usd)}</td>
                    <td className="px-3 py-3">{c.metrics.latest_india_share_pct}%</td>
                    <td className="px-3 py-3">{c.metrics.cagr_3y_pct !== null ? `${c.metrics.cagr_3y_pct}%` : "—"}</td>
                    <td className="px-3 py-3 text-slate-600">{f?.selected_model || f?.status || "—"}</td>
                    <td className="px-3 py-3 tabular-nums">
                      {next
                        ? `${formatUsdCompact(next.forecast_usd)} (${formatUsdCompact(next.low_80_usd)} – ${formatUsdCompact(next.high_80_usd)})`
                        : "Need 3+ yrs"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </main>
  );
}
