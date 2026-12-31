# backend/app/routers/outreach.py
import hmac
import json
import secrets
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import (
    BREVO_API_KEY,
    BREVO_SENDER_NAME,
    BREVO_WEBHOOK_SECRET,
    DEMO_RUN_PASSCODE,
    EMAIL_DRY_RUN,
)
from app.db.models import Buyer, MarketTimeseries
from app.db.outreach_models import (
    EmailCampaign,
    EmailEvent,
    EmailMessage,
    EmailSequence,
    SuppressionList,
)
from app.db.session import get_db
from app.services.outreach.draft_generator import (
    _build_industry_human_drafts,
    _format_email_paragraphs,
    classify_and_draft_reply,
    format_plain_to_html,
    lint_email_draft,
    regenerate_single_touch,
    score_email_draft,
)
from app.services.outreach.email_provider import (
    BrevoEmailProvider,
    DryRunEmailProvider,
)
from app.services.outreach.personalization import (
    detect_product_form_cue,
    generate_whatsapp_opener,
)
from app.services.outreach.sequence_engine import (
    TERMINAL_STATUSES,
    add_business_days,
    add_suppression,
    approve_campaign_sequences,
    enroll_buyers_into_campaign,
    get_campaign_analytics,
    get_campaign_eligibility,
    get_or_create_sender_profile,
    is_suppressed,
    process_due_sequences,
    record_bounce_or_unsubscribe,
    record_inbound_reply,
    resolve_sender_email,
    serialize_sequence,
)
from app.utils import is_valid_email, verify_demo_passcode


def _verify_send_passcode(provided: str) -> None:
    """
    Strictly enforces password entry before ANY email can be sent (single, bulk, or Draft Studio).
    Never bypasses even if ALLOW_OPEN_RUN is enabled.
    """
    if not DEMO_RUN_PASSCODE:
        raise HTTPException(
            status_code=503,
            detail="Email sending is locked: DEMO_RUN_PASSCODE is not configured on the server.",
        )
    if not provided or not secrets.compare_digest(provided.strip(), DEMO_RUN_PASSCODE):
        raise HTTPException(
            status_code=401,
            detail="Password required to send emails. Please enter the correct passcode.",
        )


def _select_live_or_dry_provider(dry_run: bool, sender_email: str):
    if dry_run:
        return DryRunEmailProvider(), ""
    if not BREVO_API_KEY:
        return None, "BREVO_API_KEY is missing in backend .env."
    eff_sender = resolve_sender_email(sender_email)
    if not eff_sender:
        return None, "BREVO_SENDER_EMAIL (or Sender Profile email) is missing."
    return BrevoEmailProvider(api_key=BREVO_API_KEY), ""

router = APIRouter(prefix="/api", tags=["Outreach & Follow-Ups"])


class SenderProfileUpdate(BaseModel):
    company_name: Optional[str] = None
    sender_name: Optional[str] = None
    sender_title: Optional[str] = None
    sender_email: Optional[str] = None
    reply_to_email: Optional[str] = None
    phone_whatsapp: Optional[str] = None
    website_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    company_oneliner: Optional[str] = None
    physical_address: Optional[str] = None
    ports_of_loading: Optional[str] = None
    certifications: Optional[str] = None
    packaging_specs: Optional[str] = None
    moq: Optional[str] = None
    sample_policy: Optional[str] = None
    lead_time: Optional[str] = None
    payment_terms: Optional[str] = None
    signature: Optional[str] = None
    default_daily_cap: Optional[int] = Field(default=None, ge=1, le=300)


class CampaignCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    hs_code: str = Field(default="281511", pattern=r"^\d{4,6}$")
    product_name: str = Field(default="Solid Caustic Soda Flakes (NaOH 99%)")
    tone: str = Field(default="formal_procurement")
    language: str = Field(default="en")
    max_touches: int = Field(default=5, ge=1, le=5)
    min_business_days: int = Field(default=2, ge=1, le=10)
    max_business_days: int = Field(default=3, ge=1, le=14)
    daily_send_cap: int = Field(default=25, ge=1, le=300)
    per_domain_daily_cap: int = Field(default=2, ge=1, le=10)
    dry_run: bool = Field(default=True)


class EnrollRequest(BaseModel):
    buyer_ids: Optional[List[int]] = None
    auto_select_limit: int = Field(default=100, ge=1, le=1000)
    require_mx_valid: bool = False
    include_flagged: bool = False
    use_llm: bool = True


class ApproveRequest(BaseModel):
    sequence_ids: Optional[List[int]] = None


class DraftUpdateRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=320)
    body_text: str = Field(..., min_length=1, max_length=8000)


class RegenerateRequest(BaseModel):
    mode: str = Field(default="regenerate")  # regenerate|shorter|casual|formal|subjects|angle|translate
    angle: str = Field(default="backup_quote")
    target_language: str = Field(default="en")
    apply: bool = Field(default=False)


class SimulateReplyRequest(BaseModel):
    sequence_id: int
    subject: str = Field(default="Re: Inquiry from procurement")
    body_text: str = Field(default="Thanks for reaching out. Please send your COA and CFR Mombasa quote.")


class SuppressionCreate(BaseModel):
    entry_type: str = Field(default="email", pattern=r"^(email|domain)$")
    value: str = Field(..., min_length=3, max_length=260)
    reason: str = Field(default="manual")
    source_detail: str = Field(default="")


class BulkSuppressionCreate(BaseModel):
    entries: List[str] = Field(..., min_length=1, max_length=500)
    reason: str = Field(default="manual_bulk")
    source_detail: str = Field(default="Bulk pasted via Inbox Manager")


class WhatsAppDraftRequest(BaseModel):
    product_name: str = Field(default="Caustic Soda Flakes (NaOH 99%)")


