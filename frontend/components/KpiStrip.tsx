// frontend/components/KpiStrip.tsx
"use client";

import { Building2, DollarSign, PhoneCall, TrendingUp } from "lucide-react";
import { formatUsdCompact, formatUsdFull } from "@/lib/api";
import type { KpiSummary } from "@/lib/types";
import { KpiCard, KpiRibbon } from "./shell/PagePrimitives";

interface KpiStripProps {
  kpis: KpiSummary;
}

export default function KpiStrip({ kpis }: KpiStripProps) {
  return (
    <KpiRibbon count={4}>
      <KpiCard
        label="Addressable Imports"
        value={formatUsdCompact(kpis.total_import_usd)}
        title={formatUsdFull(kpis.total_import_usd)}
        sub={`${kpis.markets_count} target market${kpis.markets_count === 1 ? "" : "s"} (UN Comtrade)`}
        icon={DollarSign}
        tone="navy"
      />
      <KpiCard
        label="India Supply Share"
        value={`${kpis.weighted_india_share_pct.toFixed(1)}%`}
        sub="Import-weighted share"
        icon={TrendingUp}
        tone="teal"
      />
      <KpiCard
        label="Verified Buyer Leads"
        value={kpis.buyers_count}
        sub={`${kpis.verified_sites_count} HTTP-200 verified`}
        icon={Building2}
        tone="blue"
      />
      <KpiCard
        label="Direct Contact Coverage"
        value={`${kpis.direct_contact_pct.toFixed(0)}%`}
        sub={`${kpis.buyers_with_email} email · ${kpis.buyers_with_whatsapp} WA`}
        icon={PhoneCall}
        tone="violet"
      />
    </KpiRibbon>
  );
}
