// frontend/components/ChartsGrid.tsx
"use client";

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
import type { BuyerRow, MarketRow } from "@/lib/types";

interface ChartsGridProps {
  markets: MarketRow[];
  buyers: BuyerRow[];
}

interface TooltipEntry {
  name?: string | number;
  value?: string | number | ReadonlyArray<string | number>;
  color?: string;
}

function CustomTooltip({
  active,
  payload,
  label,
  suffix = "",
  prefix = "",
}: {
  active?: boolean;
  payload?: ReadonlyArray<TooltipEntry>;
  label?: string | number;
  suffix?: string;
  prefix?: string;
}) {
  if (!active || !payload || !payload.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      <p className="mb-1.5 font-semibold text-slate-900">{String(label ?? "")}</p>
      <div className="space-y-1">
        {payload.map((entry, idx) => (
          <div key={`${String(entry.name)}-${idx}`} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-slate-600">
              <span
                className="inline-block h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: entry.color || "#1B365D" }}
              />
              {String(entry.name ?? "")}
            </span>
            <span className="font-semibold text-slate-900 tabular-nums">
              {prefix}
              {typeof entry.value === "number"
                ? entry.value.toFixed(suffix ? 1 : 0)
                : String(entry.value ?? "0")}
              {suffix}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function shortenLabel(val: string, max = 14): string {
  return val.length > max ? `${val.slice(0, max - 1)}…` : val;
}

const SUPPLIER_COLORS = ["#0F766E", "#1B365D", "#F59E0B", "#6366F1", "#CBD5E1"];

export default function ChartsGrid({ markets, buyers }: ChartsGridProps) {
  const importChartData = markets.map((m) => {
    const totalM = Number((m.import_value_usd / 1_000_000).toFixed(2));
    const indiaObj = m.top_suppliers.find((s) => s.name.toLowerCase() === "india");
    const indiaM = indiaObj ? indiaObj.value_musd : 0;
    return {
      country: m.country,
      "Total Imports": totalM,
      "India Supplied": indiaM,
    };
  });

  const supplierTotals = new Map<string, number>();
  markets.forEach((m) => {
    m.top_suppliers.forEach((s) => {
      supplierTotals.set(s.name, (supplierTotals.get(s.name) || 0) + s.value_usd);
    });
  });
  const topSupplierNames = Array.from(supplierTotals.entries())
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4)
    .map(([name]) => name);

  const shareChartData = markets.map((m) => {
    const row: Record<string, string | number> = { country: m.country };
    let accounted = 0;
    topSupplierNames.forEach((name) => {
      const match = m.top_suppliers.find((s) => s.name === name);
      const pct = match ? match.share_pct : 0;
      row[name] = Number(pct.toFixed(1));
      accounted += pct;
    });
    row["Others"] = Number(Math.max(0, 100 - accounted).toFixed(1));
    return row;
  });
  const stackKeys = [...topSupplierNames, "Others"];

  const readinessData = [
    {
      metric: "Verified",
      count: buyers.filter((b) => b.website_status.includes("VERIFIED")).length,
      fill: "#1B365D",
    },
    {
      metric: "Email",
      count: buyers.filter((b) => Boolean(b.email)).length,
      fill: "#2563EB",
    },
    {
      metric: "Phone",
      count: buyers.filter((b) => Boolean(b.phone)).length,
      fill: "#0F766E",
    },
    {
      metric: "WhatsApp",
      count: buyers.filter((b) => Boolean(b.whatsapp_url)).length,
      fill: "#16A34A",
    },
    {
      metric: "Contact Pg",
      count: buyers.filter((b) => Boolean(b.contact_page_url)).length,
      fill: "#6D28D9",
    },
  ];

  return (
    <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* Chart 1 */}
      <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3">
          <h2 className="text-sm font-semibold text-slate-900">
            Import Size vs. India Supply
          </h2>
          <p className="text-xs text-slate-500">USD Millions · UN Comtrade</p>
        </div>
        <div className="h-[220px] w-full min-w-0 sm:h-[255px]">
          {importChartData.length ? (
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart data={importChartData} margin={{ top: 10, right: 8, left: -10, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis
                  dataKey="country"
                  tick={{ fontSize: 11, fill: "#475569" }}
                  tickFormatter={(v) => shortenLabel(String(v), 13)}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fontSize: 11, fill: "#475569" }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v) => `$${v}M`}
                />
                <Tooltip
                  content={(props) => (
                    <CustomTooltip
                      active={props.active}
                      payload={props.payload as ReadonlyArray<TooltipEntry> | undefined}
                      label={props.label}
                      prefix="$"
                      suffix="M"
                    />
                  )}
                />
                <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} />
                <Bar dataKey="Total Imports" fill="#1B365D" radius={[5, 5, 0, 0]} maxBarSize={36} />
                <Bar dataKey="India Supplied" fill="#0F766E" radius={[5, 5, 0, 0]} maxBarSize={36} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              No market data loaded
            </div>
          )}
        </div>
      </div>

      {/* Chart 2 */}
      <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3">
          <h2 className="text-sm font-semibold text-slate-900">
            Top Supplying Countries Share
          </h2>
          <p className="text-xs text-slate-500">% share of total market imports</p>
        </div>
        <div className="h-[220px] w-full min-w-0 sm:h-[255px]">
          {shareChartData.length && topSupplierNames.length ? (
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart
                data={shareChartData}
                layout="vertical"
                margin={{ top: 10, right: 12, left: 4, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
                <XAxis
                  type="number"
                  domain={[0, 100]}
                  tick={{ fontSize: 11, fill: "#475569" }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v) => `${v}%`}
                />
                <YAxis
                  type="category"
                  dataKey="country"
                  width={84}
                  tick={{ fontSize: 11, fill: "#334155" }}
                  tickFormatter={(v) => shortenLabel(String(v), 12)}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  content={(props) => (
                    <CustomTooltip
                      active={props.active}
                      payload={props.payload as ReadonlyArray<TooltipEntry> | undefined}
                      label={props.label}
                      suffix="%"
                    />
                  )}
                />
                <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} />
                {stackKeys.map((key, idx) => (
                  <Bar
                    key={key}
                    dataKey={key}
                    stackId="share"
                    fill={SUPPLIER_COLORS[idx % SUPPLIER_COLORS.length]}
                    barSize={26}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              No supplier breakdown loaded
            </div>
          )}
        </div>
      </div>

      {/* Chart 3 */}
      <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3">
          <h2 className="text-sm font-semibold text-slate-900">
            Buyer Outreach Readiness
          </h2>
          <p className="text-xs text-slate-500">
            Count across {buyers.length} saved buyer lead{buyers.length === 1 ? "" : "s"}
          </p>
        </div>
        <div className="h-[220px] w-full min-w-0 sm:h-[255px]">
          {buyers.length ? (
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart data={readinessData} margin={{ top: 10, right: 8, left: -18, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis
                  dataKey="metric"
                  tick={{ fontSize: 10.5, fill: "#475569" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  allowDecimals={false}
                  domain={[0, Math.max(buyers.length, 4)]}
                  tick={{ fontSize: 11, fill: "#475569" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  content={(props) => (
                    <CustomTooltip
                      active={props.active}
                      payload={props.payload as ReadonlyArray<TooltipEntry> | undefined}
                      label={props.label}
                    />
                  )}
                />
                <Bar dataKey="count" name="Buyers" radius={[5, 5, 0, 0]} maxBarSize={36}>
                  {readinessData.map((entry) => (
                    <Cell key={entry.metric} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              No buyer leads loaded
            </div>
          )}
        </div>
      </div>
    </section>
  );
}