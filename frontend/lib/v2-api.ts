// frontend/lib/v2-api.ts
import { BACKEND_BASE_URL } from "./api";

// Lightweight in-memory GET cache so tab & route switches render immediately
const _getCache = new Map<string, { ts: number; data: unknown }>();
const DEFAULT_CACHE_TTL_MS = 20_000;

export function invalidateV2Cache(prefix = ""): void {
  if (!prefix) {
    _getCache.clear();
    return;
  }
  for (const k of Array.from(_getCache.keys())) {
    if (k.startsWith(prefix)) _getCache.delete(k);
  }
}

export function peekV2Cache<T>(path: string): T | null {
  const hit = _getCache.get(path);
  return hit ? (hit.data as T) : null;
}

async function reqJson<T>(path: string, init?: RequestInit, ttlMs = 0): Promise<T> {
  const isGet = !init?.method || init.method.toUpperCase() === "GET";
  if (isGet && ttlMs > 0) {
    const hit = _getCache.get(path);
    if (hit && Date.now() - hit.ts < ttlMs) {
      return hit.data as T;
    }
  }
  const resp = await fetch(`${BACKEND_BASE_URL}${path}`, {
    cache: "no-store",
    ...init,
  });
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string; message?: string };
      msg = body.detail || body.message || msg;
    } catch {
      // keep HTTP fallback
    }
    throw new Error(msg);
  }
  const json = (await resp.json()) as T;
  if (isGet && ttlMs > 0) {
    _getCache.set(path, { ts: Date.now(), data: json });
  } else if (!isGet) {
    // Mutations safely invalidate related caches
    if (path.includes("/buyers")) invalidateV2Cache("/api/buyers");
    if (path.includes("/ml/")) invalidateV2Cache("/api/ml");
    if (path.includes("/markets/")) invalidateV2Cache("/api/markets");
    if (path.includes("/outreach")) invalidateV2Cache("/api/outreach");
  }
  return json;
}

export { DEFAULT_CACHE_TTL_MS };

export interface BuyerEnrichment {
  enriched_at: string;
  site_title: string;
  site_description: string;
  product_page_snippet: string;
  product_form_cue: string;
  contact_name_hint: string;
  contact_role: string;
  icebreaker: string;
  bullets: string[];
  fetched_live: boolean;
  fetched_urls: string[];
}

export interface DbBuyerItem {
  id: number;
  hs_code: string;
  company_name: string;
  country: string;
  industry_sector: string;
  website_label: string;
  website_url: string;
  website_status: string;
  email: string;
  email_href: string;
  email_mx_valid: boolean | null;
  phone: string;
  whatsapp_label: string;
  whatsapp_url: string;
  contact_page_url: string;
  buyer_fit_notes: string;
  fit_score_rule: number;
  ml_fit_prob: number | null;
  ml_tier: string | null;
  entity_verified: boolean;
  gleif_lei: string;
  potential_duplicate_of_id?: number | null;
  human_label: string | null;
  outreach_status: string;
  verification_source_label?: string;
  verification_source_url: string;
  verified_at: string;
  first_seen_at?: string;
  // v2.5 computed flags
  contact_name_hint?: string;
  contact_role?: string;
  email_domain_mismatch?: boolean;
  email_typo_suggestion?: string;
  foreign_phone_flag?: boolean;
  possible_duplicate?: boolean;
  small_pack_flag?: boolean;
  bonus_overlap?: boolean;
  is_noise_suspect?: boolean;
  noise_reason?: string;
  product_form_cue?: string;
  personalization_ready?: boolean;
  contact_coverage_score?: number;
  has_enrichment?: boolean;
  enrichment?: BuyerEnrichment | null;
  uncertainty_score?: number;
  ml_explanation?: {
    model: string;
    probability: number;
    tier: string;
    top_positive: { feature: string; label: string; impact: number }[];
    top_negative: { feature: string; label: string; impact: number }[];
  } | null;
  contacts?: {
    id: number;
    type: string;
    value: string;
    role_hint: string;
    is_primary: boolean;
    mx_valid: boolean | null;
    mx_hosts: string;
    confidence: number;
  }[];
  history?: {
    job_id: string;
    is_new_in_run: boolean;
    website_status: string;
    primary_email: string;
    fit_score_rule: number;
    recorded_at: string;
  }[];
}

