# backend/app/routers/snapshot.py
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import DEFAULT_FOCUS_ORDER, HS_PRESETS
from app.db.models import HsProduct
from app.db.repository import (
    build_db_snapshot_payload,
    list_products_summary,
    upsert_hs_product,
)
from app.db.session import get_db
from app.schemas import ProductUpdateRequest
from app.services.sheets import is_sheets_configured, read_snapshot_from_sheets
from app.utils import extract_sheet_id, verify_demo_passcode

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


@router.get("/products")
def get_products(db: Session = Depends(get_db)):
    """Lists all built-in + custom researched HS codes with live DB counts & Sheet URLs."""
    return {"items": list_products_summary(db)}


@router.put("/products/{hs_code}")
def update_product(
    hs_code: str,
    req: ProductUpdateRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    code = hs_code.strip()
    if not code.isdigit() or not (4 <= len(code) <= 6):
        raise HTTPException(status_code=400, detail="hs_code must be a 4-to-6 digit numeric string.")

    obj = db.get(HsProduct, code)
    if obj is None:
        obj = upsert_hs_product(
            db,
            hs_code=code,
            product_name=req.product_name or "",
            sector_terms=req.sector_terms or "",
            google_sheet_id=req.google_sheet_id,
        )
    else:
        if req.product_name is not None and req.product_name.strip():
            obj.product_name = req.product_name.strip()
        if req.sector_terms is not None:
            obj.sector_terms = req.sector_terms.strip()
        if req.google_sheet_id is not None:
            obj.google_sheet_id = extract_sheet_id(req.google_sheet_id) or None
        db.commit()
        db.refresh(obj)

    return {
        "hs_code": obj.hs_code,
        "label": obj.label,
        "product_name": obj.product_name,
        "sector_terms": obj.sector_terms,
        "google_sheet_id": obj.google_sheet_id or "",
    }


@router.get("/snapshot")
def get_snapshot(
    fresh: bool = Query(default=False, description="Bypass 15s in-memory Sheet read cache"),
    hs_code: str = Query(default="", description="Optional HS code filter (strictly isolated per chemical)"),
    prefer_sheets: bool = Query(default=False, description="Force Google Sheets read instead of DB"),
    db: Session = Depends(get_db),
):
    # DB-first (fast, strictly isolated per HS code); falls back to Google Sheets only if DB is completely empty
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
        return read_snapshot_from_sheets(force_fresh=fresh, hs_code=hs_code)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to read Google Sheet: {e}")
