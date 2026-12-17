# backend/app/routers/snapshot.py
from fastapi import APIRouter, HTTPException, Query

from app.config import DEFAULT_FOCUS_ORDER, HS_PRESETS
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
def get_snapshot(fresh: bool = Query(default=False, description="Bypass 15s in-memory Sheet read cache")):
    if not is_sheets_configured():
        raise HTTPException(
            status_code=503,
            detail="Google Sheets credentials or GOOGLE_SHEET_ID are not configured on the backend.",
        )
    try:
        return read_snapshot_from_sheets(force_fresh=fresh)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to read Google Sheet: {e}")