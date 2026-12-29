// frontend/lib/sheets-direct.ts
import crypto from "crypto";
import type {
  BuyerRow,
  InsightsData,
  MarketRow,
  SnapshotResponse,
  SourceRow,
  SupplierShare,
} from "./types";

const TAB_MARKETS = "1_Target_Markets";
const TAB_BUYERS = "2_Verified_Buyers";
const TAB_SOURCES = "3_Sources_Methodology";
const TAB_INSIGHTS = "4_AI_Insights";
const TAB_HISTORY = "5_Run_History";

const HYPERLINK_RE = /^=HYPERLINK\(\s*"((?:[^"]|"")*)"\s*,\s*"((?:[^"]|"")*)"\s*\)$/i;
const SUPPLIER_RE = /(?:\d+\.\s*)?([^$(;]+?)\s*\(\$([\d.]+)M\s*\/\s*([\d.]+)%\)/g;
const EMAIL_RE = /^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,10}$/i;

let cachedToken: { token: string; expiresAt: number } | null = null;

function extractSheetId(raw: string): string {
  const trimmed = raw.trim();
  const match = trimmed.match(/\/spreadsheets\/d\/([a-zA-Z0-9-_]+)/);
  return match ? match[1] : trimmed;
}

export function isDirectSheetsConfigured(): boolean {
  return Boolean(
    process.env.GOOGLE_SHEET_ID?.trim() &&
      process.env.GOOGLE_SERVICE_ACCOUNT_JSON?.trim()
  );
}

function base64Url(input: string | Buffer): string {
  return Buffer.from(input)
    .toString("base64")
    .replace(/=/g, "")
    .replace(/\+/g, "-")
    .replace(/\//g, "_");
}

async function getAccessToken(rawCreds: string): Promise<string> {
  const nowSec = Math.floor(Date.now() / 1000);
  if (cachedToken && cachedToken.expiresAt - 60 > nowSec) {
    return cachedToken.token;
  }

  const creds = JSON.parse(rawCreds) as {
    client_email: string;
    private_key: string;
    token_uri?: string;
  };
  const privateKey = creds.private_key.includes("\\n") && !creds.private_key.includes("\n")
    ? creds.private_key.replace(/\\n/g, "\n")
    : creds.private_key;

  const tokenUri = creds.token_uri || "https://oauth2.googleapis.com/token";
  const header = base64Url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const payload = base64Url(
    JSON.stringify({
      iss: creds.client_email,
      scope: "https://www.googleapis.com/auth/spreadsheets.readonly",
      aud: tokenUri,
      iat: nowSec,
      exp: nowSec + 3600,
    })
  );
  const signingInput = `${header}.${payload}`;
  const signer = crypto.createSign("RSA-SHA256");
  signer.update(signingInput);
  signer.end();
  const signature = base64Url(signer.sign(privateKey));
  const assertion = `${signingInput}.${signature}`;

  const resp = await fetch(tokenUri, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion,
    }),
    cache: "no-store",
  });

  if (!resp.ok) {
    throw new Error(`Google OAuth failed (HTTP ${resp.status})`);
  }
  const data = (await resp.json()) as { access_token: string; expires_in: number };
  cachedToken = { token: data.access_token, expiresAt: nowSec + (data.expires_in || 3600) };
  return data.access_token;
}

function stripLeadingQuote(val: unknown): string {
  if (val === null || val === undefined) return "";
  const s = String(val);
  return s.startsWith("'") ? s.slice(1) : s;
}

function parseUsd(val: unknown): number {
  if (typeof val === "number" && Number.isFinite(val)) return Math.round(val);
  const cleaned = String(val ?? "").replace(/[^0-9.]/g, "");
  const num = parseFloat(cleaned);
  return Number.isFinite(num) ? Math.round(num) : 0;
}

function domainLabel(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./i, "");
  } catch {
    return url;
  }
}

function parseHyperlink(val: unknown): { label: string; url: string } {
  const s = String(val ?? "").trim();
  const m = s.match(HYPERLINK_RE);
  if (m) {
    return {
      url: m[1].replace(/""/g, '"').trim(),
      label: m[2].replace(/""/g, '"').trim(),
    };
  }
  const clean = stripLeadingQuote(s).trim();
  if (/^https?:\/\//i.test(clean)) {
    return { label: domainLabel(clean), url: clean };
  }
  return { label: clean, url: "" };
}