export interface PaginatedBuyers {
  items: DbBuyerItem[];
  total: number;
  page: number;
  limit: number;
  pages: number;
}

export interface BuyerStats {
  total_buyers: number;
  verified_sites: number;
  with_email: number;
  mx_valid_emails: number;
  with_whatsapp: number;
  entity_verified: number;
  by_country: { country: string; count: number }[];
  by_human_label: Record<string, number>;
  health?: {
    outreach_ready: number;
    named_contacts: number;
    foreign_phone: number;
    duplicates: number;
    noise_suspect: number;
    email_typos: number;
    whatsapp_only: number;
    missing_email: number;
    site_issues?: number;
  };
}

export function fetchDbBuyers(params: Record<string, string | number | boolean | undefined>) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
  });
  return reqJson<PaginatedBuyers>(`/api/buyers?${qs.toString()}`);
}

export function fetchBuyerStats(hsCode = "") {
  return reqJson<BuyerStats>(`/api/buyers/stats${hsCode ? `?hs_code=${encodeURIComponent(hsCode)}` : ""}`, undefined, DEFAULT_CACHE_TTL_MS);
}

export function fetchBuyerDetail(buyerId: number) {
  return reqJson<DbBuyerItem>(`/api/buyers/${buyerId}`);
}

export function fetchDuplicateGroups() {
  return reqJson<{
    groups: { key: string; reason: string; count: number; countries: string[]; items: DbBuyerItem[] }[];
    total_groups: number;
  }>("/api/buyers/duplicates");
}

export function postBuyerLabel(
  buyerId: number,
  label: "qualified" | "disqualified" | "duplicate" | null,
  passcode: string,
  note = ""
) {
  return reqJson<DbBuyerItem>(`/api/buyers/${buyerId}/label`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ label, note }),
  });
}

export function postBulkBuyerLabel(
  buyerIds: number[],
  label: "qualified" | "disqualified" | "duplicate" | null,
  passcode: string
) {
  return reqJson<{ updated: number; label: string | null }>("/api/buyers/bulk-label", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ buyer_ids: buyerIds, label }),
  });
}

