# backend/app/schemas.py
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ==========================================
# LLM STRUCTURED OUTPUT SCHEMAS
# ==========================================
class BuyerRecord(BaseModel):
    company_name: str = Field(
        description="Official registered name of the bulk B2B importing/buying company operating inside the target country."
    )
    country: str = Field(description="Target country where this buyer operates.")
    industry_sector: str = Field(
        description="Specific manufacturing, edible oil, soap/detergent, water treatment, mining, or bulk chemical distribution sector."
    )
    website: str = Field(
        description="Official corporate website URL starting with https:// or http:// (empty string if not confirmed)."
    )
    contact_role_or_email: str = Field(
        description="Public email or phone number found in the snippet, or empty string if absent."
    )
    verification_source: str = Field(
        description="Exact https:// URL copied verbatim from the provided search results."
    )


class BuyerList(BaseModel):
    buyers: List[BuyerRecord]


class AIInsightsPayload(BaseModel):
    executive_summary: str = Field(
        description="2-3 sentence executive summary grounded strictly in the provided trade totals, supplier shares, and buyer results."
    )
    top_priority_market: str = Field(
        description="Single recommended lead export market name followed by a short 1-sentence reason."
    )
    outreach_priority: List[str] = Field(
        description="3-5 prioritized buyer names from the dataset with a concise 1-line outreach hook each (mention COA/SDS, WhatsApp, or dual-product overlap when present)."
    )
    risks_and_gaps: List[str] = Field(
        description="2-4 concrete risks, pricing competitors, or contact verification gaps observed in the dataset."
    )
    thirty_day_plan: List[str] = Field(
        description="3 short milestones (Week 1-2, Week 3, Week 4) to validate export orders in 30 days."
    )


# ==========================================
# API REQUEST / RESPONSE SCHEMAS
# ==========================================
class UpdateRequest(BaseModel):
    hs_code: str = Field(default="281511", description="4-to-6 digit HS code (e.g., 281511, 2840, 130120).")
    product_name: str = Field(default="", description="Optional custom commodity name when using a non-preset HS code.")
    sector_terms: str = Field(
        default="",
        max_length=300,
        description="Optional comma/space-separated target end-use industries for custom HS codes.",
    )
    custom_sheet_id: str = Field(
        default="",
        max_length=240,
        description="Optional standalone Google Sheet URL/ID override for this HS code (defaults to master Sheet multi-tab mode).",
    )
    period: str = Field(default="2024", pattern=r"^\d{4}$")
    periods: Optional[List[str]] = Field(
        default=None,
        description="Optional list of 4-digit years for multi-year UN Comtrade time-series ingestion (e.g., ['2021','2022','2023','2024']).",
    )
    selection_mode: Literal["focus_markets", "global_top_n"] = "focus_markets"
    top_n_countries: int = Field(default=3, ge=1, le=30)
    buyers_per_country: int = Field(default=3, ge=1, le=200)
    max_total_buyers: Optional[int] = Field(default=None, ge=1, le=1000)
    refresh_markets: bool = False
    refresh_buyers: bool = True
    verify_mx: bool = True
    verify_gleif: bool = False
    use_playwright: bool = False
    check_robots: bool = True
    generate_insights: bool = True
    sync_sheets: bool = True

    @field_validator("hs_code")
    @classmethod
    def validate_hs_code(cls, v: str) -> str:
        code = v.strip()
        if not code.isdigit() or not (4 <= len(code) <= 6):
            raise ValueError("hs_code must be a 4-to-6 digit numeric string (e.g., 281511 or 2840).")
        return code


class BuyerLabelRequest(BaseModel):
    label: Optional[Literal["qualified", "disqualified", "duplicate"]] = None
    note: str = Field(default="", max_length=400)


class ProductUpdateRequest(BaseModel):
    product_name: Optional[str] = Field(default=None, max_length=300)
    sector_terms: Optional[str] = Field(default=None, max_length=300)
    google_sheet_id: Optional[str] = Field(default=None, max_length=240)


class JobStatus(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    step: str
    progress_pct: int = Field(ge=0, le=100)
    started_at: str
    finished_at: Optional[str] = None
    runtime_sec: Optional[float] = None
    logs: List[str] = Field(default_factory=list)
    summary: Optional[Dict] = None
    error: Optional[str] = None


class RefreshInsightsRequest(BaseModel):
    hs_code: str = Field(
        default="",
        description="Optional HS code to regenerate insights for (strictly isolated per chemical).",
    )
    focus_prompt: str = Field(
        default="",
        max_length=300,
        description="Optional strategic focus or angle for regenerating AI recommendations.",
    )


class ChatMessageInput(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    hs_code: str = Field(default="", description="Optional active HS code for isolated Bhoomi AI context.")
    history: List[ChatMessageInput] = Field(default_factory=list, max_length=20)
    snapshot_context: Optional[Dict[str, Any]] = None


class AgentStepTrace(BaseModel):
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    summary: str
    ok: bool = True


class ChatResponse(BaseModel):
    reply: str
    model_used: str
    tool_steps: List[AgentStepTrace] = Field(default_factory=list)
    sources_used: List[str] = Field(default_factory=list)