function parseSuppliers(text: string): SupplierShare[] {
  const out: SupplierShare[] = [];
  if (!text) return out;
  for (const part of text.split(";")) {
    SUPPLIER_RE.lastIndex = 0;
    const m = SUPPLIER_RE.exec(part.trim());
    if (m) {
      const musd = parseFloat(m[2]);
      out.push({
        name: m[1].trim(),
        value_musd: musd,
        value_usd: Math.round(musd * 1_000_000),
        share_pct: parseFloat(m[3]),
      });
    }
  }
  return out;
}

function rowsToRecords(values?: unknown[][]): Record<string, string>[] {
  if (!values || values.length < 2) return [];
  const headers = values[0].map((h) => String(h ?? "").trim());
  const out: Record<string, string>[] = [];
  for (const row of values.slice(1)) {
    if (!row.some((c) => String(c ?? "").trim().length > 0)) continue;
    const rec: Record<string, string> = {};
    headers.forEach((h, i) => {
      rec[h] = row[i] !== undefined ? String(row[i]) : "";
    });
    out.push(rec);
  }
  return out;
}

function parseInsights(rows: Record<string, string>[]): InsightsData | null {
  if (!rows.length) return null;
  const out: InsightsData = {
    meta: "",
    executive_summary: "",
    top_priority_market: "",
    outreach_priority: [],
    risks_and_gaps: [],
    thirty_day_plan: [],
  };
  for (const r of rows) {
    const sec = stripLeadingQuote(r["Section"]).trim();
    const det = stripLeadingQuote(r["Details"]).trim();
    if (!det) continue;
    if (sec === "Meta") out.meta = det;
    else if (sec === "Executive Summary") out.executive_summary = det;
    else if (sec === "Top Priority Market") out.top_priority_market = det;
    else if (sec === "Outreach Sequence") out.outreach_priority.push(det);
    else if (sec === "Risks & Gaps") out.risks_and_gaps.push(det);
    else if (sec === "30-Day Execution Plan") out.thirty_day_plan.push(det);
  }
  return out;
}