# ==========================================
# NAVIGATION SUMMARY BADGES
# ==========================================
@router.get("/outreach/summary")
def outreach_nav_summary(
    hs_code: str = Query(default="", description="Optional HS code scope for navbar badges"),
    db: Session = Depends(get_db),
):
    """Lightweight live counters for desktop/mobile nav badges, scoped to active HS code when provided."""
    code = hs_code.strip()
    if code:
        camp_ids = list(
            db.scalars(select(EmailCampaign.id).where(EmailCampaign.hs_code == code)).all()
        )
        if camp_ids:
            pending_drafts = int(
                db.scalar(
                    select(func.count(EmailSequence.id)).where(
                        EmailSequence.campaign_id.in_(camp_ids),
                        EmailSequence.status == "draft",
                    )
                ) or 0
            )
            replied_count = int(
                db.scalar(
                    select(func.count(EmailSequence.id)).where(
                        EmailSequence.campaign_id.in_(camp_ids),
                        EmailSequence.status == "replied",
                    )
                ) or 0
            )
            active_campaigns = int(
                db.scalar(
                    select(func.count(EmailCampaign.id)).where(
                        EmailCampaign.hs_code == code,
                        EmailCampaign.status == "active",
                    )
                ) or 0
            )
        else:
            pending_drafts = 0
            replied_count = 0
            active_campaigns = 0
        unlabeled_buyers = int(
            db.scalar(
                select(func.count(Buyer.id)).where(
                    Buyer.hs_code == code,
                    Buyer.human_label.is_(None),
                )
            ) or 0
        )
    else:
        pending_drafts = int(
            db.scalar(select(func.count(EmailSequence.id)).where(EmailSequence.status == "draft")) or 0
        )
        replied_count = int(
            db.scalar(select(func.count(EmailSequence.id)).where(EmailSequence.status == "replied")) or 0
        )
        active_campaigns = int(
            db.scalar(select(func.count(EmailCampaign.id)).where(EmailCampaign.status == "active")) or 0
        )
        unlabeled_buyers = int(
            db.scalar(select(func.count(Buyer.id)).where(Buyer.human_label.is_(None))) or 0
        )
    return {
        "hs_code": code,
        "pending_drafts": pending_drafts,
        "replied_threads": replied_count,
        "active_campaigns": active_campaigns,
        "unlabeled_buyers": unlabeled_buyers,
    }


# ==========================================
# SENDER PROFILE
# ==========================================
@router.get("/outreach/sender")
def get_sender_profile(db: Session = Depends(get_db)):
    prof = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(prof.sender_email)
    return {
        "company_name": prof.company_name,
        "sender_name": prof.sender_name,
        "sender_title": getattr(prof, "sender_title", "Export Manager"),
        "sender_email": eff_sender,
        "reply_to_email": prof.reply_to_email,
        "phone_whatsapp": getattr(prof, "phone_whatsapp", ""),
        "website_url": getattr(prof, "website_url", ""),
        "linkedin_url": getattr(prof, "linkedin_url", ""),
        "company_oneliner": getattr(prof, "company_oneliner", ""),
        "physical_address": prof.physical_address,
        "ports_of_loading": prof.ports_of_loading,
        "certifications": prof.certifications,
        "packaging_specs": prof.packaging_specs,
        "moq": getattr(prof, "moq", "1 × 20-ft FCL (24–25 MT)"),
        "sample_policy": getattr(prof, "sample_policy", "Batch COA & lab sample available before order"),
        "lead_time": getattr(prof, "lead_time", "7–10 days from PO/LC to vessel loading"),
        "payment_terms": getattr(prof, "payment_terms", "T/T or irrevocable LC at sight"),
        "signature": prof.signature,
        "default_daily_cap": prof.default_daily_cap,
        "email_dry_run_env": EMAIL_DRY_RUN,
    }


