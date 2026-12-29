# backend/app/routers/ai.py
from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, Header, HTTPException

from app.config import GEMINI_API_KEY, GROQ_API_KEY
from app.schemas import (
    AgentStepTrace,
    ChatRequest,
    ChatResponse,
    RefreshInsightsRequest,
)
from app.services.agent import run_agent_chat
from app.services.excel import build_insights_df
from app.services.llm import create_gemini_client, generate_ai_insights_with_fallback
from app.services.sheets import (
    is_sheets_configured,
    read_snapshot_from_sheets,
    update_insights_tab_in_sheets,
)
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api", tags=["AI Copilot"])


def _ensure_llm_configured() -> None:
    if not GEMINI_API_KEY and not GROQ_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Neither GEMINI_API_KEY nor GROQ_API_KEY is configured on the backend.",
        )


def _snapshot_to_dataframes(snapshot: dict) -> tuple[str, str, pd.DataFrame, pd.DataFrame]:
    active_product = str(snapshot.get("active_product") or "HS 281511 — Solid Caustic Soda Flakes")
    hs_code = "281511"
    product_name = active_product
    if active_product.upper().startswith("HS "):
        parts = active_product[3:].split("—", 1)
        cand_code = parts[0].strip().split()[0] if parts[0].strip() else ""
        if cand_code.isdigit():
            hs_code = cand_code
        if len(parts) > 1 and parts[1].strip():
            product_name = parts[1].strip()

    market_rows = [
        {
            "Country": m.get("country", ""),
            "2024 Total Import Value (USD)": m.get("import_value_usd", 0),
            "Top 3 Supplying Countries (UN Comtrade 2024)": m.get("top_suppliers_text", ""),
            "Key End-Use Industries": m.get("end_use", ""),
            "Why Strong Market for Shubh Bhoomi": m.get("market_fit", ""),
        }
        for m in snapshot.get("markets", [])
    ]
    buyer_rows = [
        {
            "Company Name": b.get("company_name", ""),
            "Country": b.get("country", ""),
            "Industry Sector": b.get("industry_sector", ""),
            "Website Status": b.get("website_status", ""),
            "Email": b.get("email", ""),
            "Phone": b.get("phone", ""),
            "WhatsApp": b.get("whatsapp_label", "") or b.get("whatsapp_url", ""),
            "Buyer Fit / Notes": b.get("buyer_fit_notes", ""),
        }
        for b in snapshot.get("buyers", [])
    ]
    return hs_code, product_name, pd.DataFrame(market_rows), pd.DataFrame(buyer_rows)


@router.post("/insights/refresh")
def refresh_ai_insights(
    req: RefreshInsightsRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
):
    verify_demo_passcode(x_demo_passcode)
    _ensure_llm_configured()

    if not is_sheets_configured():
        raise HTTPException(
            status_code=503,
            detail="Google Sheets credentials or GOOGLE_SHEET_ID are not configured on the backend.",
        )

    try:
        snapshot = read_snapshot_from_sheets(force_fresh=True)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to read Google Sheet: {e}")

    if not snapshot.get("markets") and not snapshot.get("buyers"):
        raise HTTPException(
            status_code=400,
            detail="No market or buyer data found in Google Sheets. Run a research update first.",
        )

    hs_code, product_name, df_markets, df_buyers = _snapshot_to_dataframes(snapshot)
    gemini_client = create_gemini_client()
    try:
        payload, model_used = generate_ai_insights_with_fallback(
            gemini_client=gemini_client,
            hs_code=hs_code,
            product_name=product_name,
            df_markets=df_markets,
            df_buyers=df_buyers,
            focus_prompt=req.focus_prompt,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"AI generation failed: {e}")
    finally:
        if gemini_client is not None:
            gemini_client.close()

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    insights_dict = payload.model_dump()
    insights_dict["hs_code"] = hs_code
    insights_dict["product_name"] = product_name
    insights_dict["generated_at"] = generated_at

    df_insights = build_insights_df(insights_dict)
    synced_to_sheet = False
    try:
        update_insights_tab_in_sheets(df_insights)
        synced_to_sheet = True
    except Exception as e:
        print(f"[WARN] Insights generated but Sheet sync failed: {e}")

    return {
        "insights": {
            "meta": f"HS {hs_code} — {product_name} | Updated: {generated_at}",
            "executive_summary": payload.executive_summary,
            "top_priority_market": payload.top_priority_market,
            "outreach_priority": payload.outreach_priority,
            "risks_and_gaps": payload.risks_and_gaps,
            "thirty_day_plan": payload.thirty_day_plan,
        },
        "model_used": model_used,
        "synced_to_sheet": synced_to_sheet,
    }


@router.post("/chat", response_model=ChatResponse)
def chat_with_ai_agent(req: ChatRequest):
    _ensure_llm_configured()

    snapshot = None
    try:
        from app.db.repository import build_db_snapshot_payload
        from app.db.session import SessionLocal
        with SessionLocal() as db:
            snapshot = build_db_snapshot_payload(db, buyer_limit=300)
    except Exception:
        snapshot = None

    if snapshot is None and is_sheets_configured():
        try:
            snapshot = read_snapshot_from_sheets(force_fresh=False)
        except Exception:
            snapshot = None

    if snapshot is None:
        snapshot = req.snapshot_context or {}

    if not snapshot:
        raise HTTPException(
            status_code=400,
            detail="No active research snapshot available for AI context.",
        )

    history_dicts = [{"role": m.role, "content": m.content} for m in req.history]
    try:
        reply, model_used, tool_steps, sources_used = run_agent_chat(
            message=req.message,
            history=history_dicts,
            snapshot=snapshot,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"AI Copilot error: {e}")

    return ChatResponse(
        reply=reply,
        model_used=model_used,
        tool_steps=[AgentStepTrace(**step) for step in tool_steps],
        sources_used=sources_used,
    )