export async function readSnapshotDirectFromSheets(): Promise<SnapshotResponse> {
  const sheetId = extractSheetId(process.env.GOOGLE_SHEET_ID || "");
  const rawCreds = process.env.GOOGLE_SERVICE_ACCOUNT_JSON || "";
  const token = await getAccessToken(rawCreds);
  const sheetUrl = `https://docs.google.com/spreadsheets/d/${sheetId}/edit`;
  const headers = { Authorization: `Bearer ${token}` };

  // Inspect existing tab names first so optional tabs never cause HTTP 400
  const metaResp = await fetch(
    `https://sheets.googleapis.com/v4/spreadsheets/${sheetId}?fields=sheets.properties.title`,
    { headers, cache: "no-store" }
  );
  if (!metaResp.ok) {
    throw new Error(`Sheets metadata error (HTTP ${metaResp.status})`);
  }
  const metaJson = (await metaResp.json()) as {
    sheets?: { properties?: { title?: string } }[];
  };
  const titles = new Set(
    (metaJson.sheets || []).map((s) => s.properties?.title || "").filter(Boolean)
  );
  const wanted = [TAB_MARKETS, TAB_BUYERS, TAB_SOURCES, TAB_INSIGHTS, TAB_HISTORY].filter(
    (t) => titles.has(t)
  );

  if (!wanted.length) {
    return {
      sheet_url: sheetUrl,
      last_updated: "",
      active_product: "HS 281511 — Solid Caustic Soda Flakes",
      kpis: {
        total_import_usd: 0,
        markets_count: 0,
        weighted_india_share_pct: 0,
        buyers_count: 0,
        verified_sites_count: 0,
        buyers_with_email: 0,
        buyers_with_whatsapp: 0,
        direct_contact_pct: 0,
      },
      markets: [],
      buyers: [],
      sources: [],
      insights: null,
      history: [],
    };
  }

  const qs = new URLSearchParams({ valueRenderOption: "FORMULA" });
  wanted.forEach((t) => qs.append("ranges", `'${t}'!A1:P1050`));

  const batchResp = await fetch(
    `https://sheets.googleapis.com/v4/spreadsheets/${sheetId}/values:batchGet?${qs.toString()}`,
    { headers, cache: "no-store" }
  );
  if (!batchResp.ok) {
    throw new Error(`Sheets batchGet error (HTTP ${batchResp.status})`);
  }
  const batchJson = (await batchResp.json()) as {
    valueRanges?: { values?: unknown[][] }[];
  };

  const byTab: Record<string, unknown[][]> = {};
  wanted.forEach((t, i) => {
    byTab[t] = batchJson.valueRanges?.[i]?.values || [];
  });

  const markets: MarketRow[] = [];
  for (const r of rowsToRecords(byTab[TAB_MARKETS])) {
    const country = stripLeadingQuote(r["Country"]).trim();
    if (!country || country.toUpperCase().startsWith("TOTAL")) continue;
    const apiLink = parseHyperlink(r["Primary API Endpoint"]);
    const supText = stripLeadingQuote(r["Top 3 Supplying Countries (UN Comtrade 2024)"]);
    const suppliers = parseSuppliers(supText);
    const indiaShare = suppliers.find((s) => s.name.toLowerCase() === "india")?.share_pct || 0;
    markets.push({
      country,
      import_value_usd: parseUsd(r["2024 Total Import Value (USD)"]),
      top_suppliers_text: supText,
      top_suppliers: suppliers,
      india_share_pct: indiaShare,
      end_use: stripLeadingQuote(r["Key End-Use Industries"]),
      market_fit: stripLeadingQuote(r["Why Strong Market for Shubh Bhoomi"]),
      api_endpoint_url: apiLink.url,
      api_endpoint_label: apiLink.label || "UN Comtrade JSON",
    });
  }

  const buyers: BuyerRow[] = [];
  for (const r of rowsToRecords(byTab[TAB_BUYERS])) {
    const company = stripLeadingQuote(r["Company Name"]).trim();
    if (!company) continue;
    const site = parseHyperlink(r["Official Website"]);
    const email = parseHyperlink(r["Email"]);
    const wa = parseHyperlink(r["WhatsApp"]);
    const cp = parseHyperlink(r["Contact Page"]);
    const src = parseHyperlink(r["Verification Source"]);
    const cleanEmail = email.label.replace(/^mailto:/i, "");
    buyers.push({
      company_name: company,
      country: stripLeadingQuote(r["Country"]),
      industry_sector: stripLeadingQuote(r["Industry Sector"]),
      website_label: site.label,
      website_url: site.url,
      website_status: stripLeadingQuote(r["Website Status"]),
      email: cleanEmail,
      email_href: email.url || (EMAIL_RE.test(cleanEmail) ? `mailto:${cleanEmail}` : ""),
      phone: stripLeadingQuote(r["Phone"]),
      whatsapp_label: wa.label,
      whatsapp_url: wa.url,
      contact_page_label: cp.label,
      contact_page_url: cp.url,
      buyer_fit_notes: stripLeadingQuote(r["Buyer Fit / Notes"]),
      verification_source_label: src.label,
      verification_source_url: src.url,
      verified_at: stripLeadingQuote(r["Verified At"]),
    });
  }

  const sources: SourceRow[] = rowsToRecords(byTab[TAB_SOURCES]).map((r) => {
    const link = parseHyperlink(r["URL"]);
    return {
      dataset: stripLeadingQuote(r["Dataset"]),
      source: stripLeadingQuote(r["Source"]),
      url_label: link.label,
      url: link.url,
      notes: stripLeadingQuote(r["Notes"]),
    };
  });

  const insights = parseInsights(rowsToRecords(byTab[TAB_INSIGHTS]));
  const history = rowsToRecords(byTab[TAB_HISTORY]).map((rec) => {
    const clean: Record<string, string> = {};
    Object.entries(rec).forEach(([k, v]) => {
      clean[k] = stripLeadingQuote(v);
    });
    return clean;
  });

  const totalUsd = markets.reduce((acc, m) => acc + m.import_value_usd, 0);
  const buyersCount = buyers.length;
  const verifiedSites = buyers.filter((b) => b.website_status.includes("VERIFIED")).length;
  const withEmail = buyers.filter((b) => Boolean(b.email)).length;
  const withWhatsapp = buyers.filter((b) => Boolean(b.whatsapp_url)).length;
  const withDirect = buyers.filter((b) => Boolean(b.email || b.phone || b.whatsapp_url)).length;
  const weightedIndia = totalUsd > 0
    ? Number((markets.reduce((a, m) => a + m.india_share_pct * m.import_value_usd, 0) / totalUsd).toFixed(1))
    : 0;

  return {
    sheet_url: sheetUrl,
    last_updated: history[0]?.["Timestamp (UTC)"] || buyers[0]?.verified_at || "",
    active_product:
      history[0]?.["Product / HS Code"] || "HS 281511 — Solid Caustic Soda Flakes",
    kpis: {
      total_import_usd: totalUsd,
      markets_count: markets.length,
      weighted_india_share_pct: weightedIndia,
      buyers_count: buyersCount,
      verified_sites_count: verifiedSites,
      buyers_with_email: withEmail,
      buyers_with_whatsapp: withWhatsapp,
      direct_contact_pct: buyersCount ? Number(((withDirect / buyersCount) * 100).toFixed(1)) : 0,
    },
    markets,
    buyers,
    sources,
    insights,
    history,
  };
}