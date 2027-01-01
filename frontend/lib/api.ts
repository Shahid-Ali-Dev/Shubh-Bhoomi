// frontend/lib/api.ts
import type {
  ChatApiResponse,
  HealthResponse,
  JobStatusResponse,
  PresetsResponse,
  ProductSummary,
  RefreshInsightsResponse,
  SnapshotResponse,
  UpdateRequestPayload,
} from "./types";

const PASSCODE_STORAGE_KEY = "sb_demo_passcode";

export function getStoredPasscode(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(PASSCODE_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredPasscode(value: string): void {
  if (typeof window === "undefined") return;
  try {
    if (value) window.sessionStorage.setItem(PASSCODE_STORAGE_KEY, value);
    else window.sessionStorage.removeItem(PASSCODE_STORAGE_KEY);
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

export const BACKEND_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export const DEFAULT_PRESETS: PresetsResponse = {
  presets: [
    {
      hs_code: "281511",
      label: "Caustic Soda Flakes",
      product_name: "Solid Caustic Soda (Sodium Hydroxide Flakes/Pearls)",
    },
    {
      hs_code: "2840",
      label: "Borax / Borates",
      product_name: "Borax (Disodium Tetraborate & Related Borates)",
    },
    {
      hs_code: "130120",
      label: "Gum Arabic / Powder",
      product_name: "Gum Arabic / Gum Acacia Powder",
    },
  ],
  focus_countries: ["Nigeria", "Tanzania", "South Africa", "Kenya", "Egypt"],
  selection_modes: [
    { id: "focus_markets", label: "Shubh Bhoomi Focus Markets (Africa)" },
    { id: "global_top_n", label: "Global Top N Importers (UN Comtrade)" },
  ],
};

async function parseErrorDetail(resp: Response, fallback: string): Promise<string> {
  try {
    const json = (await resp.json()) as { detail?: string; error?: string };
    return json.detail || json.error || fallback;
  } catch {
    return `${fallback} (HTTP ${resp.status})`;
  }
}

export async function fetchSnapshot(
  fresh = false,
  hsCode = ""
): Promise<SnapshotResponse> {
  const qs = new URLSearchParams();
  if (fresh) qs.set("fresh", "1");
  if (hsCode.trim()) qs.set("hs_code", hsCode.trim());
  const url = qs.toString() ? `/api/snapshot?${qs.toString()}` : "/api/snapshot";
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp, "Unable to load saved Google Sheet snapshot"));
  }
  return (await resp.json()) as SnapshotResponse;
}

export async function fetchProducts(): Promise<ProductSummary[]> {
  try {
    const resp = await fetch(`${BACKEND_BASE_URL}/api/products`, { cache: "no-store" });
    if (!resp.ok) return [];
    const data = (await resp.json()) as { items?: ProductSummary[] };
    return Array.isArray(data.items) ? data.items : [];
  } catch {
    return [];
  }
}

export async function fetchPresets(): Promise<PresetsResponse> {
  try {
    const resp = await fetch(`${BACKEND_BASE_URL}/api/presets`, { cache: "no-store" });
    if (!resp.ok) return DEFAULT_PRESETS;
    return (await resp.json()) as PresetsResponse;
  } catch {
    return DEFAULT_PRESETS;
  }
}

export async function pingBackendHealth(timeoutMs = 75000): Promise<HealthResponse | null> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const resp = await fetch(`${BACKEND_BASE_URL}/api/health`, {
      cache: "no-store",
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!resp.ok) return null;
    return (await resp.json()) as HealthResponse;
  } catch {
    return null;
  }
}

export async function refreshAiInsights(
  passcode: string,
  focusPrompt = "",
  hsCode = ""
): Promise<RefreshInsightsResponse> {
  const resp = await fetch(`${BACKEND_BASE_URL}/api/insights/refresh`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Demo-Passcode": passcode,
    },
    body: JSON.stringify({ hs_code: hsCode, focus_prompt: focusPrompt }),
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp, "Could not regenerate AI recommendations"));
  }
  return (await resp.json()) as RefreshInsightsResponse;
}

export async function sendAiChatMessage(payload: {
  message: string;
  hs_code?: string;
  history: { role: "user" | "assistant"; content: string }[];
  snapshot_context?: SnapshotResponse | null;
}): Promise<ChatApiResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 65000);
  try {
    const resp = await fetch(`${BACKEND_BASE_URL}/api/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, "AI Copilot request failed"));
    }
    return (await resp.json()) as ChatApiResponse;
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("Bhoomi AI timed out after 65s — please try again (LLM provider may be busy).");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function startResearchJob(
  payload: UpdateRequestPayload,
  passcode: string
): Promise<JobStatusResponse> {
  const resp = await fetch(`${BACKEND_BASE_URL}/api/jobs/run`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Demo-Passcode": passcode,
    },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp, "Could not start research job"));
  }
  return (await resp.json()) as JobStatusResponse;
}

export async function fetchJobStatus(jobId: string): Promise<JobStatusResponse> {
  const resp = await fetch(`${BACKEND_BASE_URL}/api/jobs/${encodeURIComponent(jobId)}`, {
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp, "Failed to poll job status"));
  }
  return (await resp.json()) as JobStatusResponse;
}

export async function downloadExcelFile(hsCode = ""): Promise<void> {
  const qs = hsCode.trim() ? `?hs_code=${encodeURIComponent(hsCode.trim())}` : "";
  const resp = await fetch(`${BACKEND_BASE_URL}/api/export/xlsx${qs}`, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp, "Excel export failed"));
  }
  const blob = await resp.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = hsCode.trim()
    ? `shubh_bhoomi_hs${hsCode.trim()}_trade_intel.xlsx`
    : "shubh_bhoomi_trade_intel.xlsx";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function formatUsdCompact(value: number): string {
  if (!value) return "$0";
  if (value >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(1)}K`;
  return `$${value.toLocaleString("en-US")}`;
}

export function formatUsdFull(value: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value || 0);
}