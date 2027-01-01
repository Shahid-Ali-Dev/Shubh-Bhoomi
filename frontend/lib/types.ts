// frontend/lib/types.ts
export interface SupplierShare {
  name: string;
  value_usd: number;
  value_musd: number;
  share_pct: number;
}

export interface MarketRow {
  country: string;
  import_value_usd: number;
  top_suppliers_text: string;
  top_suppliers: SupplierShare[];
  india_share_pct: number;
  end_use: string;
  market_fit: string;
  api_endpoint_url: string;
  api_endpoint_label: string;
}

export interface BuyerRow {
  company_name: string;
  country: string;
  industry_sector: string;
  website_label: string;
  website_url: string;
  website_status: string;
  email: string;
  email_href: string;
  phone: string;
  whatsapp_label: string;
  whatsapp_url: string;
  contact_page_label: string;
  contact_page_url: string;
  buyer_fit_notes: string;
  verification_source_label: string;
  verification_source_url: string;
  verified_at: string;
}

export interface SourceRow {
  dataset: string;
  source: string;
  url_label: string;
  url: string;
  notes: string;
}

export interface InsightsData {
  meta: string;
  executive_summary: string;
  top_priority_market: string;
  outreach_priority: string[];
  risks_and_gaps: string[];
  thirty_day_plan: string[];
}

export interface KpiSummary {
  total_import_usd: number;
  markets_count: number;
  weighted_india_share_pct: number;
  buyers_count: number;
  verified_sites_count: number;
  buyers_with_email: number;
  buyers_with_whatsapp: number;
  direct_contact_pct: number;
}

export interface ProductSummary {
  hs_code: string;
  label: string;
  product_name: string;
  sector_terms?: string;
  google_sheet_id?: string;
  sheet_url?: string;
  buyers_count: number;
  markets_count: number;
  latest_period?: string;
  last_updated?: string;
}

export interface SnapshotResponse {
  sheet_url: string;
  last_updated: string;
  hs_code?: string;
  period?: string;
  active_product: string;
  available_products?: ProductSummary[];
  kpis: KpiSummary;
  markets: MarketRow[];
  buyers: BuyerRow[];
  sources: SourceRow[];
  insights: InsightsData | null;
  history: Record<string, string>[];
}

export interface PresetItem {
  hs_code: string;
  label: string;
  product_name: string;
}

export interface PresetsResponse {
  presets: PresetItem[];
  focus_countries: string[];
  selection_modes: { id: "focus_markets" | "global_top_n"; label: string }[];
}

export interface UpdateRequestPayload {
  hs_code: string;
  product_name: string;
  sector_terms?: string;
  custom_sheet_id?: string;
  period: string;
  selection_mode: "focus_markets" | "global_top_n";
  top_n_countries: number;
  buyers_per_country: number;
  max_total_buyers?: number | null;
  refresh_markets: boolean;
  refresh_buyers: boolean;
  verify_mx?: boolean;
  verify_gleif?: boolean;
  use_playwright?: boolean;
  generate_insights: boolean;
  sync_sheets: boolean;
}

export interface JobStatusResponse {
  job_id: string;
  status: "queued" | "running" | "completed" | "failed";
  step: string;
  progress_pct: number;
  started_at: string;
  finished_at?: string | null;
  runtime_sec?: number | null;
  logs: string[];
  summary?: Record<string, unknown> | null;
  error?: string | null;
}

export interface HealthResponse {
  status: string;
  version?: string;
  database?: { connected: boolean; dialect: string; error?: string };
  sheets_configured: boolean;
  gemini_configured: boolean;
  groq_configured: boolean;
  llm_configured?: boolean;
  playwright_enabled?: boolean;
  email_provider?: string;
  email_dry_run?: boolean;
  passcode_required?: boolean;
}

export type BackendStatus = "checking" | "ready" | "sleeping";

export interface RefreshInsightsResponse {
  insights: InsightsData;
  model_used: string;
  synced_to_sheet: boolean;
}

export interface AgentStepTrace {
  tool: string;
  args: Record<string, unknown>;
  summary: string;
  ok: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  model_used?: string;
  tool_steps?: AgentStepTrace[];
  sources_used?: string[];
  timestamp?: string;
}

export interface ChatApiResponse {
  reply: string;
  model_used: string;
  tool_steps: AgentStepTrace[];
  sources_used: string[];
}