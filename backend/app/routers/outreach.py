# backend/app/routers/outreach.py
import hmac
import json
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import BREVO_WEBHOOK_SECRET, EMAIL_DRY_RUN
from app.db.outreach_models import (
    EmailCampaign,
    EmailEvent,
    EmailMessage,
    EmailSequence,
    SuppressionList,
)
from app.db.session import get_db
from app.services.outreach.draft_generator import lint_email_draft
from app.services.outreach.sequence_engine import (
    TERMINAL_STATUSES,
    add_suppression,
    approve_campaign_sequences,
    enroll_buyers_into_campaign,
    get_campaign_analytics,
    get_or_create_sender_profile,
    process_due_sequences,
    record_bounce_or_unsubscribe,
    record_inbound_reply,
    serialize_sequence,
)
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api", tags=["Outreach & Follow-Ups"])


class SenderProfileUpdate(BaseModel):
    company_name: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[str] = None
    reply_to_email: Optional[str] = None
    physical_address: Optional[str] = None
    ports_of_loading: Optional[str] = None
    certifications: Optional[str] = None
    packaging_specs: Optional[str] = None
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
    auto_select_limit: int = Field(default=25, ge=1, le=200)
    require_mx_valid: bool = False
    use_llm: bool = True


class ApproveRequest(BaseModel):
    sequence_ids: Optional[List[int]] = None


class DraftUpdateRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=320)
    body_text: str = Field(..., min_length=1, max_length=8000)


class SimulateReplyRequest(BaseModel):
    sequence_id: int
    subject: str = Field(default="Re: Inquiry from procurement")
    body_text: str = Field(default="Thanks for reaching out. Please send your COA and CFR Mombasa quote.")


class SuppressionCreate(BaseModel):
    entry_type: str = Field(default="email", pattern=r"^(email|domain)$")
    value: str = Field(..., min_length=3, max_length=260)
    reason: str = Field(default="manual")
    source_detail: str = Field(default="")


# ==========================================
# SENDER PROFILE
# ==========================================
@router.get("/outreach/sender")
def get_sender_profile(db: Session = Depends(get_db)):
    prof = get_or_create_sender_profile(db)
    return {
        "company_name": prof.company_name,
        "sender_name": prof.sender_name,
        "sender_email": prof.sender_email,
        "reply_to_email": prof.reply_to_email,
        "physical_address": prof.physical_address,
        "ports_of_loading": prof.ports_of_loading,
        "certifications": prof.certifications,
        "packaging_specs": prof.packaging_specs,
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
        setattr(prof, field, val)
    db.commit()
    db.refresh(prof)
    return {"status": "updated", "sender_email": prof.sender_email}


# ==========================================
# CAMPAIGNS
# ==========================================
@router.get("/outreach/campaigns")
def list_campaigns(db: Session = Depends(get_db)):
    camps = db.scalars(select(EmailCampaign).order_by(desc(EmailCampaign.created_at))).all()
    items = []
    for c in camps:
        analytics = get_campaign_analytics(db, c.id)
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


@router.get("/outreach/campaigns/{campaign_id}/sequences")
def campaign_sequences_with_drafts(campaign_id: int, db: Session = Depends(get_db)):
    """Returns all enrolled sequences with all 5 personalized drafts & events for review/editing."""
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    seqs = db.scalars(
        select(EmailSequence)
        .options(selectinload(EmailSequence.messages), selectinload(EmailSequence.events))
        .where(EmailSequence.campaign_id == campaign_id)
        .order_by(EmailSequence.id.asc())
    ).all()
    return {
        "campaign_id": campaign_id,
        "campaign_name": camp.name,
        "items": [serialize_sequence(s, include_messages=True) for s in seqs],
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
# SEQUENCES, DRAFTS, SCHEDULER & INBOX
# ==========================================
@router.post("/outreach/tick")
def run_scheduler_tick(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Processes due follow-ups safely. Designed for GitHub Actions cron, worker loop, or UI trigger."""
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
    db.commit()
    return {"message_id": msg.id, "subject": msg.subject, "lint_warnings": warnings}


@router.get("/outreach/inbox")
def inbox_history(
    filter_status: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Thread history viewer with latest message & full status timeline."""
    stmt = select(EmailSequence).options(selectinload(EmailSequence.messages))
    if filter_status.strip():
        stmt = stmt.where(EmailSequence.status == filter_status.strip())
    seqs = db.scalars(stmt.order_by(desc(EmailSequence.updated_at)).limit(limit)).all()
    return {"items": [serialize_sequence(s, include_messages=True) for s in seqs]}


@router.post("/outreach/demo/simulate-reply")
def simulate_reply_for_demo(
    req: SimulateReplyRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Allows safe dry-run testing of immediate stop-on-reply (and opt-out keyword detection)."""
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
    """Handles Brevo delivery, open, click, hard_bounce, spam, unsubscribe, and inbound reply events."""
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
    """Public RFC 8058 one-click unsubscribe endpoint (browser GET)."""
    return _handle_unsubscribe(token, db)


@router.post("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_by_token_post(token: str, db: Session = Depends(get_db)):
    """Public RFC 8058 one-click unsubscribe endpoint (email client POST)."""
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
