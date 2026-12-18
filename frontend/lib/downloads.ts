// frontend/lib/downloads.ts
import type { BuyerRow, ChatMessage, MarketRow, SnapshotResponse } from "./types";

export function triggerBlobDownload(
  content: string | Blob,
  filename: string,
  mimeType = "text/plain;charset=utf-8;"
): void {
  const blob = content instanceof Blob ? content : new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function csvCell(val: unknown): string {
  const s = String(val ?? "").replace(/"/g, '""');
  return `"${s}"`;
}

export function downloadBuyersCsv(
  buyers: BuyerRow[],
  crmStages: Record<string, string> = {},
  filename = "shubh_bhoomi_buyers.csv"
): void {
  const headers = [
    "Company Name",
    "Country",
    "Industry Sector",
    "CRM Stage",
    "Website",
    "Website Status",
    "Email",
    "Phone",
    "WhatsApp",
    "Contact Page",
    "Buyer Fit / Notes",
    "Verification Source",
    "Verified At",
  ];
  const rows = [
    headers.map(csvCell).join(","),
    ...buyers.map((b) =>
      [
        b.company_name,
        b.country,
        b.industry_sector,
        crmStages[b.company_name] || "New",
        b.website_url,
        b.website_status,
        b.email,
        b.phone.replace(/\n/g, " / "),
        b.whatsapp_url,
        b.contact_page_url,
        b.buyer_fit_notes,
        b.verification_source_url,
        b.verified_at,
      ]
        .map(csvCell)
        .join(",")
    ),
  ];
  triggerBlobDownload(rows.join("\n"), filename, "text/csv;charset=utf-8;");
}

export function downloadMarketsCsv(
  markets: MarketRow[],
  filename = "shubh_bhoomi_markets.csv"
): void {
  const headers = [
    "Country",
    "Import Value (USD)",
    "India Share (%)",
    "Top Supplying Countries",
    "Key End-Use Industries",
    "Market Fit",
    "UN Comtrade API Endpoint",
  ];
  const rows = [
    headers.map(csvCell).join(","),
    ...markets.map((m) =>
      [
        m.country,
        m.import_value_usd,
        m.india_share_pct,
        m.top_suppliers_text,
        m.end_use,
        m.market_fit,
        m.api_endpoint_url,
      ]
        .map(csvCell)
        .join(",")
    ),
  ];
  triggerBlobDownload(rows.join("\n"), filename, "text/csv;charset=utf-8;");
}

export function downloadSnapshotJson(
  snapshot: SnapshotResponse,
  filename = "shubh_bhoomi_snapshot.json"
): void {
  triggerBlobDownload(
    JSON.stringify(snapshot, null, 2),
    filename,
    "application/json;charset=utf-8;"
  );
}

export function buildExecutiveMarkdownReport(snapshot: SnapshotResponse): string {
  const lines: string[] = [
    `# Shubh Bhoomi Export Market Intelligence Report`,
    `- **Active Product:** ${snapshot.active_product}`,
    `- **Last Synced:** ${snapshot.last_updated || "N/A"}`,
    `- **Google Sheet:** ${snapshot.sheet_url || "N/A"}`,
    "",
    `## Key Metrics`,
    `- **Addressable Imports:** $${snapshot.kpis.total_import_usd.toLocaleString("en-US")} across ${snapshot.kpis.markets_count} markets`,
    `- **Weighted India Share:** ${snapshot.kpis.weighted_india_share_pct.toFixed(1)}%`,
    `- **Verified Buyer Leads:** ${snapshot.kpis.buyers_count} (${snapshot.kpis.verified_sites_count} HTTP-200 verified)`,
    `- **Direct Contact Coverage:** ${snapshot.kpis.direct_contact_pct.toFixed(0)}% (${snapshot.kpis.buyers_with_email} emails, ${snapshot.kpis.buyers_with_whatsapp} WhatsApp)`,
    "",
    `## Target Markets`,
    `| Country | Import Value (USD) | India Share | Top Suppliers | Key End-Use |`,
    `| :--- | ---: | ---: | :--- | :--- |`,
    ...snapshot.markets.map(
      (m) =>
        `| ${m.country} | $${m.import_value_usd.toLocaleString("en-US")} | ${m.india_share_pct.toFixed(1)}% | ${m.top_suppliers_text} | ${m.end_use} |`
    ),
    "",
  ];

  if (snapshot.insights) {
    lines.push(
      `## AI Strategic Recommendations`,
      `> ${snapshot.insights.executive_summary}`,
      "",
      `**Lead Priority Market:** ${snapshot.insights.top_priority_market}`,
      "",
      `### Outreach Priority`,
      ...snapshot.insights.outreach_priority.map((item, i) => `${i + 1}. ${item}`),
      "",
      `### Risks & Gaps`,
      ...snapshot.insights.risks_and_gaps.map((item) => `- ${item}`),
      "",
      `### 30-Day Execution Plan`,
      ...snapshot.insights.thirty_day_plan.map((item) => `- ${item}`),
      ""
    );
  }

  lines.push(
    `## Verified Buyers (${snapshot.buyers.length})`,
    `| Company | Country | Sector | Status | Email | Phone / WhatsApp |`,
    `| :--- | :--- | :--- | :--- | :--- | :--- |`,
    ...snapshot.buyers.map(
      (b) =>
        `| ${b.company_name} | ${b.country} | ${b.industry_sector} | ${b.website_status} | ${b.email || "—"} | ${b.phone.replace(/\n/g, " / ") || b.whatsapp_label || "—"} |`
    ),
    ""
  );

  return lines.join("\n");
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function downloadChatBriefMarkdown(
  messages: ChatMessage[],
  activeProduct: string
): void {
  const lines: string[] = [
    `# Shubh Bhoomi · Bhoomi AI Trade Brief`,
    `- **Product:** ${activeProduct || "Active Dataset"}`,
    `- **Exported:** ${new Date().toISOString()}`,
    "",
  ];
  for (const m of messages) {
    lines.push(
      m.role === "user"
        ? `## Question\n${m.content}`
        : `## Bhoomi AI (${m.model_used || "Agent"})\n${m.content}`
    );
    if (m.tool_steps?.length) {
      lines.push("\n**Live Verification Steps:**");
      for (const s of m.tool_steps) {
        lines.push(`- [${s.ok ? "OK" : "WARN"}] ${s.tool}: ${s.summary}`);
      }
    }
    if (m.sources_used?.length) {
      lines.push("\n**Verified Sources:** " + m.sources_used.join(", "));
    }
    lines.push("");
  }
  triggerBlobDownload(lines.join("\n"), "shubh_bhoomi_ai_brief.md", "text/markdown;charset=utf-8;");
}

export function downloadChatBriefHtml(
  messages: ChatMessage[],
  activeProduct: string
): void {
  const sections = messages
    .map((m) => {
      const heading =
        m.role === "user"
          ? "Question"
          : `Bhoomi AI (${escapeHtml(m.model_used || "Agent")})`;
      const stepsHtml =
        m.tool_steps && m.tool_steps.length
          ? `<div class="steps"><strong>Live Verification Steps:</strong><ul>${m.tool_steps
              .map(
                (s) =>
                  `<li>[${s.ok ? "OK" : "WARN"}] <b>${escapeHtml(s.tool)}</b>: ${escapeHtml(s.summary)}</li>`
              )
              .join("")}</ul></div>`
          : "";
      const sourcesHtml =
        m.sources_used && m.sources_used.length
          ? `<div class="sources"><strong>Verified Sources:</strong> ${m.sources_used
              .map((u) => `<a href="${escapeHtml(u)}" target="_blank">${escapeHtml(u)}</a>`)
              .join(" · ")}</div>`
          : "";
      return `<section class="msg ${m.role}"><h3>${heading}</h3>${stepsHtml}<pre class="body">${escapeHtml(
        m.content
      )}</pre>${sourcesHtml}</section>`;
    })
    .join("\n");

  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Shubh Bhoomi · AI Trade Brief</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 860px; margin: 32px auto; padding: 0 20px; color: #0f172a; line-height: 1.55; }
  header { border-bottom: 2px solid #1b365d; padding-bottom: 12px; margin-bottom: 24px; }
  h1 { margin: 0; font-size: 20px; color: #1b365d; }
  .meta { font-size: 12px; color: #475569; margin-top: 4px; }
  .msg { border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; background: #fff; }
  .msg.user { background: #f8fafc; border-left: 4px solid #1b365d; }
  .msg.assistant { border-left: 4px solid #0f766e; }
  h3 { margin: 0 0 8px; font-size: 13px; text-transform: uppercase; letter-spacing: 0.04em; color: #1b365d; }
  pre.body { white-space: pre-wrap; font-family: inherit; margin: 0; font-size: 13.5px; }
  .steps { background: #f0fdfa; border: 1px solid #99f6e4; border-radius: 6px; padding: 8px 12px; margin-bottom: 10px; font-size: 12px; }
  .steps ul { margin: 4px 0 0 18px; padding: 0; }
  .sources { margin-top: 10px; padding-top: 8px; border-top: 1px solid #f1f5f9; font-size: 11.5px; color: #475569; word-break: break-all; }
  @media print { body { margin: 12px; } }
</style>
</head>
<body>
  <header>
    <h1>Shubh Bhoomi · Bhoomi AI Trade Brief</h1>
    <div class="meta">Product: ${escapeHtml(activeProduct || "Active Dataset")} · Exported: ${new Date().toLocaleString()}</div>
  </header>
  ${sections}
</body>
</html>`;

  triggerBlobDownload(html, "shubh_bhoomi_ai_brief.html", "text/html;charset=utf-8;");
}

export function downloadChatTranscriptJson(
  messages: ChatMessage[],
  activeProduct: string
): void {
  triggerBlobDownload(
    JSON.stringify(
      {
        product: activeProduct,
        exported_at: new Date().toISOString(),
        messages,
      },
      null,
      2
    ),
    "shubh_bhoomi_ai_transcript.json",
    "application/json;charset=utf-8;"
  );
}
