// frontend/components/KpiStrip.tsx
"use client";

import { Building2, DollarSign, PhoneCall, TrendingUp } from "lucide-react";
import { formatUsdCompact, formatUsdFull } from "@/lib/api";
import type { KpiSummary } from "@/lib/types";

interface KpiStripProps {
  kpis: KpiSummary;
}

export default function KpiStrip({ kpis }: KpiStripProps) {
  const cards = [
    {
      label: "Addressable Imports",
      value: formatUsdCompact(kpis.total_import_usd),
      title: formatUsdFull(kpis.total_import_usd),
      sub: `Across ${kpis.markets_count} target market${kpis.markets_count === 1 ? "" : "s"} (UN Comtrade)`,
      icon: DollarSign,
      accent: "bg-[#1B365D]/10 text-[#1B365D]",
      borderTop: "border-t-[#1B365D]",
    },
    {
      label: "India Supply Share",
      value: `${kpis.weighted_india_share_pct.toFixed(1)}%`,
      title: undefined,
      sub: "Import-weighted share across active markets",
      icon: TrendingUp,
      accent: "bg-teal-50 text-[#0F766E]",
      borderTop: "border-t-[#0F766E]",
    },
    {
      label: "Verified Buyer Leads",
      value: `${kpis.buyers_count}`,
      title: undefined,
      sub: `${kpis.verified_sites_count} HTTP-200 verified corporate sites`,
      icon: Building2,
      accent: "bg-blue-50 text-blue-700",
      borderTop: "border-t-blue-600",
    },
    {
      label: "Direct Contact Coverage",
      value: `${kpis.direct_contact_pct.toFixed(0)}%`,
      title: undefined,
      sub: `${kpis.buyers_with_email} email · ${kpis.buyers_with_whatsapp} WhatsApp direct`,
      icon: PhoneCall,
      accent: "bg-violet-50 text-violet-700",
      borderTop: "border-t-violet-600",
    },
  ];

  return (
    <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className={`rounded-xl border border-slate-200 border-t-2 ${card.borderTop} bg-white p-5 shadow-xs transition duration-150 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-sm`}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  {card.label}
                </p>
                <p
                  title={card.title}
                  className="mt-2 text-2xl font-bold tracking-tight text-slate-900 tabular-nums"
                >
                  {card.value}
                </p>
              </div>
              <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${card.accent}`}>
                <Icon className="h-4.5 w-4.5" />
              </div>
            </div>
            <p className="mt-2 text-xs text-slate-500">{card.sub}</p>
          </div>
        );
      })}
    </section>
  );
}