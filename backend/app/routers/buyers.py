# backend/app/routers/buyers.py
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.models import Buyer
from app.db.repository import (
    get_buyer_detail,
    get_buyer_stats,
    query_buyers_paginated,
    serialize_buyer,
)
from app.db.session import get_db
from app.schemas import BuyerLabelRequest
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api/buyers", tags=["Buyers (DB)"])


@router.get("")
def list_buyers(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=500),
    search: str = Query(default=""),
    country: str = Query(default=""),
    hs_code: str = Query(default=""),
    sector: str = Query(default=""),
    has_email: Optional[bool] = Query(default=None),
    mx_valid: Optional[bool] = Query(default=None),
    verified_only: bool = Query(default=False),
    min_score: Optional[float] = Query(default=None),
    ml_tier: str = Query(default=""),
    human_label: str = Query(default=""),
    outreach_status: str = Query(default=""),
    sort_by: str = Query(default="fit_score_rule"),
    sort_dir: str = Query(default="desc"),
    db: Session = Depends(get_db),
):
    """Server-side paginated, searchable, filterable buyer explorer (handles 1,000-100,000+ rows)."""
    return query_buyers_paginated(
        db=db,
        page=page,
        limit=limit,
        search=search,
        country=country,
        hs_code=hs_code,
        sector=sector,
        has_email=has_email,
        mx_valid=mx_valid,
        verified_only=verified_only,
        min_score=min_score,
        ml_tier=ml_tier,
        human_label=human_label,
        outreach_status=outreach_status,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@router.get("/stats")
def buyers_stats(
    hs_code: str = Query(default=""),
    db: Session = Depends(get_db),
):
    return get_buyer_stats(db, hs_code=hs_code)


@router.get("/{buyer_id}")
def buyer_detail(buyer_id: int, db: Session = Depends(get_db)):
    data = get_buyer_detail(db, buyer_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    return data


@router.post("/cleanup")
def cleanup_noisy_buyers_endpoint(
    apply: bool = Query(default=False, description="Set true to delete noisy/unconfirmed rows & fix HTML entities."),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Previews or removes noisy blog/directory/report/gov/edu/placeholder rows from DB."""
    import html as html_lib
    from sqlalchemy import select
    from app.services.smart_extractor import is_noise_domain

    verify_demo_passcode(x_demo_passcode)
    buyers = db.scalars(select(Buyer)).all()
    to_delete = []
    renamed = 0
    contact_fixed = 0

    for b in buyers:
        reason = ""
        if b.website_url and is_noise_domain(b.website_url):
            reason = f"noise_domain:{b.canonical_domain}"
        elif not b.website_url and "not found" in (b.website_status or "").lower():
            reason = "unconfirmed_no_url"
        elif (b.primary_email or "").lower() in ("musa@company.com", "eg.sample@xyz.com"):
            reason = "placeholder_email"

        if reason:
            to_delete.append({"id": b.id, "company_name": b.company_name, "country": b.country, "reason": reason})
            if apply:
                db.delete(b)
            continue

        unesc = html_lib.unescape(b.company_name or "").replace("\xa0", " ").strip()
        if unesc != b.company_name:
            renamed += 1
            if apply:
                b.company_name = unesc
        if "non-contact" in (b.contact_page_url or "").lower() or "product-category" in (b.contact_page_url or "").lower():
            contact_fixed += 1
            if apply:
                b.contact_page_url = ""

    if apply:
        db.commit()

    return {
        "applied": apply,
        "deleted_count": len(to_delete),
        "renamed_count": renamed,
        "contact_pages_cleaned": contact_fixed,
        "preview": to_delete[:50],
    }


@router.post("/{buyer_id}/label")
def label_buyer(
    buyer_id: int,
    req: BuyerLabelRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Human-in-the-loop active-learning label endpoint (feeds Milestone 2 ML retrainer)."""
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    buyer.human_label = req.label
    buyer.human_label_note = req.note.strip()
    db.commit()
    db.refresh(buyer)
    return serialize_buyer(buyer)
