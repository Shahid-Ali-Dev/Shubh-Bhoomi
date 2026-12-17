// frontend/components/MarketCards.tsx
"use client";

import { ExternalLink, Factory, MapPin } from "lucide-react";
import { formatUsdFull } from "@/lib/api";
import type { MarketRow } from "@/lib/types";

interface MarketCardsProps {
  markets: MarketRow[];
}

export default function MarketCards({ markets }: MarketCardsProps) {
  if (!markets.length) return null;

  return (
    <section>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-900">
          Target Market Briefs
        </h2>
        <span className="text-xs text-slate-500">Click any API link to verify raw UN Comtrade JSON</span>
      </div>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {markets.map((m) => (
          <div
            key={m.country}
            className="flex flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <MapPin className="h-4 w-4 text-[#0F766E]" />
                <h3 className="text-sm font-bold text-slate-900">{m.country}</h3>
              </div>
              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-semibold text-[#1B365D] tabular-nums">
                {formatUsdFull(m.import_value_usd)}
              </span>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5">
              {m.top_suppliers.map((s) => (
                <span
                  key={s.name}
                  className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                    s.name.toLowerCase() === "india"
                      ? "bg-teal-50 text-[#0F766E] ring-1 ring-inset ring-teal-600/20"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {s.name}: {s.share_pct}%
                </span>
              ))}
            </div>

            <div className="mt-3 flex items-start gap-2 text-xs text-slate-600">
              <Factory className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
              <p>{m.end_use}</p>
            </div>

            <p className="mt-2.5 flex-1 text-xs leading-relaxed text-slate-600">
              {m.market_fit}
            </p>

            {m.api_endpoint_url ? (
              <div className="mt-4 border-t border-slate-100 pt-3">
                <a
                  href={m.api_endpoint_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#1D4ED8] hover:underline"
                >
                  {m.api_endpoint_label || "UN Comtrade JSON"}
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </section>
  );
}