export function patchBuyerApi(
  buyerId: number,
  payload: Partial<{
    company_name: string;
    industry_sector: string;
    primary_email: string;
    primary_phone: string;
    primary_whatsapp: string;
    buyer_fit_notes: string;
  }>,
  passcode: string
) {
  return reqJson<DbBuyerItem>(`/api/buyers/${buyerId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });
}

export function enrichBuyerApi(buyerId: number, passcode: string, fetchLive = true) {
  return reqJson<{ buyer_id: number; enrichment: BuyerEnrichment }>(
    `/api/buyers/${buyerId}/enrich?fetch_live=${fetchLive ? "true" : "false"}`,
    {
      method: "POST",
      headers: { "X-Demo-Passcode": passcode },
    }
  );
}

// Navigation summary badges
export interface NavSummaryCounts {
  pending_drafts: number;
  replied_threads: number;
  active_campaigns: number;
  unlabeled_buyers: number;
}
export const fetchNavSummary = (hsCode = "") => {
  const qs = hsCode.trim() ? `?hs_code=${encodeURIComponent(hsCode.trim())}` : "";
  return reqJson<NavSummaryCounts>(`/api/outreach/summary${qs}`, undefined, 15_000);
};

// Markets & Forecasts
export interface MarketTimeseriesResponse {
  hs_code: string;
  years: string[];
  countries_count: number;
  countries: {
    country: string;
    is_focus_market: boolean;
    years_count: number;
    series: { period_year: string; import_value_usd: number; india_share_pct: number }[];
    metrics: {
      latest_year: string | null;
      latest_value_usd: number;
      latest_india_share_pct: number;
      yoy_growth_pct: number | null;
      cagr_3y_pct: number | null;
      india_share_delta_pp: number | null;
      volatility_cv: number | null;
      opportunity_index: number;
    };
  }[];
}

export interface MarketForecastResponse {
  hs_code: string;
  status: string;
  message?: string;
  countries_forecasted: number;
  countries: {
    country: string;
    status: string;
    selected_model?: string;
    india_share_slope_pp_per_yr?: number;
    beats_naive_baseline?: boolean;
    backtest?: Record<string, { mae_usd: number; rmse_usd: number; mape_pct: number }>;
    history: { year: string; import_value_usd: number; india_share_pct: number }[];
    forecasts: {
      year: string;
      forecast_usd: number;
      low_80_usd: number;
      high_80_usd: number;
      projected_india_share_pct: number;
      vs_latest_pct: number;
    }[];
  }[];
}

export interface MarketBriefResponse {
  headline: string;
  summary: string;
  entry_order: string[];
  watchouts: string[];
  model_used: string;
}

export const fetchMarketTimeseries = (hsCode = "281511") =>
  reqJson<MarketTimeseriesResponse>(`/api/markets/timeseries?hs_code=${encodeURIComponent(hsCode)}`, undefined, DEFAULT_CACHE_TTL_MS);

export const fetchMarketForecast = (hsCode = "281511", horizon = 2) =>
  reqJson<MarketForecastResponse>(`/api/markets/forecast?hs_code=${encodeURIComponent(hsCode)}&horizon=${horizon}`, undefined, DEFAULT_CACHE_TTL_MS);

export const triggerMarketBackfill = (passcode: string, hsCode = "281511") =>
  reqJson<Record<string, unknown>>("/api/markets/backfill", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ hs_code: hsCode, top_n_countries: 5 }),
  });

export const fetchMarketBrief = (hsCode = "281511") =>
  reqJson<MarketBriefResponse>(`/api/ai/market-brief?hs_code=${encodeURIComponent(hsCode)}`, {
    method: "POST",
  });

// ML Studio
export interface MlStatusResponse {
  scope_hs_code?: string;
  total_buyers: number;
  human_labeled_count: number;
  ml_scored_count: number;
  global_total_buyers?: number;
  global_human_labeled_count?: number;
  global_ml_scored_count?: number;
  human_label_threshold: number;
  lead_scorer_trained: boolean;
  lead_scorer_metrics: {
    trained_at: string;
    best_model: string;
    cv_folds: number;
    n_samples: number;
    positive_rate: number;
    label_source: string;
    honesty_note: string;
    best_metrics: { roc_auc: number; pr_auc: number; f1: number; precision_at_20: number; brier_score: number };
    model_comparison: { model: string; roc_auc: number; pr_auc: number; f1: number; precision_at_20: number; brier_score: number }[];
    feature_importances: { feature: string; description: string; importance: number }[];
  } | null;
}

export interface MlDistributionResponse {
  total_buyers: number;
  histogram: { range: string; count: number }[];
  tiers: Record<string, number>;
  active_learning_queue: DbBuyerItem[];
}

export interface SimulateLeadResult {
  probability: number;
  percent: number;
  tier: string;
  note: string;
  factors: { label: string; impact: number; active: boolean }[];
}

export interface ClustersResponse {
  status: string;
  message?: string;
  n_buyers: number;
  n_clusters?: number;
  silhouette_score?: number;
  clusters: {
    cluster_id: number;
    label: string;
    top_keywords: string[];
    count: number;
    countries: Record<string, number>;
    sample_companies: { id: number; company_name: string; country: string }[];
  }[];
}

export const fetchMlStatus = (hsCode = "") => {
  const qs = hsCode.trim() ? `?hs_code=${encodeURIComponent(hsCode.trim())}` : "";
  return reqJson<MlStatusResponse>(`/api/ml/status${qs}`, undefined, DEFAULT_CACHE_TTL_MS);
};
export const fetchMlDistribution = (hsCode = "") =>
  reqJson<MlDistributionResponse>(`/api/ml/distribution${hsCode ? `?hs_code=${encodeURIComponent(hsCode)}` : ""}`, undefined, DEFAULT_CACHE_TTL_MS);
export const fetchMlClusters = (hsCode = "") =>
  reqJson<ClustersResponse>(`/api/ml/clusters${hsCode ? `?hs_code=${encodeURIComponent(hsCode)}` : ""}`, undefined, DEFAULT_CACHE_TTL_MS);
export const triggerMlTrain = (passcode: string) =>
  reqJson<Record<string, unknown>>("/api/ml/train", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ score_after_train: true }),
  });
export const simulateLeadScore = (payload: Record<string, boolean>) =>
  reqJson<SimulateLeadResult>("/api/ml/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

// Outreach & Inbox
export interface DraftQualityScore {
  score: number;
  spam_risk: "low" | "medium" | "high";
  word_count: number;
  personalization_hits: string[];
  warnings: string[];
}

export interface CampaignEligibility {
  total_buyers_hs: number;
  with_email: number;
  already_enrolled: number;
  eligible_unenrolled: number;
  skipped_total: number;
  skipped_counts: Record<string, number>;
}

export interface OutreachCampaign {
  id: number;
  name: string;
  hs_code: string;
  product_name: string;
  tone?: string;
  eligibility?: CampaignEligibility;
  language?: string;
  max_touches: number;
  min_business_days: number;
  max_business_days: number;
  daily_send_cap: number;
  per_domain_daily_cap?: number;
  dry_run: boolean;
  status: string;
  created_at?: string | null;
  analytics: {
    total_sequences: number;
    emails_sent: number;
    opened_messages?: number;
    replied_sequences: number;
    completed_no_reply: number;
    bounced_sequences: number;
    unsubscribed_sequences: number;
    reply_rate_pct: number;
    bounce_rate_pct?: number;
    by_status: Record<string, number>;
  };
}

export interface OutreachMessage {
  id: number;
  direction: "outbound" | "inbound";
  touch_number: number;
  subject: string;
  body_text: string;
  provider: string;
  status: string;
  model_used: string;
  lint_warnings: string[];
  sent_at: string | null;
  opened_at?: string | null;
  replied_at: string | null;
  error_message?: string;
  quality?: DraftQualityScore;
}

export interface OutreachSequence {
  id: number;
  campaign_id: number;
  campaign_name?: string;
  buyer_id: number;
  company_name: string;
  country: string;
  industry_sector?: string;
  website_url?: string;
  phone?: string;
  whatsapp?: string;
  ml_tier?: string | null;
  ml_fit_prob?: number | null;
  has_enrichment?: boolean;
  has_inbound?: boolean;
  has_warnings?: boolean;
  recipient_email: string;
  status: string;
  current_touch: number;
  max_touches: number;
  next_send_at: string | null;
  last_sent_at: string | null;
  replied_at: string | null;
  updated_at?: string | null;
  stop_reason: string;
  messages?: OutreachMessage[];
  events?: {
    id: number;
    event_type: string;
    touch_number: number;
    detail: string;
    created_at: string | null;
  }[];
}

export interface InboxResponse {
  items: OutreachSequence[];
  total: number;
  status_counts: Record<string, number>;
  facets: {
    countries: string[];
    campaigns: { id: number; name: string }[];
  };
}

export interface GlobalEventItem {
  id: number;
  sequence_id: number;
  campaign_id: number;
  campaign_name: string;
  buyer_id: number;
  company_name: string;
  country: string;
  email: string;
  event_type: string;
  touch_number: number;
  detail: string;
  created_at: string | null;
}

export interface ReplyTriageResult {
  intent: string;
  confidence: number;
  summary: string;
  recommended_crm_stage: string;
  suggested_subject: string;
  suggested_reply: string;
  model_used: string;
}

export const fetchCampaigns = (hsCode = "") => {
  const qs = hsCode.trim() ? `?hs_code=${encodeURIComponent(hsCode.trim())}` : "";
  return reqJson<{ items: OutreachCampaign[] }>(`/api/outreach/campaigns${qs}`, undefined, 15_000);
};
export const createCampaign = (payload: Record<string, unknown>, passcode: string) =>
  reqJson<{ id: number; name: string }>("/api/outreach/campaigns", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });
export const enrollCampaign = (
  campaignId: number,
  passcode: string,
  useLlm = true,
  buyerIds?: number[],
  options: { autoSelectLimit?: number; includeFlagged?: boolean; requireMxValid?: boolean } = {}
) =>
  reqJson<{
    enrolled: number;
    skipped: { buyer_id: number; reason: string }[];
    skipped_breakdown?: Record<string, number>;
  }>(
    `/api/outreach/campaigns/${campaignId}/enroll`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
      body: JSON.stringify({
        buyer_ids: buyerIds && buyerIds.length ? buyerIds : undefined,
        auto_select_limit: options.autoSelectLimit ?? 100,
        include_flagged: options.includeFlagged ?? false,
        require_mx_valid: options.requireMxValid ?? false,
        use_llm: useLlm,
      }),
    }
  );
export const approveCampaign = (campaignId: number, passcode: string) =>
  reqJson<{ approved_count: number }>(`/api/outreach/campaigns/${campaignId}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({}),
  });
