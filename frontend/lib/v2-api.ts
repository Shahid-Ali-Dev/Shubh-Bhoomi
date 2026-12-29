// frontend/lib/v2-api.ts
import { BACKEND_BASE_URL } from "./api";

async function reqJson<T>(path: string, init?: RequestInit): Promise<T> {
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
  return (await resp.json()) as T;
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
  human_label: string | null;
  outreach_status: string;
  verification_source_url: string;
  verified_at: string;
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
}

export function fetchDbBuyers(params: Record<string, string | number | boolean | undefined>) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
  });
  return reqJson<PaginatedBuyers>(`/api/buyers?${qs.toString()}`);
}

export function fetchBuyerStats(hsCode = "") {
  return reqJson<BuyerStats>(`/api/buyers/stats${hsCode ? `?hs_code=${encodeURIComponent(hsCode)}` : ""}`);
}

export function fetchBuyerDetail(buyerId: number) {
  return reqJson<DbBuyerItem>(`/api/buyers/${buyerId}`);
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

export const fetchMarketTimeseries = (hsCode = "281511") =>
  reqJson<MarketTimeseriesResponse>(`/api/markets/timeseries?hs_code=${encodeURIComponent(hsCode)}`);

export const fetchMarketForecast = (hsCode = "281511") =>
  reqJson<MarketForecastResponse>(`/api/markets/forecast?hs_code=${encodeURIComponent(hsCode)}`);

export const triggerMarketBackfill = (passcode: string, hsCode = "281511") =>
  reqJson<Record<string, unknown>>("/api/markets/backfill", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ hs_code: hsCode, top_n_countries: 5 }),
  });

// ML Studio
export interface MlStatusResponse {
  total_buyers: number;
  human_labeled_count: number;
  ml_scored_count: number;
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

export const fetchMlStatus = () => reqJson<MlStatusResponse>("/api/ml/status");
export const fetchMlClusters = (hsCode = "") =>
  reqJson<ClustersResponse>(`/api/ml/clusters${hsCode ? `?hs_code=${encodeURIComponent(hsCode)}` : ""}`);
export const triggerMlTrain = (passcode: string) =>
  reqJson<Record<string, unknown>>("/api/ml/train", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ score_after_train: true }),
  });

// Outreach & Inbox
export interface OutreachCampaign {
  id: number;
  name: string;
  hs_code: string;
  product_name: string;
  max_touches: number;
  min_business_days: number;
  max_business_days: number;
  daily_send_cap: number;
  dry_run: boolean;
  status: string;
  analytics: {
    total_sequences: number;
    emails_sent: number;
    replied_sequences: number;
    completed_no_reply: number;
    bounced_sequences: number;
    unsubscribed_sequences: number;
    reply_rate_pct: number;
    by_status: Record<string, number>;
  };
}

export interface OutreachSequence {
  id: number;
  campaign_id: number;
  buyer_id: number;
  company_name: string;
  country: string;
  recipient_email: string;
  status: string;
  current_touch: number;
  max_touches: number;
  next_send_at: string | null;
  last_sent_at: string | null;
  replied_at: string | null;
  stop_reason: string;
  messages?: {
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
    replied_at: string | null;
  }[];
  events?: {
    id: number;
    event_type: string;
    touch_number: number;
    detail: string;
    created_at: string | null;
  }[];
}

export const fetchCampaigns = () => reqJson<{ items: OutreachCampaign[] }>("/api/outreach/campaigns");
export const createCampaign = (payload: Record<string, unknown>, passcode: string) =>
  reqJson<{ id: number; name: string }>("/api/outreach/campaigns", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify(payload),
  });
export const enrollCampaign = (campaignId: number, passcode: string, useLlm = true) =>
  reqJson<{ enrolled: number; skipped: { buyer_id: number; reason: string }[] }>(
    `/api/outreach/campaigns/${campaignId}/enroll`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
      body: JSON.stringify({ auto_select_limit: 25, use_llm: useLlm }),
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
    headers: { "X-Demo-Passcode": passcode },
  });
export const fetchInboxThreads = (filterStatus = "") =>
  reqJson<{ items: OutreachSequence[] }>(
    `/api/outreach/inbox${filterStatus ? `?filter_status=${encodeURIComponent(filterStatus)}` : ""}`
  );
export const simulateDemoReply = (sequenceId: number, bodyText: string, passcode: string) =>
  reqJson<{ status: string; opt_out_detected: boolean }>("/api/outreach/demo/simulate-reply", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
    body: JSON.stringify({ sequence_id: sequenceId, body_text: bodyText }),
  });
export const fetchSuppression = () =>
  reqJson<{ items: { id: number; value: string; reason: string; created_at: string | null }[] }>("/api/outreach/suppression");

export interface SenderProfileData {
  company_name: string;
  sender_name: string;
  sender_email: string;
  reply_to_email: string;
  physical_address: string;
  ports_of_loading: string;
  certifications: string;
  packaging_specs: string;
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

export const fetchCampaignSequences = (campaignId: number) =>
  reqJson<{ campaign_id: number; campaign_name: string; items: OutreachSequence[] }>(
    `/api/outreach/campaigns/${campaignId}/sequences`
  );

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
  reqJson<{ message_id: number; subject: string; lint_warnings: string[] }>(
    `/api/outreach/messages/${messageId}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Demo-Passcode": passcode },
      body: JSON.stringify({ subject, body_text: bodyText }),
    }
  );

export const cleanupNoisyBuyersApi = (apply: boolean, passcode: string) =>
  reqJson<{
    applied: boolean;
    deleted_count: number;
    renamed_count: number;
    contact_pages_cleaned: number;
    preview: { id: number; company_name: string; country: string; reason: string }[];
  }>(`/api/buyers/cleanup?apply=${apply ? "true" : "false"}`, {
    method: "POST",
    headers: { "X-Demo-Passcode": passcode },
  });