@router.put("/outreach/sender")
def update_sender_profile(
    req: SenderProfileUpdate,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    prof = get_or_create_sender_profile(db)
    for field, val in req.model_dump(exclude_none=True).items():
        if hasattr(prof, field):
            setattr(prof, field, val)
    db.commit()
    db.refresh(prof)
    return {"status": "updated", "sender_email": prof.sender_email}


# ==========================================
# CAMPAIGNS
# ==========================================
@router.get("/outreach/campaigns")
def list_campaigns(
    hs_code: str = Query(default="", description="Optional HS code filter"),
    db: Session = Depends(get_db),
):
    stmt = select(EmailCampaign).order_by(desc(EmailCampaign.created_at))
    code = hs_code.strip()
    if code:
        stmt = stmt.where(EmailCampaign.hs_code == code)
    camps = db.scalars(stmt).all()
    items = []
    for c in camps:
        analytics = get_campaign_analytics(db, c.id)
        eligibility = get_campaign_eligibility(db, c)
        items.append({
            "id": c.id,
            "name": c.name,
            "hs_code": c.hs_code,
            "product_name": c.product_name,
            "tone": c.tone,
            "language": c.language,
            "max_touches": c.max_touches,
            "min_business_days": c.min_business_days,
            "max_business_days": c.max_business_days,
            "daily_send_cap": c.daily_send_cap,
            "per_domain_daily_cap": c.per_domain_daily_cap,
            "dry_run": c.dry_run,
            "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "analytics": analytics,
            "eligibility": eligibility,
        })
    return {"items": items}


@router.post("/outreach/campaigns", status_code=201)
def create_campaign(
    req: CampaignCreate,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    max_gap = max(req.min_business_days, req.max_business_days)
    camp = EmailCampaign(
        name=req.name.strip(),
        hs_code=req.hs_code,
        product_name=req.product_name.strip(),
        tone=req.tone,
        language=req.language,
        max_touches=req.max_touches,
        min_business_days=req.min_business_days,
        max_business_days=max_gap,
        daily_send_cap=req.daily_send_cap,
        per_domain_daily_cap=req.per_domain_daily_cap,
        dry_run=req.dry_run,
        status="draft",
    )
    db.add(camp)
    db.commit()
    db.refresh(camp)
    return {"id": camp.id, "name": camp.name, "status": camp.status, "dry_run": camp.dry_run}


@router.get("/outreach/campaigns/{campaign_id}/analytics")
def campaign_analytics(campaign_id: int, db: Session = Depends(get_db)):
    data = get_campaign_analytics(db, campaign_id)
    if not data:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return data


@router.get("/outreach/campaigns/{campaign_id}/eligibility")
def campaign_eligibility(
    campaign_id: int,
    require_mx_valid: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return get_campaign_eligibility(db, camp, require_mx_valid=require_mx_valid)


@router.get("/outreach/campaigns/{campaign_id}/sequences")
def campaign_sequences_with_drafts(
    campaign_id: int,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    search: str = Query(default=""),
    status: str = Query(default=""),
    db: Session = Depends(get_db),
):
    """Returns paginated enrolled sequences with all 5 personalized drafts, scores & events for review/editing."""
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    base_stmt = select(EmailSequence).where(EmailSequence.campaign_id == campaign_id)
    count_stmt = select(func.count(EmailSequence.id)).where(EmailSequence.campaign_id == campaign_id)
    if status.strip():
        base_stmt = base_stmt.where(EmailSequence.status == status.strip())
        count_stmt = count_stmt.where(EmailSequence.status == status.strip())
    q = search.strip()
    if q:
        like_q = f"%{q}%"
        cond = or_(
            EmailSequence.company_name.ilike(like_q),
            EmailSequence.country.ilike(like_q),
            EmailSequence.recipient_email.ilike(like_q),
        )
        base_stmt = base_stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(db.scalar(count_stmt) or 0)
    pages = max(1, (total + limit - 1) // limit)
    safe_page = min(page, pages)

    seqs = db.scalars(
        base_stmt
        .options(selectinload(EmailSequence.messages), selectinload(EmailSequence.events))
        .order_by(EmailSequence.id.asc())
        .offset((safe_page - 1) * limit)
        .limit(limit)
    ).all()
    items = []
    for s in seqs:
        row = serialize_sequence(s, include_messages=True)
        buyer = db.get(Buyer, s.buyer_id)
        form_cue = ""
        if buyer:
            row["website_url"] = buyer.website_url
            row["industry_sector"] = buyer.industry_sector
            row["whatsapp"] = buyer.primary_whatsapp
            row["has_enrichment"] = bool(isinstance(buyer.scrape_meta_json, dict) and buyer.scrape_meta_json.get("enrichment"))
            form_cue = detect_product_form_cue(buyer.verification_source_url, buyer.buyer_fit_notes, buyer.company_name)
        for m in row.get("messages", []):
            if m["direction"] == "outbound":
                m["quality"] = score_email_draft(
                    m["subject"],
                    m["body_text"],
                    buyer_company=s.company_name,
                    buyer_country=s.country,
                    buyer_email=s.recipient_email,
                    product_form_cue=form_cue,
                )
        items.append(row)
    return {
        "campaign_id": campaign_id,
        "campaign_name": camp.name,
        "items": items,
        "total": total,
        "page": safe_page,
        "limit": limit,
        "pages": pages,
    }


@router.delete("/outreach/campaigns/{campaign_id}")
def delete_campaign(
    campaign_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    db.delete(camp)
    db.commit()
    return {"deleted": campaign_id}


@router.post("/outreach/campaigns/{campaign_id}/enroll")
def enroll_buyers(
    campaign_id: int,
    req: EnrollRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return enroll_buyers_into_campaign(
        db=db,
        campaign=camp,
        buyer_ids=req.buyer_ids,
        auto_select_limit=req.auto_select_limit,
        require_mx_valid=req.require_mx_valid,
        include_flagged=req.include_flagged,
        use_llm=req.use_llm,
    )


@router.post("/outreach/campaigns/{campaign_id}/approve")
def approve_campaign(
    campaign_id: int,
    req: ApproveRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return approve_campaign_sequences(db, camp, sequence_ids=req.sequence_ids)


@router.post("/outreach/campaigns/{campaign_id}/pause")
def pause_campaign(
    campaign_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    camp.status = "paused"
    db.commit()
    return {"campaign_id": camp.id, "status": camp.status}


@router.post("/outreach/campaigns/{campaign_id}/resume")
def resume_campaign(
    campaign_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    camp.status = "active"
    db.commit()
    return {"campaign_id": camp.id, "status": camp.status}


# ==========================================
# SEQUENCES, DRAFTS, AI TOOLS, SCHEDULER & INBOX
# ==========================================
@router.post("/outreach/tick")
def run_scheduler_tick(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    base_url = str(request.base_url).rstrip("/")
    return process_due_sequences(db, limit=limit, unsubscribe_base_url=base_url)


@router.get("/outreach/sequences")
def list_sequences(
    campaign_id: Optional[int] = Query(default=None),
    buyer_id: Optional[int] = Query(default=None),
    status: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(EmailSequence)
    count_stmt = select(func.count(EmailSequence.id))
    if campaign_id is not None:
        stmt = stmt.where(EmailSequence.campaign_id == campaign_id)
        count_stmt = count_stmt.where(EmailSequence.campaign_id == campaign_id)
    if buyer_id is not None:
        stmt = stmt.where(EmailSequence.buyer_id == buyer_id)
        count_stmt = count_stmt.where(EmailSequence.buyer_id == buyer_id)
    if status.strip():
        stmt = stmt.where(EmailSequence.status == status.strip())
        count_stmt = count_stmt.where(EmailSequence.status == status.strip())

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(desc(EmailSequence.updated_at)).offset((page - 1) * limit).limit(limit)
    ).all()
    return {
        "items": [serialize_sequence(s) for s in rows],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/outreach/sequences/{sequence_id}")
def get_sequence_detail(sequence_id: int, db: Session = Depends(get_db)):
    seq = db.scalar(
        select(EmailSequence)
        .options(selectinload(EmailSequence.messages), selectinload(EmailSequence.events))
        .where(EmailSequence.id == sequence_id)
    )
    if not seq:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    return serialize_sequence(seq, include_messages=True)


@router.post("/outreach/sequences/{sequence_id}/pause")
def pause_sequence(
    sequence_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    seq = db.get(EmailSequence, sequence_id)
    if not seq:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    if seq.status in TERMINAL_STATUSES:
        raise HTTPException(status_code=400, detail=f"Sequence already terminated ({seq.status}).")
    seq.status = "paused"
    seq.stop_reason = "Paused manually"
    db.add(EmailEvent(sequence_id=seq.id, campaign_id=seq.campaign_id, buyer_id=seq.buyer_id, event_type="paused", detail="Manual pause"))
    db.commit()
    return {"sequence_id": seq.id, "status": seq.status}


@router.post("/outreach/sequences/{sequence_id}/resume")
def resume_sequence(
    sequence_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    seq = db.get(EmailSequence, sequence_id)
    if not seq:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    if seq.status != "paused":
        raise HTTPException(status_code=400, detail="Only paused sequences can be resumed.")
    seq.status = "scheduled" if seq.current_touch == 0 else "waiting_gap"
    seq.next_send_at = seq.next_send_at or datetime.now(timezone.utc)
    seq.stop_reason = ""
    db.add(EmailEvent(sequence_id=seq.id, campaign_id=seq.campaign_id, buyer_id=seq.buyer_id, event_type="resumed", detail="Manual resume"))
    db.commit()
    return {"sequence_id": seq.id, "status": seq.status}


@router.post("/outreach/sequences/{sequence_id}/classify-reply")
def classify_sequence_reply(
    sequence_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    seq = db.scalar(
        select(EmailSequence)
        .options(selectinload(EmailSequence.messages))
        .where(EmailSequence.id == sequence_id)
    )
    if not seq:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    inbounds = [m for m in seq.messages if m.direction == "inbound"]
    if not inbounds:
        raise HTTPException(status_code=400, detail="No inbound reply on this sequence yet.")
    latest = inbounds[-1]
    camp = db.get(EmailCampaign, seq.campaign_id)
    sender = get_or_create_sender_profile(db)
    return classify_and_draft_reply(
        company_name=seq.company_name,
        country=seq.country,
        recipient_email=seq.recipient_email,
        inbound_subject=latest.subject,
        inbound_body=latest.body_text,
        sender=sender,
        product_name=camp.product_name if camp else "Caustic Soda Flakes",
    )


@router.put("/outreach/messages/{message_id}")
def edit_draft_message(
    message_id: int,
    req: DraftUpdateRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    msg = db.get(EmailMessage, message_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found.")
    if msg.status not in ("draft", "approved"):
        raise HTTPException(status_code=400, detail="Only unsent draft/approved messages can be edited.")
    msg.subject = req.subject.strip()
    msg.body_text = req.body_text.strip()
    warnings = lint_email_draft(msg.subject, msg.body_text)
    msg.lint_warnings_json = json.dumps(warnings)
    seq = db.get(EmailSequence, msg.sequence_id)
    buyer = db.get(Buyer, msg.buyer_id)
    form_cue = detect_product_form_cue(buyer.verification_source_url, buyer.buyer_fit_notes, buyer.company_name) if buyer else ""
    quality = score_email_draft(
        msg.subject,
        msg.body_text,
        buyer_company=seq.company_name if seq else "",
        buyer_country=seq.country if seq else "",
        buyer_email=seq.recipient_email if seq else "",
        product_form_cue=form_cue,
    )
    db.commit()
    return {"message_id": msg.id, "subject": msg.subject, "lint_warnings": warnings, "quality": quality}


@router.post("/outreach/messages/{message_id}/regenerate")
def regenerate_message_endpoint(
    message_id: int,
    req: RegenerateRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    msg = db.get(EmailMessage, message_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found.")
    if msg.direction != "outbound":
        raise HTTPException(status_code=400, detail="Only outbound messages can be regenerated.")
    buyer = db.get(Buyer, msg.buyer_id)
    camp = db.get(EmailCampaign, msg.campaign_id)
    sender = get_or_create_sender_profile(db)
    if not buyer or not camp:
        raise HTTPException(status_code=404, detail="Linked buyer or campaign missing.")

    result = regenerate_single_touch(
        buyer=buyer,
        campaign=camp,
        sender=sender,
        current_subject=msg.subject,
        current_body=msg.body_text,
        touch_number=msg.touch_number,
        mode=req.mode,
        angle=req.angle,
        target_language=req.target_language,
    )

    if req.apply and req.mode != "subjects" and msg.status in ("draft", "approved"):
        msg.subject = str(result.get("subject", msg.subject))
        msg.body_text = str(result.get("body_text", msg.body_text))
        msg.model_used = str(result.get("model_used", msg.model_used))
        msg.lint_warnings_json = json.dumps(result.get("lint_warnings", []))
        db.commit()

    if "body_text" in result:
        form_cue = detect_product_form_cue(buyer.verification_source_url, buyer.buyer_fit_notes, buyer.company_name)
        result["quality"] = score_email_draft(
            str(result.get("subject", "")),
            str(result.get("body_text", "")),
            buyer_company=buyer.company_name,
            buyer_country=buyer.country,
            buyer_email=buyer.primary_email,
            product_form_cue=form_cue,
        )
    return result


class QuickEmailDraftRequest(BaseModel):
    product_name: str = Field(default="Caustic Soda Flakes (NaOH 99%)", max_length=200)
    hs_code: str = Field(default="281511", max_length=12)
    touch_number: int = Field(default=1, ge=1, le=5)
    angle: str = Field(default="standard", max_length=32)  # standard | shorter | direct | sample
    use_llm: bool = False


@router.get("/outreach/provider-status")
def get_email_provider_status(db: Session = Depends(get_db)):
    """Safe non-secret status showing whether Brevo live sending & password lock are ready."""
    prof = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(prof.sender_email)
    return {
        "brevo_configured": bool(BREVO_API_KEY and eff_sender),
        "brevo_key_present": bool(BREVO_API_KEY),
        "sender_email": eff_sender,
        "sender_name": (prof.sender_name or BREVO_SENDER_NAME).strip(),
        "email_dry_run_env": EMAIL_DRY_RUN,
        "passcode_required": True,
        "passcode_configured": bool(DEMO_RUN_PASSCODE),
    }


class SendSingleBuyerEmailRequest(BaseModel):
    to_email: Optional[str] = Field(default=None, max_length=260)
    subject: str = Field(..., min_length=2, max_length=180)
    body_text: str = Field(..., min_length=10, max_length=8000)
    dry_run: bool = False


class BulkSendBuyersRequest(BaseModel):
    buyer_ids: List[int] = Field(..., min_length=1, max_length=50)
    product_name: str = Field(default="Caustic Soda Flakes (NaOH 99%)", max_length=200)
    hs_code: str = Field(default="281511", max_length=12)
    angle: str = Field(default="standard", max_length=32)
    dry_run: bool = False


class SendMessageNowRequest(BaseModel):
    dry_run: bool = False


class TestEmailRequest(BaseModel):
    to_email: str = Field(..., max_length=260)
    subject: str = Field(default="Test — Shubh Bhoomi Brevo Connection", max_length=180)
    body_text: str = Field(
        default=(
            "Hi Shahid,\n\n"
            "This is a live test email sent from Shubh Bhoomi Exports via Brevo Transactional Email API.\n\n"
            "If you received this in your inbox, your sender address, API key, and paragraph formatting are working cleanly.\n\n"
            "Best,\nExport Sales Team · Shubh Bhoomi Exports"
        ),
        max_length=5000,
    )
    dry_run: bool = False


@router.post("/outreach/test-send")
def send_brevo_test_email(
    req: TestEmailRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Strictly password-gated self-test endpoint to verify Brevo API key & sender configuration."""
    _verify_send_passcode(x_demo_passcode)
    to_email = (req.to_email or "").strip().lower()
    if not is_valid_email(to_email):
        raise HTTPException(status_code=400, detail="Please enter a valid recipient email address.")

    sender = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(sender.sender_email)
    provider, err = _select_live_or_dry_provider(req.dry_run, eff_sender)
    if provider is None:
        raise HTTPException(status_code=503, detail=err)

    clean_body = _format_email_paragraphs(req.body_text)
    res = provider.send_email(
        sender_name=(sender.sender_name or BREVO_SENDER_NAME).strip(),
        sender_email=eff_sender,
        reply_to_email=(sender.reply_to_email or eff_sender).strip(),
        to_email=to_email,
        to_name="Test Recipient",
        subject=req.subject.strip(),
        body_text=clean_body,
        body_html=format_plain_to_html(clean_body),
        headers={"X-ShubhBhoomi-Test": "true"},
        tags=["brevo-test"],
    )
    if not res.ok:
        raise HTTPException(status_code=502, detail=f"Brevo test send failed: {res.error}")

    return {
        "ok": True,
        "provider": res.provider,
        "dry_run": req.dry_run,
        "message_id": res.message_id,
        "to_email": to_email,
        "sender_email": eff_sender,
    }


@router.post("/outreach/buyers/{buyer_id}/send-now")
def send_single_buyer_email_now(
    buyer_id: int,
    req: SendSingleBuyerEmailRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Strictly password-gated single email send directly via Brevo (or dry-run sandbox)."""
    _verify_send_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail="Buyer not found.")
    to_email = (req.to_email or buyer.primary_email or "").strip().lower()
    if not is_valid_email(to_email):
        raise HTTPException(status_code=400, detail="Valid recipient email address is required.")
    sup = is_suppressed(db, to_email)
    if sup:
        raise HTTPException(status_code=409, detail=f"Recipient is suppressed ({sup.reason}).")

    sender = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(sender.sender_email)
    provider, err = _select_live_or_dry_provider(req.dry_run, eff_sender)
    if provider is None:
        raise HTTPException(status_code=503, detail=err)

    clean_body = _format_email_paragraphs(req.body_text)
    body_html = format_plain_to_html(clean_body)
    res = provider.send_email(
        sender_name=(sender.sender_name or BREVO_SENDER_NAME).strip(),
        sender_email=eff_sender,
        reply_to_email=(sender.reply_to_email or eff_sender).strip(),
        to_email=to_email,
        to_name=buyer.company_name,
        subject=req.subject.strip(),
        body_text=clean_body,
        body_html=body_html,
        headers={"X-ShubhBhoomi-BuyerId": str(buyer.id)},
        tags=["quick-send", f"hs-{buyer.hs_code or '281511'}"],
    )
    if not res.ok:
        raise HTTPException(status_code=502, detail=f"Brevo send failed: {res.error}")

    if not req.dry_run and (buyer.outreach_status or "not_contacted") in ("not_contacted", "draft"):
        buyer.outreach_status = "contacted"
        db.commit()

    return {
        "ok": True,
        "provider": res.provider,
        "dry_run": req.dry_run,
        "message_id": res.message_id,
        "to_email": to_email,
        "company_name": buyer.company_name,
    }


@router.post("/outreach/buyers/bulk-send")
def bulk_send_buyers_email(
    req: BulkSendBuyersRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Strictly password-gated bulk send (up to 50 buyers per batch) via Brevo with suppression checks."""
    _verify_send_passcode(x_demo_passcode)
    sender = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(sender.sender_email)
    provider, err = _select_live_or_dry_provider(req.dry_run, eff_sender)
    if provider is None:
        raise HTTPException(status_code=503, detail=err)

    buyers = db.scalars(select(Buyer).where(Buyer.id.in_(req.buyer_ids))).all()
    market_rows = db.scalars(select(MarketTimeseries).order_by(desc(MarketTimeseries.period_year))).all()
    share_by_country: dict[str, float] = {}
    for mr in market_rows:
        share_by_country.setdefault(mr.country_name, float(mr.india_share_pct or 0.0))

    temp_camp = EmailCampaign(
        name="Bulk Quick Send",
        hs_code=req.hs_code or "281511",
        product_name=req.product_name.strip() or "Caustic Soda Flakes (NaOH 99%)",
        tone="direct" if req.angle == "direct" else "consultative",
        language="English",
        max_touches=5,
        min_business_days=3,
        max_business_days=5,
        daily_send_cap=50,
        per_domain_daily_cap=2,
        dry_run=req.dry_run,
        status="active",
    )

    sent = 0
    skipped_no_email = 0
    skipped_suppressed = 0
    failed = 0
    results = []

    for b in buyers:
        to_email = (b.primary_email or "").strip().lower()
        if not is_valid_email(to_email):
            skipped_no_email += 1
            results.append({"buyer_id": b.id, "company": b.company_name, "status": "skipped_no_email"})
            continue
        sup = is_suppressed(db, to_email)
        if sup:
            skipped_suppressed += 1
            results.append({"buyer_id": b.id, "company": b.company_name, "status": f"suppressed:{sup.reason}"})
            continue

        drafts = _build_industry_human_drafts(b, temp_camp, sender, share_by_country.get(b.country, 0.0))
        picked = drafts[0]
        subj = str(picked["subject"]).strip()
        body = _format_email_paragraphs(str(picked["body_text"]))
        if req.angle == "shorter":
            parts = [p.strip() for p in body.split("\n\n") if p.strip()]
            if len(parts) >= 4:
                body = "\n\n".join(parts[:2] + [parts[-1]])

        res = provider.send_email(
            sender_name=(sender.sender_name or BREVO_SENDER_NAME).strip(),
            sender_email=eff_sender,
            reply_to_email=(sender.reply_to_email or eff_sender).strip(),
            to_email=to_email,
            to_name=b.company_name,
            subject=subj,
            body_text=body,
            body_html=format_plain_to_html(body),
            headers={"X-ShubhBhoomi-BuyerId": str(b.id)},
            tags=["bulk-send", f"hs-{b.hs_code or '281511'}"],
        )
        if res.ok:
            sent += 1
            if not req.dry_run and (b.outreach_status or "not_contacted") in ("not_contacted", "draft"):
                b.outreach_status = "contacted"
            results.append({"buyer_id": b.id, "company": b.company_name, "email": to_email, "status": "sent"})
        else:
            failed += 1
            results.append({"buyer_id": b.id, "company": b.company_name, "email": to_email, "status": "failed", "error": res.error[:120]})

    db.commit()
    return {
        "total": len(buyers),
        "sent": sent,
        "skipped_no_email": skipped_no_email,
        "skipped_suppressed": skipped_suppressed,
        "failed": failed,
        "dry_run": req.dry_run,
        "provider": provider.name,
        "results": results,
    }


@router.post("/outreach/messages/{message_id}/send-now")
def send_draft_message_now(
    message_id: int,
    req: SendMessageNowRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Strictly password-gated immediate Brevo send for a single Draft Studio message."""
    _verify_send_passcode(x_demo_passcode)
    msg = db.get(EmailMessage, message_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found.")
    if msg.status not in ("draft", "approved"):
        raise HTTPException(status_code=400, detail=f"Message is already {msg.status}.")
    seq = db.get(EmailSequence, msg.sequence_id)
    if not seq:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    sup = is_suppressed(db, seq.recipient_email)
    if sup:
        raise HTTPException(status_code=409, detail=f"Recipient is suppressed ({sup.reason}).")

    sender = get_or_create_sender_profile(db)
    eff_sender = resolve_sender_email(sender.sender_email)
    provider, err = _select_live_or_dry_provider(req.dry_run, eff_sender)
    if provider is None:
        raise HTTPException(status_code=503, detail=err)

    clean_body = _format_email_paragraphs(msg.body_text)
    res = provider.send_email(
        sender_name=(sender.sender_name or BREVO_SENDER_NAME).strip(),
        sender_email=eff_sender,
        reply_to_email=(sender.reply_to_email or eff_sender).strip(),
        to_email=seq.recipient_email,
        to_name=seq.company_name,
        subject=msg.subject.strip(),
        body_text=clean_body,
        body_html=format_plain_to_html(clean_body),
        headers={"X-ShubhBhoomi-SeqId": str(seq.id), "X-ShubhBhoomi-Touch": str(msg.touch_number)},
        tags=["draft-studio", f"touch-{msg.touch_number}"],
    )
    if not res.ok:
        raise HTTPException(status_code=502, detail=f"Brevo send failed: {res.error}")

    now = datetime.now(timezone.utc)
    msg.status = "sent"
    msg.provider = res.provider
    msg.provider_message_id = res.message_id
    msg.sent_at = now
    msg.body_text = clean_body
    seq.current_touch = max(seq.current_touch, msg.touch_number)
    if seq.current_touch >= seq.max_touches:
        seq.status = "completed_no_reply"
        seq.next_send_at = None
    else:
        seq.status = "waiting_gap"
        seq.next_send_at = add_business_days(now, 3, seq.country)
    db.add(
        EmailEvent(
            sequence_id=seq.id,
            message_id=msg.id,
            event_type="sent",
            touch_number=msg.touch_number,
            detail=f"Sent immediately via {res.provider} ({res.message_id})",
        )
    )
    if not req.dry_run:
        buyer = db.get(Buyer, seq.buyer_id)
        if buyer and (buyer.outreach_status or "not_contacted") in ("not_contacted", "draft"):
            buyer.outreach_status = "contacted"
    db.commit()
    return {
        "ok": True,
        "provider": res.provider,
        "dry_run": req.dry_run,
        "message_id": res.message_id,
        "to_email": seq.recipient_email,
        "touch_number": msg.touch_number,
    }


@router.post("/outreach/buyers/{buyer_id}/quick-draft")
def quick_email_draft_for_buyer(
    buyer_id: int,
    req: QuickEmailDraftRequest,
    db: Session = Depends(get_db),
):
    """
    Returns an instant personalized default outreach email (use_llm=False) OR
    an AI-generated draft via Gemini/Groq (use_llm=True) for a single buyer right
    from Leads Explorer or Dashboard — no campaign creation required.
    """
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail="Buyer not found.")
    sender = get_or_create_sender_profile(db)
    form_cue = detect_product_form_cue(
        buyer.verification_source_url,
        buyer.buyer_fit_notes,
        buyer.company_name,
    )
    temp_camp = EmailCampaign(
        name="Quick Draft",
        hs_code=req.hs_code or buyer.hs_code or "281511",
        product_name=req.product_name.strip() or "Caustic Soda Flakes (NaOH 99%)",
        tone="direct" if req.angle == "direct" else "consultative",
        language="English",
        max_touches=5,
        min_business_days=3,
        max_business_days=5,
        daily_send_cap=50,
        per_domain_daily_cap=2,
        dry_run=True,
        status="draft",
    )

    market_row = db.scalar(
        select(MarketTimeseries)
        .where(MarketTimeseries.country_name == buyer.country)
        .order_by(desc(MarketTimeseries.period_year))
        .limit(1)
    )
    india_share_pct = float(market_row.india_share_pct) if market_row else 0.0

    drafts = _build_industry_human_drafts(buyer, temp_camp, sender, india_share_pct)
    idx = max(0, min(len(drafts) - 1, req.touch_number - 1))
    picked = drafts[idx]
    subj = str(picked["subject"]).strip()
    body = _format_email_paragraphs(str(picked["body_text"]))
    model_used = str(picked.get("model_used") or "template:person-aware")

    if req.use_llm:
        mode_map = {
            "shorter": ("shorter", "backup_quote"),
            "direct": ("angle", "price_margin"),
            "sample": ("angle", "sample_pack"),
            "standard": ("regenerate", "backup_quote"),
        }
        mode, angle = mode_map.get(req.angle, ("regenerate", "backup_quote"))
        rewritten = regenerate_single_touch(
            buyer=buyer,
            campaign=temp_camp,
            sender=sender,
            current_subject=subj,
            current_body=body,
            touch_number=req.touch_number,
            mode=mode,
            angle=angle,
        )
        subj = str(rewritten.get("subject") or subj).strip()
        body = _format_email_paragraphs(str(rewritten.get("body_text") or body))
        model_used = str(rewritten.get("model_used") or "template:fallback")
    elif req.angle == "shorter":
        parts = [p.strip() for p in body.split("\n\n") if p.strip()]
        if len(parts) >= 4:
            body = "\n\n".join(parts[:2] + [parts[-1]])
    elif req.angle == "sample":
        if "sample" not in body.lower():
            parts = [p.strip() for p in body.split("\n\n") if p.strip()]
            if len(parts) >= 2:
                parts.insert(-1, f"Happy to send a batch COA and lab sample ({sender.sample_policy}) before you consider a trial container.")
                body = "\n\n".join(parts)

    quality = score_email_draft(
        subject=subj,
        body_text=body,
        buyer_company=buyer.company_name,
        buyer_country=buyer.country,
        buyer_email=buyer.primary_email,
        product_form_cue=form_cue,
    )
    to_email = (buyer.primary_email or "").strip()
    mailto_url = (
        f"mailto:{quote(to_email)}?subject={quote(subj)}&body={quote(body)}"
        if to_email
        else f"mailto:?subject={quote(subj)}&body={quote(body)}"
    )
    return {
        "buyer_id": buyer.id,
        "company_name": buyer.company_name,
        "country": buyer.country,
        "to_email": to_email,
        "subject": subj,
        "body_text": body,
        "mailto_url": mailto_url,
        "model_used": model_used,
        "product_form_cue": form_cue,
        "quality": quality,
    }


@router.post("/outreach/buyers/{buyer_id}/whatsapp-draft")
def whatsapp_draft_for_buyer(
    buyer_id: int,
    req: WhatsAppDraftRequest,
    db: Session = Depends(get_db),
):
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail="Buyer not found.")
    sender = get_or_create_sender_profile(db)
    form_cue = detect_product_form_cue(buyer.verification_source_url, buyer.buyer_fit_notes, buyer.company_name)
    return generate_whatsapp_opener(
        company_name=buyer.company_name,
        country=buyer.country,
        whatsapp_display=buyer.primary_whatsapp or buyer.primary_phone,
        email=buyer.primary_email,
        product_name=req.product_name,
        sender_name=sender.sender_name,
        sender_company=sender.company_name,
        load_port=(sender.ports_of_loading or "Mundra").split(",")[0].strip(),
        product_form_cue=form_cue,
    )


@router.get("/outreach/inbox")
def inbox_history(
    filter_status: str = Query(default=""),
    search: str = Query(default=""),
    hs_code: str = Query(default=""),
    campaign_id: Optional[int] = Query(default=None),
    country: str = Query(default=""),
    has_inbound: Optional[bool] = Query(default=None),
    has_warnings: Optional[bool] = Query(default=None),
    touch_min: Optional[int] = Query(default=None, ge=0, le=5),
    sort_by: str = Query(default="updated_at"),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    """Rich filterable thread history with live status counts & facet lists."""
    camps_stmt = select(EmailCampaign).order_by(desc(EmailCampaign.created_at))
    code = hs_code.strip()
    if code:
        camps_stmt = camps_stmt.where(EmailCampaign.hs_code == code)
    camps = db.scalars(camps_stmt).all()
    camp_map = {c.id: c.name for c in camps}

    seq_stmt = (
        select(EmailSequence)
        .options(selectinload(EmailSequence.messages), selectinload(EmailSequence.events))
        .order_by(desc(EmailSequence.updated_at))
    )
    if code:
        seq_stmt = seq_stmt.where(EmailSequence.campaign_id.in_(list(camp_map.keys()) or [-1]))
    all_seqs = db.scalars(seq_stmt).all()

    status_counts: dict[str, int] = {"all": len(all_seqs)}
    countries_set = set()
    campaign_ids_set = set()
    for s in all_seqs:
        status_counts[s.status] = status_counts.get(s.status, 0) + 1
        if s.country:
            countries_set.add(s.country)
        campaign_ids_set.add(s.campaign_id)

    filtered = []
    q = search.strip().lower()
    for s in all_seqs:
        if filter_status.strip() and s.status != filter_status.strip():
            continue
        if campaign_id is not None and s.campaign_id != campaign_id:
            continue
        if country.strip() and s.country.lower() != country.strip().lower():
            continue
        if touch_min is not None and s.current_touch < touch_min:
            continue
        has_in = any(m.direction == "inbound" for m in s.messages)
        if has_inbound is True and not has_in:
            continue
        if has_inbound is False and has_in:
            continue
        has_warn = any(len(json.loads(m.lint_warnings_json or "[]")) > 0 for m in s.messages if m.direction == "outbound")
        if has_warnings is True and not has_warn:
            continue
        if q:
            hay = " ".join([
                s.company_name,
                s.country,
                s.recipient_email,
                s.stop_reason,
                " ".join(m.subject + " " + m.body_text for m in s.messages[:6]),
            ]).lower()
            if q not in hay:
                continue

        row = serialize_sequence(s, include_messages=True)
        row["campaign_name"] = camp_map.get(s.campaign_id, f"Campaign #{s.campaign_id}")
        row["has_inbound"] = has_in
        row["has_warnings"] = has_warn
        buyer = db.get(Buyer, s.buyer_id)
        if buyer:
            row["website_url"] = buyer.website_url
            row["industry_sector"] = buyer.industry_sector
            row["phone"] = buyer.primary_phone
            row["whatsapp"] = buyer.primary_whatsapp
            row["ml_tier"] = buyer.ml_tier
            row["ml_fit_prob"] = buyer.ml_fit_prob
        filtered.append(row)

    if sort_by == "company":
        filtered.sort(key=lambda x: (x["company_name"] or "").lower())
    elif sort_by == "next_send":
        filtered.sort(key=lambda x: x["next_send_at"] or "9999-12-31")
    elif sort_by == "touch":
        filtered.sort(key=lambda x: x["current_touch"], reverse=True)

    return {
        "items": filtered[:limit],
        "total": len(filtered),
        "status_counts": status_counts,
        "facets": {
            "countries": sorted(countries_set),
            "campaigns": [{"id": c.id, "name": c.name} for c in camps],
        },
    }


@router.get("/outreach/events")
def list_global_events(
    event_type: str = Query(default=""),
    campaign_id: Optional[int] = Query(default=None),
    search: str = Query(default=""),
    limit: int = Query(default=150, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Global chronological audit trail across all outreach campaigns."""
    stmt = select(EmailEvent).order_by(desc(EmailEvent.created_at), desc(EmailEvent.id))
    if event_type.strip():
        stmt = stmt.where(EmailEvent.event_type == event_type.strip())
    if campaign_id is not None:
        stmt = stmt.where(EmailEvent.campaign_id == campaign_id)
    if search.strip():
        needle = f"%{search.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(EmailEvent.detail).like(needle), func.lower(EmailEvent.event_type).like(needle)))
    rows = db.scalars(stmt.limit(limit)).all()

    buyer_ids = {r.buyer_id for r in rows}
    camp_ids = {r.campaign_id for r in rows}
    b_map = {b.id: (b.company_name, b.country, b.primary_email) for b in db.scalars(select(Buyer).where(Buyer.id.in_(buyer_ids))).all()} if buyer_ids else {}
    c_map = {c.id: c.name for c in db.scalars(select(EmailCampaign).where(EmailCampaign.id.in_(camp_ids))).all()} if camp_ids else {}

    all_types = [
        t for (t,) in db.execute(select(EmailEvent.event_type).distinct()).all() if t
    ]

    return {
        "items": [
            {
                "id": r.id,
                "sequence_id": r.sequence_id,
                "campaign_id": r.campaign_id,
                "campaign_name": c_map.get(r.campaign_id, f"#{r.campaign_id}"),
                "buyer_id": r.buyer_id,
                "company_name": b_map.get(r.buyer_id, ("Unknown", "", ""))[0],
                "country": b_map.get(r.buyer_id, ("", "", ""))[1],
                "email": b_map.get(r.buyer_id, ("", "", ""))[2],
                "event_type": r.event_type,
                "touch_number": r.touch_number,
                "detail": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "event_types": sorted(all_types),
    }


@router.post("/outreach/demo/simulate-reply")
def simulate_reply_for_demo(
    req: SimulateReplyRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    res = record_inbound_reply(
        db,
        sequence_id=req.sequence_id,
        subject=req.subject,
        body_text=req.body_text,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    return res


# ==========================================
# BREVO WEBHOOK & SUPPRESSION & UNSUBSCRIBE
# ==========================================
@router.post("/outreach/webhooks/brevo")
async def brevo_webhook(
    request: Request,
    x_webhook_secret: str = Header(default="", alias="X-Webhook-Secret"),
    db: Session = Depends(get_db),
):
    if BREVO_WEBHOOK_SECRET and not hmac.compare_digest(x_webhook_secret.strip(), BREVO_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook secret.")

    payload = await request.json()
    event_type = str(payload.get("event") or "").lower()
    email = str(payload.get("email") or "").strip().lower()
    msg_id = str(payload.get("message-id") or payload.get("messageId") or "").strip()

    if event_type in ("hard_bounce", "soft_bounce", "blocked", "invalid_email"):
        if event_type != "soft_bounce":
            return record_bounce_or_unsubscribe(db, email=email, reason="hard_bounce", detail=f"Brevo event: {event_type}")
    elif event_type in ("spam", "unsubscribed", "complaint"):
        return record_bounce_or_unsubscribe(db, email=email, reason=event_type, detail=f"Brevo event: {event_type}")
    elif event_type in ("reply", "inbound"):
        res = record_inbound_reply(
            db,
            from_email=email,
            in_reply_to=str(payload.get("in_reply_to") or ""),
            subject=str(payload.get("subject") or ""),
            body_text=str(payload.get("text") or payload.get("body") or ""),
        )
        return res or {"status": "ignored_unmatched_reply"}
    elif msg_id:
        msg = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id == msg_id))
        if msg:
            now = datetime.now(timezone.utc)
            if event_type == "delivered":
                msg.status = "delivered"
            elif event_type in ("opened", "unique_opened"):
                msg.status = "opened"
                msg.opened_at = msg.opened_at or now
            elif event_type == "click":
                msg.status = "clicked"
            db.add(
                EmailEvent(
                    sequence_id=msg.sequence_id,
                    campaign_id=msg.campaign_id,
                    buyer_id=msg.buyer_id,
                    event_type=event_type,
                    touch_number=msg.touch_number,
                    detail=f"Brevo webhook: {event_type}",
                )
            )
            db.commit()
            return {"status": "recorded", "event": event_type}

    return {"status": "ignored", "event": event_type}


@router.get("/outreach/suppression")
def list_suppression(db: Session = Depends(get_db)):
    rows = db.scalars(select(SuppressionList).order_by(desc(SuppressionList.created_at)).limit(500)).all()
    return {
        "items": [
            {
                "id": r.id,
                "entry_type": r.entry_type,
                "value": r.value,
                "reason": r.reason,
                "source_detail": r.source_detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/outreach/suppression", status_code=201)
def create_suppression(
    req: SuppressionCreate,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    row = add_suppression(db, req.value, entry_type=req.entry_type, reason=req.reason, source_detail=req.source_detail)
    return {"id": row.id, "value": row.value, "reason": row.reason}


@router.post("/outreach/suppression/bulk", status_code=201)
def create_suppression_bulk(
    req: BulkSuppressionCreate,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    added = 0
    for raw in req.entries:
        val = raw.strip().lower()
        if len(val) < 3:
            continue
        entry_type = "email" if "@" in val else "domain"
        add_suppression(db, val, entry_type=entry_type, reason=req.reason, source_detail=req.source_detail)
        added += 1
    return {"added": added}


@router.delete("/outreach/suppression/{entry_id}")
def delete_suppression(
    entry_id: int,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    row = db.get(SuppressionList, entry_id)
    if not row:
        raise HTTPException(status_code=404, detail="Suppression entry not found.")
    db.delete(row)
    db.commit()
    return {"deleted": entry_id}


@router.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_by_token_get(token: str, db: Session = Depends(get_db)):
    return _handle_unsubscribe(token, db)


@router.post("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_by_token_post(token: str, db: Session = Depends(get_db)):
    return _handle_unsubscribe(token, db)


def _handle_unsubscribe(token: str, db: Session) -> HTMLResponse:
    res = record_bounce_or_unsubscribe(db, token=token, reason="unsubscribed", detail="Clicked one-click unsubscribe link")
    if not res or not res.get("sequence_id"):
        return HTMLResponse(
            "<html><body style='font-family:sans-serif;padding:40px'><h2>Link not found</h2><p>This unsubscribe link is invalid or already processed.</p></body></html>",
            status_code=404,
        )
    return HTMLResponse(
        "<html><body style='font-family:sans-serif;padding:40px'><h2>Unsubscribed</h2><p>You have been removed from all future follow-ups.</p></body></html>"
    )