export const triggerSchedulerTick = (passcode: string) =>
  reqJson<{ sent: number; stopped: number; deferred: number; failed: number }>("/api/outreach/tick", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
  });

export const fetchInboxThreads = (params: Record<string, string | number | boolean | undefined> | string = "") => {
  if (typeof params === "string") {
    return reqJson<InboxResponse>(
      `/api/outreach/inbox${params ? `?filter_status=${encodeURIComponent(params)}` : ""}`
    );
  }
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
  });
  return reqJson<InboxResponse>(`/api/outreach/inbox?${qs.toString()}`);
};

export const fetchGlobalEvents = (params: Record<string, string | number | undefined> = {}) => {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
  });
  return reqJson<{ items: GlobalEventItem[]; event_types: string[] }>(`/api/outreach/events?${qs.toString()}`);
};

export const pauseSequenceApi = (sequenceId: number, passcode: string) =>
  reqJson<{ sequence_id: number; status: string }>(`/api/outreach/sequences/${sequenceId}/pause`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });
export const resumeSequenceApi = (sequenceId: number, passcode: string) =>
  reqJson<{ sequence_id: number; status: string }>(`/api/outreach/sequences/${sequenceId}/resume`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });
export const classifyReplyApi = (sequenceId: number, passcode: string) =>
  reqJson<ReplyTriageResult>(`/api/outreach/sequences/${sequenceId}/classify-reply`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });

