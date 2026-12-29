# backend/app/routers/snapshot.py
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import DEFAULT_FOCUS_ORDER, HS_PRESETS
from app.db.repository import build_db_snapshot_payload
from app.db.session import get_db
from app.services.sheets import is_sheets_configured, read_snapshot_from_sheets

router = APIRouter(prefix="/api", tags=["Snapshot"])


@router.get("/presets")
def get_presets():
    return {
        "presets": [
            {
                "hs_code": p["hs_code"],
                "label": p["label"],
                "product_name": p["product_name"],
            }
            for p in HS_PRESETS.values()
        ],
        "focus_countries": DEFAULT_FOCUS_ORDER,
        "selection_modes": [
            {"id": "focus_markets", "label": "Shubh Bhoomi Focus Markets (Africa)"},
            {"id": "global_top_n", "label": "Global Top N Importers (UN Comtrade)"},
        ],
    }


@router.get("/snapshot")
def get_snapshot(
    fresh: bool = Query(default=False, description="Bypass 15s in-memory Sheet read cache"),
    hs_code: str = Query(default="", description="Optional HS code filter when reading from DB"),
    prefer_sheets: bool = Query(default=False, description="Force Google Sheets read instead of DB"),
    db: Session = Depends(get_db),
):
    # DB-first (fast, survives 1,000-100,000+ leads); seamlessly falls back to Google Sheets if DB empty
    if not prefer_sheets:
        try:
            db_snap = build_db_snapshot_payload(db, hs_code=hs_code)
            if db_snap is not None:
                return db_snap
        except Exception as exc:
            print(f"[WARN] DB snapshot failed, trying Sheets fallback: {exc}")

    if not is_sheets_configured():
        raise HTTPException(
            status_code=503,
            detail="No data in database yet and Google Sheets credentials are not configured.",
        )
    try:
        return read_snapshot_from_sheets(force_fresh=fresh)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to read Google Sheet: {e}")
