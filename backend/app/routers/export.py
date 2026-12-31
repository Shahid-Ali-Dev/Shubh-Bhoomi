# backend/app/routers/export.py
import csv
import io
import os

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import EXCEL_FILE
from app.db.models import Buyer
from app.db.repository import build_db_snapshot_payload
from app.db.session import get_db
from app.services.excel import build_excel_bytes, build_insights_df
from app.services.sheets import is_sheets_configured, read_snapshot_from_sheets

router = APIRouter(prefix="/api/export", tags=["Export"])


@router.get("/csv")
def stream_buyers_csv(
    hs_code: str = Query(default=""),
    country: str = Query(default=""),
    mx_valid: bool | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Streams unlimited buyers from Postgres/SQLite as CSV with low memory overhead."""
    stmt = select(Buyer).order_by(desc(Buyer.fit_score_rule), desc(Buyer.id))
    if hs_code:
        stmt = stmt.where(Buyer.hs_code == hs_code)
    if country:
        stmt = stmt.where(Buyer.country == country)
    if mx_valid is not None:
        stmt = stmt.where(Buyer.primary_email_mx_valid == mx_valid)

    rows = db.scalars(stmt).all()

    def _gen():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "ID", "HS Code", "Company Name", "Country", "Industry Sector",
            "Website", "Website Status", "Primary Email", "MX Valid",
            "Phone", "WhatsApp", "Contact Page", "Fit Score",
            "ML Prob", "ML Tier", "GLEIF LEI", "Human Label",
            "Outreach Status", "Notes", "Verification Source", "Last Verified",
        ])
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)
        for b in rows:
            writer.writerow([
                b.id, b.hs_code, b.company_name, b.country, b.industry_sector,
                b.website_url, b.website_status, b.primary_email, b.primary_email_mx_valid,
                b.primary_phone.replace("\n", " / "), b.primary_whatsapp, b.contact_page_url,
                b.fit_score_rule, b.ml_fit_prob, b.ml_tier, b.gleif_lei, b.human_label,
                b.outreach_status, b.buyer_fit_notes, b.verification_source_url, b.last_verified_at,
            ])
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    return StreamingResponse(
        _gen(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="shubh_bhoomi_buyers.csv"'},
    )


@router.get("/xlsx")
def download_excel_workbook(
    hs_code: str = Query(default=""),
    db: Session = Depends(get_db),
):
    # Prefer DB snapshot (supports 1,000+ rows, strictly scoped per HS), fallback to Sheets, then local Excel file
    req_hs = hs_code.strip()
    snap = None
    try:
        snap = build_db_snapshot_payload(db, hs_code=req_hs, buyer_limit=1000)
    except Exception:
        snap = None

    if snap is None and is_sheets_configured():
        try:
            snap = read_snapshot_from_sheets(force_fresh=False, hs_code=req_hs)
        except Exception:
            snap = None

    if snap is not None:
        active_hs = str(snap.get("hs_code") or req_hs or "281511")
        df_markets = pd.DataFrame([
            {
                "Country": m["country"],
                "Total Import Value (USD)": m["import_value_usd"],
                "Top 3 Supplying Countries": m["top_suppliers_text"],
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
                "HS Code": s.get("hs_code") or active_hs,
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
        fname = f"shubh_bhoomi_hs{active_hs}_trade_intel.xlsx"
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    if os.path.exists(EXCEL_FILE):
        return FileResponse(
            EXCEL_FILE,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename="shubh_bhoomi_trade_intel.xlsx",
        )

    raise HTTPException(status_code=404, detail="No workbook available yet. Run an update first.")