export const simulateDemoReply = (sequenceId: number, bodyText: string, passcode: string) =>
  reqJson<{ status: string; opt_out_detected: boolean }>("/api/outreach/demo/simulate-reply", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ sequence_id: sequenceId, body_text: bodyText }),
  });

export const fetchSuppression = () =>
  reqJson<{
    items: { id: number; entry_type?: string; value: string; reason: string; source_detail?: string; created_at: string | null }[];
  }>("/api/outreach/suppression", undefined, DEFAULT_CACHE_TTL_MS);
export const createSuppressionApi = (
  payload: { entry_type: "email" | "domain"; value: string; reason: string; source_detail?: string },
  passcode: string
) =>
  reqJson<{ id: number; value: string; reason: string }>("/api/outreach/suppression", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });
export const bulkSuppressionApi = (entries: string[], reason: string, passcode: string) =>
  reqJson<{ added: number }>("/api/outreach/suppression/bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ entries, reason }),
  });
export const deleteSuppressionApi = (entryId: number, passcode: string) =>
  reqJson<{ deleted: number }>(`/api/outreach/suppression/${entryId}`, {
    method: "DELETE",
    headers: { "X-Demo-Passcode": passcode },
  });

export interface SenderProfileData {
  company_name: string;
  sender_name: string;
  sender_title?: string;
  sender_email: string;
  reply_to_email: string;
  phone_whatsapp?: string;
  website_url?: string;
  linkedin_url?: string;
  company_oneliner?: string;
  physical_address: string;
  ports_of_loading: string;
  certifications: string;
  packaging_specs: string;
  moq?: string;
  sample_policy?: string;
  lead_time?: string;
  payment_terms?: string;
  signature: string;
  default_daily_cap: number;
  email_dry_run_env?: boolean;
}

