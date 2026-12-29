# backend/app/routers/buyers.py
import html as html_lib
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Buyer
from app.db.repository import (
    get_buyer_detail,
    get_buyer_stats,
    get_duplicate_groups,
    query_buyers_paginated,
    serialize_buyer,
)
from app.db.session import get_db
from app.schemas import BuyerLabelRequest
from app.services.outreach.personalization import (
    PLACEHOLDER_EMAILS,
    dedupe_notes,
    enrich_buyer_evidence,
)
from app.services.smart_extractor import humanize_domain_name, is_noise_domain
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api/buyers", tags=["Buyers (DB)"])


class BulkLabelRequest(BaseModel):
    buyer_ids: List[int] = Field(..., min_length=1, max_length=500)
    label: Optional[Literal["qualified", "disqualified", "duplicate"]] = None
    note: str = Field(default="", max_length=400)


class BuyerPatchRequest(BaseModel):
    company_name: Optional[str] = Field(default=None, min_length=1, max_length=260)
    industry_sector: Optional[str] = Field(default=None, max_length=260)
    primary_email: Optional[str] = Field(default=None, max_length=260)
    primary_phone: Optional[str] = Field(default=None, max_length=180)
    primary_whatsapp: Optional[str] = Field(default=None, max_length=120)
    buyer_fit_notes: Optional[str] = Field(default=None, max_length=1200)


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
    quick_filter: str = Query(default=""),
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
        quick_filter=quick_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@router.get("/stats")
def buyers_stats(
    hs_code: str = Query(default=""),
    db: Session = Depends(get_db),
):
    return get_buyer_stats(db, hs_code=hs_code)


@router.get("/duplicates")
def buyer_duplicates(db: Session = Depends(get_db)):
    groups = get_duplicate_groups(db)
    return {"groups": groups, "total_groups": len(groups)}


@router.post("/bulk-label")
def bulk_label_buyers(
    req: BulkLabelRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    buyers = db.scalars(select(Buyer).where(Buyer.id.in_(req.buyer_ids))).all()
    for b in buyers:
        b.human_label = req.label
        if req.note:
            b.human_label_note = req.note.strip()
    db.commit()
    return {"updated": len(buyers), "label": req.label}


@router.get("/{buyer_id}")
def buyer_detail(buyer_id: int, db: Session = Depends(get_db)):
    data = get_buyer_detail(db, buyer_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    return data


@router.patch("/{buyer_id}")
def patch_buyer(
    buyer_id: int,
    req: BuyerPatchRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    updates = req.model_dump(exclude_none=True)
    if "company_name" in updates:
        buyer.company_name = updates["company_name"].strip()
    if "industry_sector" in updates:
        buyer.industry_sector = updates["industry_sector"].strip()
    if "primary_email" in updates:
        buyer.primary_email = updates["primary_email"].strip().lower()
    if "primary_phone" in updates:
        buyer.primary_phone = updates["primary_phone"].strip()
    if "primary_whatsapp" in updates:
        buyer.primary_whatsapp = updates["primary_whatsapp"].strip()
    if "buyer_fit_notes" in updates:
        buyer.buyer_fit_notes = dedupe_notes(updates["buyer_fit_notes"])
    db.commit()
    db.refresh(buyer)
    return serialize_buyer(buyer, include_details=True)


@router.post("/{buyer_id}/enrich")
def enrich_buyer_endpoint(
    buyer_id: int,
    fetch_live: bool = Query(default=True),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Crawls buyer homepage + product page (with fast fallback) and caches AI personalization brief."""
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    brief = enrich_buyer_evidence(
        company_name=buyer.company_name,
        country=buyer.country,
        industry_sector=buyer.industry_sector,
        website_url=buyer.website_url,
        verification_source_url=buyer.verification_source_url,
        buyer_fit_notes=buyer.buyer_fit_notes,
        email=buyer.primary_email,
        fetch_live=fetch_live,
    )
    meta = dict(buyer.scrape_meta_json or {}) if isinstance(buyer.scrape_meta_json, dict) else {}
    meta["enrichment"] = brief
    buyer.scrape_meta_json = meta
    db.commit()
    return {"buyer_id": buyer.id, "enrichment": brief}


@router.post("/cleanup")
def cleanup_noisy_buyers_endpoint(
    apply: bool = Query(default=False, description="Set true to delete noisy/unconfirmed rows & fix HTML entities."),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Previews or removes noisy blog/directory/report/gov/edu/placeholder rows, dedupes notes & cleans SEO names."""
    import re

    verify_demo_passcode(x_demo_passcode)
    buyers = db.scalars(select(Buyer)).all()
    to_delete = []
    renamed = 0
    notes_deduped = 0
    contact_fixed = 0
    rename_preview = []

    seo_bad_re = re.compile(
        r"^(?:25\s*kg|50\s*kg|industrial\s+(?:&\s+specialty\s+)?chemical\s+supplier\s+in\b|"
        r"chemicals\s+for\s+water\s+treatment|largest\s+caustic|working\s+at\b|companies\s+for\b)",
        re.I,
    )

    for b in buyers:
        reason = ""
        if b.website_url and is_noise_domain(b.website_url):
            reason = f"noise_domain:{b.canonical_domain}"
        elif not b.website_url and "not found" in (b.website_status or "").lower():
            reason = "unconfirmed_no_url"
        elif (b.primary_email or "").lower() in PLACEHOLDER_EMAILS:
            reason = "placeholder_email"
        elif re.match(r"^\s*(?:403|access\s+denied|forbidden|error\s+403)\b", b.company_name or "", re.I):
            reason = "soft_403_page"

        if reason:
            to_delete.append({"id": b.id, "company_name": b.company_name, "country": b.country, "reason": reason})
            if apply:
                db.delete(b)
            continue

        # Clean HTML entities, trailing dashes, SEO-garbage names
        new_name = html_lib.unescape(b.company_name or "").replace("\xa0", " ").strip()
        new_name = re.sub(r"\s*[-|:]\s*$", "", new_name).strip()
        if seo_bad_re.search(new_name) and b.website_url:
            candidate = humanize_domain_name(b.website_url)
            if candidate and len(candidate) >= 3:
                new_name = candidate
        if " | " in new_name:
            parts = [p.strip() for p in new_name.split(" | ") if p.strip()]
            if len(parts) == 2 and parts[0].lower() in ("soap", "home", "products"):
                new_name = parts[1]

        if new_name != b.company_name and new_name:
            renamed += 1
            if len(rename_preview) < 25:
                rename_preview.append({"id": b.id, "from": b.company_name, "to": new_name})
            if apply:
                b.company_name = new_name

        # Deduplicate repeated pipe-delimited audit notes
        deduped = dedupe_notes(b.buyer_fit_notes or "")
        if deduped != (b.buyer_fit_notes or ""):
            notes_deduped += 1
            if apply:
                b.buyer_fit_notes = deduped

        if any(bad in (b.contact_page_url or "").lower() for bad in ("non-contact", "product-category", "/cdn-cgi/", "email-protection", "/403")):
            contact_fixed += 1
            if apply:
                b.contact_page_url = ""

    if apply:
        db.commit()

    return {
        "applied": apply,
        "deleted_count": len(to_delete),
        "renamed_count": renamed,
        "notes_deduped_count": notes_deduped,
        "contact_pages_cleaned": contact_fixed,
        "preview": to_delete[:80],
        "rename_preview": rename_preview,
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
