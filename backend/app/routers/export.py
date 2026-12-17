# backend/app/routers/export.py
import os

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from app.config import EXCEL_FILE
from app.services.excel import build_excel_bytes, build_insights_df
from app.services.sheets import is_sheets_configured, read_snapshot_from_sheets

router = APIRouter(prefix="/api/export", tags=["Export"])


@router.get("/xlsx")
def download_excel_workbook():
    # Stream live workbook directly from Google Sheets snapshot (survives Render ephemeral disk resets)
    if is_sheets_configured():
        try:
            snap = read_snapshot_from_sheets(force_fresh=False)
            df_markets = pd.DataFrame([
                {
                    "Country": m["country"],
                    "2024 Total Import Value (USD)": m["import_value_usd"],
                    "Top 3 Supplying Countries (UN Comtrade 2024)": m["top_suppliers_text"],
                    "Key End-Use Industries": m["end_use"],
                    "Why Strong Market for Shubh Bhoomi": m["market_fit"],
                    "Primary API Endpoint": m["api_endpoint_url"],
                }
                for m in snap.get("markets", [])
            ])
            df_buyers = pd.DataFrame([
                {
                    "Company Name": b["company_name"],
                    "Country": b["country"],
                    "Industry Sector": b["industry_sector"],
                    "Official Website": b["website_url"],
                    "Website Status": b["website_status"],
                    "Email": b["email"],
                    "Phone": b["phone"],
                    "WhatsApp": b["whatsapp_label"].removeprefix("WA · ").strip(),
                    "Contact Page": b["contact_page_url"],
                    "Buyer Fit / Notes": b["buyer_fit_notes"],
                    "Verification Source": b["verification_source_url"],
                    "Verified At": b["verified_at"],
                }
                for b in snap.get("buyers", [])
            ])
            df_sources = pd.DataFrame([
                {
                    "Dataset": s["dataset"],
                    "Source": s["source"],
                    "URL": s["url"],
                    "Notes": s["notes"],
                }
                for s in snap.get("sources", [])
            ])
            df_insights = build_insights_df(snap.get("insights"))
            df_history = pd.DataFrame(snap.get("history", []))

            content = build_excel_bytes(df_markets, df_buyers, df_sources, df_insights, df_history)
            return Response(
                content=content,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": 'attachment; filename="shubh_bhoomi_trade_intel.xlsx"'},
            )
        except Exception as e:
            if not os.path.exists(EXCEL_FILE):
                raise HTTPException(status_code=502, detail=f"Failed to export Excel workbook: {e}")

    if os.path.exists(EXCEL_FILE):
        return FileResponse(
            EXCEL_FILE,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename="shubh_bhoomi_trade_intel.xlsx",
        )

    raise HTTPException(status_code=404, detail="No workbook available yet. Run an update first.")