export const fetchSenderProfile = () => reqJson<SenderProfileData>("/api/outreach/sender");
export const updateSenderProfile = (payload: Partial<SenderProfileData>, passcode: string) =>
  reqJson<{ status: string }>("/api/outreach/sender", {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });

export const fetchCampaignSequences = (
  campaignId: number,
  params: { page?: number; limit?: number; search?: string; status?: string } = {}
) => {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.status?.trim()) qs.set("status", params.status.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return reqJson<{
    campaign_id: number;
    campaign_name: string;
    items: OutreachSequence[];
    total: number;
    page: number;
    limit: number;
    pages: number;
  }>(`/api/outreach/campaigns/${campaignId}/sequences${suffix}`);
};

export const deleteCampaignApi = (campaignId: number, passcode: string) =>
  reqJson<{ deleted: number }>(`/api/outreach/campaigns/${campaignId}`, {
    method: "DELETE",
    headers: { "X-Demo-Passcode": passcode },
  });

export const pauseCampaignApi = (campaignId: number, passcode: string) =>
  reqJson<{ campaign_id: number; status: string }>(`/api/outreach/campaigns/${campaignId}/pause`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });

export const resumeCampaignApi = (campaignId: number, passcode: string) =>
  reqJson<{ campaign_id: number; status: string }>(`/api/outreach/campaigns/${campaignId}/resume`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });

export const updateDraftMessageApi = (
  messageId: number,
  subject: string,
  bodyText: string,
  passcode: string
) =>
  reqJson<{ message_id: number; subject: string; lint_warnings: string[]; quality?: DraftQualityScore }>(
    `/api/outreach/messages/${messageId}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
      body: JSON.stringify({ subject, body_text: bodyText }),
    }
  );

export const regenerateDraftMessageApi = (
  messageId: number,
  payload: { mode: string; angle?: string; target_language?: string; apply?: boolean },
  passcode: string
) =>
  reqJson<{
    subject?: string;
    body_text?: string;
    subjects?: string[];
    model_used: string;
    lint_warnings?: string[];
    quality?: DraftQualityScore;
  }>(`/api/outreach/messages/${messageId}/regenerate`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });

export const fetchWhatsappDraftApi = (buyerId: number, productName = "Caustic Soda Flakes (NaOH 99%)") =>
  reqJson<{ whatsapp_number: string; message: string; wa_url: string }>(
    `/api/outreach/buyers/${buyerId}/whatsapp-draft`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_name: productName }),
    }
  );

export interface QuickEmailDraftResponse {
  buyer_id: number;
  company_name: string;
  country: string;
  to_email: string;
  subject: string;
  body_text: string;
  mailto_url: string;
  model_used: string;
  product_form_cue: string;
  quality: DraftQualityScore;
}

export const fetchQuickEmailDraftApi = (
  buyerId: number,
  payload: {
    product_name?: string;
    hs_code?: string;
    touch_number?: number;
    angle?: "standard" | "shorter" | "direct" | "sample";
    use_llm?: boolean;
  } = {}
) =>
  reqJson<QuickEmailDraftResponse>(`/api/outreach/buyers/${buyerId}/quick-draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

export interface EmailProviderStatus {
  brevo_configured: boolean;
  brevo_key_present: boolean;
  sender_email: string;
  sender_name: string;
  email_dry_run_env: boolean;
  passcode_required: boolean;
  passcode_configured: boolean;
}

export const fetchEmailProviderStatus = () =>
  reqJson<EmailProviderStatus>("/api/outreach/provider-status", undefined, 15_000);

export const sendSingleBuyerEmailApi = (
  buyerId: number,
  payload: { to_email?: string; subject: string; body_text: string; dry_run: boolean },
  passcode: string
) =>
  reqJson<{
    ok: boolean;
    provider: string;
    dry_run: boolean;
    message_id: string;
    to_email: string;
    company_name: string;
  }>(`/api/outreach/buyers/${buyerId}/send-now`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });

export const bulkSendBuyersEmailApi = (
  payload: {
    buyer_ids: number[];
    product_name?: string;
    hs_code?: string;
    angle?: "standard" | "shorter" | "direct";
    dry_run: boolean;
  },
  passcode: string
) =>
  reqJson<{
    total: number;
    sent: number;
    skipped_no_email: number;
    skipped_suppressed: number;
    failed: number;
    dry_run: boolean;
    provider: string;
    results: { buyer_id: number; company: string; email?: string; status: string; error?: string }[];
  }>("/api/outreach/buyers/bulk-send", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });

export const sendDraftMessageNowApi = (
  messageId: number,
  dryRun: boolean,
  passcode: string
) =>
  reqJson<{
    ok: boolean;
    provider: string;
    dry_run: boolean;
    message_id: string;
    to_email: string;
    touch_number: number;
  }>(`/api/outreach/messages/${messageId}/send-now`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ dry_run: dryRun }),
  });

export const sendBrevoTestEmailApi = (
  payload: { to_email: string; subject?: string; body_text?: string; dry_run: boolean },
  passcode: string
) =>
  reqJson<{
    ok: boolean;
    provider: string;
    dry_run: boolean;
    message_id: string;
    to_email: string;
    sender_email: string;
  }>("/api/outreach/test-send", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });

export const cleanupNoisyBuyersApi = (apply: boolean, passcode: string) =>
  reqJson<{
    applied: boolean;
    deleted_count: number;
    renamed_count: number;
    notes_deduped_count?: number;
    contact_pages_cleaned: number;
    preview: { id: number; company_name: string; country: string; reason: string }[];
    rename_preview?: { id: number; from: string; to: string }[];
  }>(`/api/buyers/cleanup?apply=${apply ? "true" : "false"}`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });

export type RescrapeScope =
  | "issues"
  | "unreachable"
  | "bot_protected"
  | "missing_contacts"
  | "selected";

export interface RescrapeSummary {
  total: number;
  fixed: number;
  new_emails: number;
  new_phones: number;
  still_failing: number;
  sheets_updated: number;
  elapsed_sec: number;
}

export interface RescrapeEvent {
  type: "start" | "log" | "item" | "done";
  level?: "info" | "ok" | "warn" | "error" | "dim";
  line?: string;
  total?: number;
  done?: number;
  buyer_id?: number;
  fixed?: boolean;
  summary?: RescrapeSummary;
}

export const organizeSheetBuyersApi = (passcode: string) =>
  reqJson<{
    verified_count: number;
    manual_count: number;
    moved_to_manual: number;
    moved_to_verified: number;
    sheet_url?: string;
    skipped?: string;
  }>("/api/buyers/sheets/organize", {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });

export async function streamRescrapeIssues(
  payload: {
    scope: RescrapeScope;
    buyer_ids?: number[];
    hs_code?: string;
    sync_sheets: boolean;
    move_issues_to_tab?: boolean;
    allow_playwright?: boolean;
    verify_mx: boolean;
    check_robots: boolean;
    max_items?: number;
  },
  passcode: string,
  onEvent: (evt: RescrapeEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`${BACKEND_BASE_URL}/api/buyers/rescrape-issues`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Demo-Passcode": passcode,
    },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string; message?: string };
      msg = body.detail || body.message || msg;
    } catch {
      // keep fallback
    }
    throw new Error(msg);
  }
  const reader = resp.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() ?? "";
    for (const raw of lines) {
      const trimmed = raw.trim();
      if (!trimmed) continue;
      try {
        onEvent(JSON.parse(trimmed) as RescrapeEvent);
      } catch {
        onEvent({ type: "log", level: "dim", line: trimmed });
      }
    }
  }
  if (buf.trim()) {
    try {
      onEvent(JSON.parse(buf.trim()) as RescrapeEvent);
    } catch {
      // ignore trailing noise
    }
  }
  invalidateV2Cache("/api/buyers");
}
